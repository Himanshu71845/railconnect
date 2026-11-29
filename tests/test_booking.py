from datetime import timedelta

from sqlmodel import Session, select

from app.config import get_settings
from app.database import engine
from app.models import Schedule, Train
from app.timeutils import now_local
from tests.helpers import booking_payload, seats_left


def _book(client, headers, setup, **kwargs):
    return client.post("/bookings", json=booking_payload(setup, **kwargs), headers=headers)


# ------------------------------------------------------------------ booking
def test_booking_requires_login(client, train_setup):
    assert client.post("/bookings", json=booking_payload(train_setup)).status_code == 401
    assert client.get("/bookings").status_code == 401


def test_book_ticket_returns_pnr_and_reduces_seats(client, user_headers, train_setup):
    r = _book(client, user_headers, train_setup, names=("Asha Verma", "Meera Verma"))
    assert r.status_code == 201, r.text
    ticket = r.json()
    assert len(ticket["pnr"]) == 10 and ticket["pnr"].isdigit()
    assert ticket["status"] == "CONFIRMED" and ticket["payment_status"] == "PAID"
    assert ticket["seats"] == 2 and ticket["total_fare"] == 900  # 2 x 450
    assert ticket["from_station"] == "NDLS" and ticket["to_station"] == "CNB"
    assert seats_left(client, train_setup) == 3


def test_pnrs_are_unique(client, user_headers, train_setup):
    pnrs = {_book(client, user_headers, train_setup, names=(f"Person {i}",)).json()["pnr"] for i in range(4)}
    assert len(pnrs) == 4


def test_booking_history_and_lookup(client, user_headers, train_setup):
    pnr = _book(client, user_headers, train_setup).json()["pnr"]
    history = client.get("/bookings", headers=user_headers).json()
    assert [b["pnr"] for b in history] == [pnr]
    one = client.get(f"/bookings/{pnr}", headers=user_headers)
    assert one.status_code == 200 and one.json()["passengers"][0]["name"] == "Asha Verma"


def test_users_only_see_their_own_bookings(client, user_headers, other_headers, train_setup):
    pnr = _book(client, user_headers, train_setup).json()["pnr"]
    assert client.get("/bookings", headers=other_headers).json() == []
    assert client.get(f"/bookings/{pnr}", headers=other_headers).status_code == 404
    assert client.post(f"/bookings/{pnr}/cancel", headers=other_headers).status_code == 404
    assert client.get(f"/bookings/{pnr}", headers=user_headers).json()["status"] == "CONFIRMED"  # untouched


def test_book_intermediate_segment_uses_segment_fare(client, admin_headers, user_headers, train_setup):
    client.put(
        "/admin/trains/12345/route",
        json={"stops": [{"station": "ALJN", "arrival_time": "07:30", "departure_time": "07:35", "fare_from_origin": 150}]},
        headers=admin_headers,
    )
    r = _book(client, user_headers, train_setup, from_station="ALJN")
    assert r.status_code == 201
    assert r.json()["total_fare"] == 300 and r.json()["departure_time"] == "07:35:00"


# ------------------------------------------------------------ invalid input
def test_booking_validation_errors(client, user_headers, train_setup):
    assert _book(client, user_headers, train_setup, from_station="CNB", to_station="NDLS").status_code == 400  # wrong direction
    assert _book(client, user_headers, train_setup, from_station="NDLS", to_station="NDLS").status_code == 422
    assert _book(client, user_headers, train_setup, from_station="NDLS", to_station="ALJN").status_code == 400  # not on route
    assert client.post("/bookings", json=booking_payload(train_setup, train_number="99999"), headers=user_headers).status_code == 404
    other_day = (now_local().date() + timedelta(days=9)).isoformat()
    assert client.post("/bookings", json=booking_payload(train_setup, journey_date=other_day), headers=user_headers).status_code == 404
    assert client.post("/bookings", json={**booking_payload(train_setup), "passengers": []}, headers=user_headers).status_code == 422
    seven = tuple(f"P{i}" for i in range(7))
    assert _book(client, user_headers, train_setup, names=seven).status_code == 422
    bad_age = {**booking_payload(train_setup), "passengers": [{"name": "Asha", "age": 0}]}
    assert client.post("/bookings", json=bad_age, headers=user_headers).status_code == 422
    assert seats_left(client, train_setup) == 5  # nothing above consumed a seat


def test_cannot_book_a_train_that_already_left(client, user_headers, train_setup):
    yesterday = now_local().date() - timedelta(days=1)
    with Session(engine) as session:
        train = session.exec(select(Train)).one()
        session.add(Schedule(train_id=train.id, journey_date=yesterday, available_seats=5))
        session.commit()
    r = client.post("/bookings", json=booking_payload(train_setup, journey_date=yesterday.isoformat()), headers=user_headers)
    assert r.status_code == 400
    assert "already departed" in r.json()["detail"]


# ------------------------------------------------------------ sold out
def test_sold_out_train_cannot_be_booked(client, admin_headers, user_headers, other_headers, train_setup):
    client.put(f"/admin/trains/12345/schedules/{train_setup['date']}", json={"available_seats": 1}, headers=admin_headers)
    assert _book(client, user_headers, train_setup).status_code == 201
    assert seats_left(client, train_setup) == 0
    r = _book(client, other_headers, train_setup, names=("Ravi Kumar",))
    assert r.status_code == 409
    assert "Sold out" in r.json()["detail"]
    assert seats_left(client, train_setup) == 0  # never goes negative


def test_requesting_more_seats_than_available_is_refused_cleanly(client, user_headers, train_setup):
    r = _book(client, user_headers, train_setup, names=tuple(f"Person {i}" for i in range(6)))  # only 5 left
    assert r.status_code == 409
    assert "Only 5 seat(s)" in r.json()["detail"]
    assert seats_left(client, train_setup) == 5
    assert client.get("/bookings", headers=user_headers).json() == []  # no half-created booking


# ------------------------------------------------------------ payment / duplicates
def test_failed_payment_books_nothing(client, user_headers, train_setup):
    r = _book(client, user_headers, train_setup, simulate_payment="FAILED")
    assert r.status_code == 402
    assert seats_left(client, train_setup) == 5
    assert client.get("/bookings", headers=user_headers).json() == []


def test_same_passenger_cannot_be_double_booked(client, user_headers, train_setup):
    assert _book(client, user_headers, train_setup).status_code == 201
    again = _book(client, user_headers, train_setup)
    assert again.status_code == 409 and "Duplicate booking" in again.json()["detail"]
    assert _book(client, user_headers, train_setup, names=("Someone Else",)).status_code == 201
    assert seats_left(client, train_setup) == 3


# ------------------------------------------------------------ cancellation
def test_cancel_restores_seats_and_refunds(client, user_headers, train_setup):
    pnr = _book(client, user_headers, train_setup, names=("Asha Verma", "Meera Verma")).json()["pnr"]
    assert seats_left(client, train_setup) == 3
    r = client.post(f"/bookings/{pnr}/cancel", headers=user_headers)
    assert r.status_code == 200, r.text
    ticket = r.json()
    assert ticket["status"] == "CANCELLED" and ticket["payment_status"] == "REFUNDED"
    assert ticket["refund_amount"] == 900 and ticket["cancelled_at"]
    assert seats_left(client, train_setup) == 5


def test_cancelling_twice_does_not_release_seats_twice(client, user_headers, train_setup):
    pnr = _book(client, user_headers, train_setup).json()["pnr"]
    assert client.post(f"/bookings/{pnr}/cancel", headers=user_headers).status_code == 200
    second = client.post(f"/bookings/{pnr}/cancel", headers=user_headers)
    assert second.status_code == 409 and "already cancelled" in second.json()["detail"]
    assert seats_left(client, train_setup) == 5  # not 6


def test_cancelled_ticket_stays_in_history_and_can_be_filtered(client, user_headers, train_setup):
    cancelled = _book(client, user_headers, train_setup).json()["pnr"]
    kept = _book(client, user_headers, train_setup, names=("Meera Verma",)).json()["pnr"]
    client.post(f"/bookings/{cancelled}/cancel", headers=user_headers)
    assert len(client.get("/bookings", headers=user_headers).json()) == 2
    only_cancelled = client.get("/bookings", params={"status": "CANCELLED"}, headers=user_headers).json()
    assert [b["pnr"] for b in only_cancelled] == [cancelled]
    only_confirmed = client.get("/bookings", params={"status": "CONFIRMED"}, headers=user_headers).json()
    assert [b["pnr"] for b in only_confirmed] == [kept]


def test_cancellation_blocked_close_to_departure(client, user_headers, train_setup, monkeypatch):
    pnr = _book(client, user_headers, train_setup).json()["pnr"]
    monkeypatch.setattr(get_settings(), "cancellation_cutoff_hours", 100_000)  # cutoff now far in the past
    r = client.post(f"/bookings/{pnr}/cancel", headers=user_headers)
    assert r.status_code == 400 and "not allowed" in r.json()["detail"]
    assert client.get(f"/bookings/{pnr}", headers=user_headers).json()["status"] == "CONFIRMED"
    assert seats_left(client, train_setup) == 4


def test_cancelled_seat_can_be_rebooked(client, admin_headers, user_headers, other_headers, train_setup):
    client.put(f"/admin/trains/12345/schedules/{train_setup['date']}", json={"available_seats": 1}, headers=admin_headers)
    pnr = _book(client, user_headers, train_setup).json()["pnr"]
    assert _book(client, other_headers, train_setup, names=("Ravi Kumar",)).status_code == 409
    client.post(f"/bookings/{pnr}/cancel", headers=user_headers)
    assert _book(client, other_headers, train_setup, names=("Ravi Kumar",)).status_code == 201


def test_pnr_format_is_validated(client, user_headers):
    assert client.get("/bookings/abc", headers=user_headers).status_code == 422
    assert client.get("/bookings/1234567890", headers=user_headers).status_code == 404
    assert client.post("/bookings/1234567890/cancel", headers=user_headers).status_code == 404
