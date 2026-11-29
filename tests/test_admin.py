from tests.helpers import booking_payload


def _station(client, headers, code="NDLS", name="New Delhi", city="Delhi"):
    return client.post("/admin/stations", json={"code": code, "name": name, "city": city}, headers=headers)


def _train_body(**overrides):
    body = {
        "number": "54321", "name": "Demo Mail", "source_station": "NDLS", "destination_station": "CNB",
        "departure_time": "09:00:00", "arrival_time": "14:00:00", "fare": 300, "total_seats": 50,
    }
    body.update(overrides)
    return body


# ------------------------------------------------------------ authorisation
def test_admin_routes_reject_anonymous_and_normal_users(client, user_headers):
    for method, url, body in [
        ("post", "/admin/stations", {"code": "NDLS", "name": "New Delhi", "city": "Delhi"}),
        ("post", "/admin/trains", _train_body()),
        ("get", "/admin/trains", None),
        ("patch", "/admin/trains/12345/deactivate", None),
        ("put", "/admin/trains/12345/route", {"stops": []}),
        ("put", "/admin/trains/12345/schedules/2099-01-01", {"available_seats": 1}),
    ]:
        kwargs = {"json": body} if body is not None else {}
        assert getattr(client, method)(url, **kwargs).status_code == 401, url
        r = getattr(client, method)(url, headers=user_headers, **kwargs)
        assert r.status_code == 403, url
        assert "Administrator" in r.json()["detail"]


# ----------------------------------------------------------------- stations
def test_add_station_normalises_code_and_blocks_duplicates(client, admin_headers):
    r = _station(client, admin_headers, code="ndls")
    assert r.status_code == 201
    assert r.json()["code"] == "NDLS"
    assert _station(client, admin_headers, code="NDLS").status_code == 409


def test_station_validation(client, admin_headers):
    assert _station(client, admin_headers, code="N").status_code == 422
    assert _station(client, admin_headers, code="ND1S").status_code == 422
    assert _station(client, admin_headers, name="").status_code == 422


def test_update_station(client, admin_headers):
    _station(client, admin_headers)
    r = client.patch("/admin/stations/NDLS", json={"name": "New Delhi Junction"}, headers=admin_headers)
    assert r.status_code == 200 and r.json()["name"] == "New Delhi Junction"
    assert client.patch("/admin/stations/ZZZZ", json={"name": "Nope"}, headers=admin_headers).status_code == 404


# ------------------------------------------------------------------- trains
def test_add_train_requires_existing_stations(client, admin_headers):
    _station(client, admin_headers)
    r = client.post("/admin/trains", json=_train_body(), headers=admin_headers)  # CNB missing
    assert r.status_code == 404
    assert "CNB" in r.json()["detail"]


def test_add_train_success_and_duplicate_number(client, admin_headers):
    _station(client, admin_headers)
    _station(client, admin_headers, "CNB", "Kanpur Central", "Kanpur")
    r = client.post("/admin/trains", json=_train_body(), headers=admin_headers)
    assert r.status_code == 201
    assert r.json()["source_station"] == "NDLS" and r.json()["is_active"] is True
    assert client.post("/admin/trains", json=_train_body(), headers=admin_headers).status_code == 409


def test_add_train_validation(client, admin_headers):
    r = client.post("/admin/trains", json=_train_body(destination_station="NDLS"), headers=admin_headers)
    assert r.status_code == 422
    assert "different" in r.text
    assert client.post("/admin/trains", json=_train_body(number="12"), headers=admin_headers).status_code == 422
    assert client.post("/admin/trains", json=_train_body(fare=-5), headers=admin_headers).status_code == 422
    assert client.post("/admin/trains", json=_train_body(total_seats=0), headers=admin_headers).status_code == 422
    assert client.post("/admin/trains", json=_train_body(departure_time="25:00"), headers=admin_headers).status_code == 422


def test_update_train_fare_and_name(client, admin_headers, train_setup):
    r = client.patch("/admin/trains/12345", json={"fare": 500, "name": "Renamed Express"}, headers=admin_headers)
    assert r.status_code == 200
    assert r.json()["fare"] == 500 and r.json()["name"] == "Renamed Express"
    assert client.patch("/admin/trains/99999", json={"fare": 5}, headers=admin_headers).status_code == 404


def test_deactivated_train_disappears_and_cannot_be_booked(client, admin_headers, user_headers, train_setup):
    r = client.patch("/admin/trains/12345/deactivate", headers=admin_headers)
    assert r.status_code == 200 and r.json()["is_active"] is False

    search = client.get("/trains/search", params={"from_station": "NDLS", "to_station": "CNB", "date": train_setup["date"]})
    assert search.status_code == 404
    book = client.post("/bookings", json=booking_payload(train_setup), headers=user_headers)
    assert book.status_code == 404
    assert len(client.get("/admin/trains", params={"active": False}, headers=admin_headers).json()) == 1

    assert client.patch("/admin/trains/12345/activate", headers=admin_headers).json()["is_active"] is True
    assert client.post("/bookings", json=booking_payload(train_setup), headers=user_headers).status_code == 201


# -------------------------------------------------------------------- route
def test_set_route_and_segment_fares(client, admin_headers, train_setup):
    r = client.put(
        "/admin/trains/12345/route",
        json={"stops": [{"station": "ALJN", "arrival_time": "07:30", "departure_time": "07:35", "fare_from_origin": 150}]},
        headers=admin_headers,
    )
    assert r.status_code == 200
    assert [s["station_code"] for s in r.json()["route"]] == ["NDLS", "ALJN", "CNB"]

    search = client.get("/trains/search", params={"from_station": "ALJN", "to_station": "CNB", "date": train_setup["date"]})
    assert search.status_code == 200
    assert search.json()["trains"][0]["fare_per_passenger"] == 300  # 450 - 150


def test_set_route_validation(client, admin_headers, train_setup):
    stop = {"arrival_time": "07:30", "departure_time": "07:35"}
    # a fare that is not below the full fare
    r = client.put("/admin/trains/12345/route", json={"stops": [{"station": "ALJN", "fare_from_origin": 450, **stop}]}, headers=admin_headers)
    assert r.status_code == 400
    # origin/destination cannot reappear as an intermediate stop
    r = client.put("/admin/trains/12345/route", json={"stops": [{"station": "CNB", "fare_from_origin": 100, **stop}]}, headers=admin_headers)
    assert r.status_code == 400
    # unknown station
    r = client.put("/admin/trains/12345/route", json={"stops": [{"station": "ZZZZ", "fare_from_origin": 100, **stop}]}, headers=admin_headers)
    assert r.status_code == 404


# ---------------------------------------------------------------- schedules
def test_set_and_update_seat_availability(client, admin_headers, train_setup):
    url = f"/admin/trains/12345/schedules/{train_setup['date']}"
    r = client.put(url, json={"available_seats": 8}, headers=admin_headers)
    assert r.status_code == 200 and r.json()["available_seats"] == 8
    assert client.put(url, json={"available_seats": 0}, headers=admin_headers).json()["status"] == "SOLD_OUT"
    listing = client.get("/admin/trains/12345/schedules", headers=admin_headers).json()
    assert len(listing) == 1 and listing[0]["available_seats"] == 0


def test_seat_availability_validation(client, admin_headers, train_setup):
    url = f"/admin/trains/12345/schedules/{train_setup['date']}"
    too_many = client.put(url, json={"available_seats": 11}, headers=admin_headers)  # train has 10 seats
    assert too_many.status_code == 400
    assert "exceed" in too_many.json()["detail"]
    assert client.put(url, json={"available_seats": -1}, headers=admin_headers).status_code == 422
    assert client.put("/admin/trains/12345/schedules/2020-01-01", json={"available_seats": 1}, headers=admin_headers).status_code == 400
    assert client.put("/admin/trains/99999/schedules/2099-01-01", json={"available_seats": 1}, headers=admin_headers).status_code == 404
