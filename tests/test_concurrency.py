"""Race conditions: many requests hitting the database at the same moment.

These call the service layer directly from separate threads, each with its own database
session/connection - exactly what separate web requests do.
"""
import threading
from concurrent.futures import ThreadPoolExecutor

from fastapi import HTTPException
from sqlmodel import Session, select

from app.database import engine
from app.models import Booking, BookingStatus, Schedule, User
from app.schemas import BookingCreate
from app.services.bookings import cancel_booking, create_booking
from tests.helpers import booking_payload, make_user

THREADS = 10


def _run_in_parallel(fn, count):
    barrier = threading.Barrier(count)  # make everyone start at the same instant

    def wrapped(i):
        barrier.wait()
        return fn(i)

    with ThreadPoolExecutor(max_workers=count) as pool:
        return list(pool.map(wrapped, range(count)))


def test_last_seats_are_never_oversold(client, train_setup):
    emails = [f"user{i}@example.com" for i in range(THREADS)]
    for email in emails:
        make_user(client, email)

    def attempt(i):
        payload = booking_payload(train_setup, names=(f"Passenger {i}",))
        with Session(engine) as session:
            user = session.exec(select(User).where(User.email == emails[i])).one()
            try:
                create_booking(session, user, BookingCreate(**payload))
                return 201
            except HTTPException as exc:
                return exc.status_code

    results = _run_in_parallel(attempt, THREADS)

    assert results.count(201) == 5, results  # exactly the 5 available seats were sold
    assert results.count(409) == THREADS - 5, results
    with Session(engine) as session:
        schedule = session.exec(select(Schedule)).one()
        confirmed = session.exec(select(Booking).where(Booking.status == BookingStatus.CONFIRMED)).all()
        assert schedule.available_seats == 0
        assert len(confirmed) == 5
        assert len({b.pnr for b in confirmed}) == 5


def test_concurrent_cancellations_release_seats_only_once(client, user_headers, train_setup):
    booked = client.post(
        "/bookings", json=booking_payload(train_setup, names=("Asha Verma", "Meera Verma")), headers=user_headers
    )
    assert booked.status_code == 201
    pnr = booked.json()["pnr"]
    with Session(engine) as session:
        assert session.exec(select(Schedule)).one().available_seats == 3

    def attempt(_i):
        with Session(engine) as session:
            user = session.exec(select(User).where(User.email == "asha@example.com")).one()
            try:
                cancel_booking(session, user, pnr)
                return 200
            except HTTPException as exc:
                return exc.status_code

    results = _run_in_parallel(attempt, 8)

    assert results.count(200) == 1, results
    assert results.count(409) == 7, results
    with Session(engine) as session:
        assert session.exec(select(Schedule)).one().available_seats == 5  # 3 + 2, not 3 + 2 x 8
