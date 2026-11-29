from datetime import timedelta

from app.timeutils import now_local


def _search(client, frm="NDLS", to="CNB", date=None, **extra):
    params = {"from_station": frm, "to_station": to, "date": date}
    params.update(extra)
    return client.get("/trains/search", params={k: v for k, v in params.items() if v is not None})


def test_search_returns_details_fare_and_seats(client, train_setup):
    r = _search(client, date=train_setup["date"])
    assert r.status_code == 200
    body = r.json()
    assert body["count"] == 1
    train = body["trains"][0]
    assert train["train_number"] == "12345"
    assert train["from_station"] == "NDLS" and train["to_station"] == "CNB"
    assert train["departure_time"] == "06:00:00" and train["arrival_time"] == "11:30:00"
    assert train["duration_minutes"] == 330
    assert train["fare_per_passenger"] == 450
    assert train["available_seats"] == 5 and train["status"] == "AVAILABLE"


def test_search_is_public_and_case_insensitive(client, train_setup):
    assert _search(client, "ndls", "cnb", train_setup["date"]).status_code == 200


def test_search_unknown_station(client, train_setup):
    r = _search(client, "NDLS", "ZZZZ", train_setup["date"])
    assert r.status_code == 404
    assert "ZZZZ" in r.json()["detail"]


def test_search_same_station_rejected(client, train_setup):
    r = _search(client, "NDLS", "NDLS", train_setup["date"])
    assert r.status_code == 400


def test_search_past_date_rejected(client, train_setup):
    yesterday = (now_local().date() - timedelta(days=1)).isoformat()
    assert _search(client, date=yesterday).status_code == 400


def test_search_no_matching_trains(client, train_setup):
    reverse = _search(client, "CNB", "NDLS", train_setup["date"])  # train does not run backwards
    assert reverse.status_code == 404 and "No trains found" in reverse.json()["detail"]
    no_service = (now_local().date() + timedelta(days=8)).isoformat()  # no schedule that day
    assert _search(client, date=no_service).status_code == 404


def test_search_input_validation(client, train_setup):
    assert _search(client, date="not-a-date").status_code == 422
    assert _search(client).status_code == 422  # date missing
    assert _search(client, "N", "CNB", train_setup["date"]).status_code == 422


def test_sold_out_train_still_listed_with_zero_seats(client, admin_headers, train_setup):
    client.put(f"/admin/trains/12345/schedules/{train_setup['date']}", json={"available_seats": 0}, headers=admin_headers)
    train = _search(client, date=train_setup["date"]).json()["trains"][0]
    assert train["available_seats"] == 0 and train["status"] == "SOLD_OUT"


def test_availability_and_train_details(client, train_setup):
    r = client.get("/trains/12345/availability", params={"date": train_setup["date"]})
    assert r.status_code == 200
    assert r.json()["available_seats"] == 5 and r.json()["total_seats"] == 10
    assert client.get("/trains/12345/availability", params={"date": "2099-01-01"}).status_code == 404

    details = client.get("/trains/12345")
    assert details.status_code == 200
    assert [s["station_code"] for s in details.json()["route"]] == ["NDLS", "CNB"]
    assert client.get("/trains/99999").status_code == 404


def test_station_list_is_public(client, train_setup):
    codes = [s["code"] for s in client.get("/stations").json()]
    assert codes == ["ALJN", "CNB", "NDLS"]
