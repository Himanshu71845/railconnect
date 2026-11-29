"""Booking and cancellation. Each runs in ONE database transaction.

Overselling protection: seats are taken with a single conditional UPDATE
    UPDATE train_schedules SET available_seats = available_seats - n
    WHERE id = :id AND available_seats >= n
and we check that exactly one row changed. The database serialises writers, so two
people can never both get the last seat (no read-then-write race). Cancellation uses the
same idea on the booking status (WHERE status = 'CONFIRMED') so seats are released once.
"""
import secrets
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import update
from sqlmodel import Session, select

from app.config import get_settings
from app.models import Booking, BookingStatus, Schedule, Train
from app.schemas import BookingCreate
from app.services.trains import (
    departure_datetime,
    find_segment,
    get_route,
    segment_fare,
)
from app.timeutils import now_local, utcnow

NO_SYNC = {"synchronize_session": False}


def _generate_pnr(session: Session) -> str:
    for _ in range(10):
        pnr = str(secrets.randbelow(9_000_000_000) + 1_000_000_000)  # 10 digits
        if session.exec(select(Booking.id).where(Booking.pnr == pnr)).first() is None:
            return pnr
    raise HTTPException(500, "Could not generate a unique PNR, please retry")


def create_booking(session: Session, user, data: BookingCreate) -> Booking:
    train = session.exec(select(Train).where(Train.number == data.train_number)).first()
    if train is None or not train.is_active:
        raise HTTPException(404, f"Train '{data.train_number}' not found or not currently running")

    route = get_route(session, train)
    segment = find_segment(route, data.from_station, data.to_station)
    if segment is None:
        raise HTTPException(
            400, f"Train {train.number} does not run from {data.from_station} to {data.to_station}"
        )
    from_stop, to_stop = segment

    schedule = session.exec(
        select(Schedule).where(Schedule.train_id == train.id, Schedule.journey_date == data.journey_date)
    ).first()
    if schedule is None:
        raise HTTPException(404, f"Train {train.number} has no service on {data.journey_date.isoformat()}")
    if departure_datetime(train, data.journey_date) <= now_local():
        raise HTTPException(400, "Booking is closed: this train has already departed")

    seats = len(data.passengers)

    # Block the same passenger from holding two confirmed tickets for overlapping legs.
    index = {stop.code: i for i, stop in enumerate(route)}
    new_names = {p.name.strip().lower() for p in data.passengers}
    existing = session.exec(
        select(Booking).where(
            Booking.user_id == user.id,
            Booking.schedule_id == schedule.id,
            Booking.status == BookingStatus.CONFIRMED,
        )
    ).all()
    for old in existing:
        if old.from_station not in index or old.to_station not in index:
            continue
        overlaps = (
            index[old.from_station] < index[data.to_station]
            and index[data.from_station] < index[old.to_station]
        )
        clash = new_names & {p["name"].strip().lower() for p in old.passengers}
        if overlaps and clash:
            raise HTTPException(
                409,
                f"Duplicate booking: {', '.join(sorted(clash))} already hold a confirmed ticket "
                f"for an overlapping journey (PNR {old.pnr})",
            )

    # Simulated payment: a failed payment never touches the seat count.
    if data.simulate_payment == "FAILED":
        raise HTTPException(402, "Payment failed. No seats were booked and you were not charged.")

    try:
        # 1) take the seats atomically
        result = session.exec(
            update(Schedule)
            .where(Schedule.id == schedule.id, Schedule.available_seats >= seats)
            .values(available_seats=Schedule.available_seats - seats)
            .execution_options(**NO_SYNC)
        )
        if result.rowcount != 1:
            session.rollback()
            session.refresh(schedule)
            if schedule.available_seats == 0:
                raise HTTPException(409, "Sold out: no seats are left on this train for that date")
            raise HTTPException(
                409, f"Only {schedule.available_seats} seat(s) left, but you requested {seats}"
            )

        # 2) record the booking in the same transaction
        booking = Booking(
            pnr=_generate_pnr(session),
            user_id=user.id,
            train_id=train.id,
            schedule_id=schedule.id,
            train_number=train.number,
            train_name=train.name,
            from_station=from_stop.code,
            to_station=to_stop.code,
            journey_date=data.journey_date,
            departure_time=from_stop.departure,
            arrival_time=to_stop.arrival,
            passengers=[p.model_dump() for p in data.passengers],
            seats=seats,
            total_fare=round(segment_fare(from_stop, to_stop) * seats, 2),
            status=BookingStatus.CONFIRMED,
            payment_status="PAID",
        )
        session.add(booking)
        session.commit()
    except HTTPException:
        raise
    except Exception:
        session.rollback()  # seats go back automatically: nothing was committed
        raise
    session.refresh(booking)
    return booking


def cancel_booking(session: Session, user, pnr: str) -> Booking:
    booking = session.exec(
        select(Booking).where(Booking.pnr == pnr, Booking.user_id == user.id)
    ).first()
    if booking is None:
        raise HTTPException(404, "Booking not found")
    if booking.status != BookingStatus.CONFIRMED:
        raise HTTPException(409, "This ticket is already cancelled")

    train = session.get(Train, booking.train_id)
    cutoff = timedelta(hours=get_settings().cancellation_cutoff_hours)
    if now_local() > departure_datetime(train, booking.journey_date) - cutoff:
        raise HTTPException(
            400,
            f"Cancellation is not allowed within {get_settings().cancellation_cutoff_hours} hour(s) "
            "of departure or after the train has left",
        )

    try:
        # Only the request that flips CONFIRMED -> CANCELLED may release the seats.
        result = session.exec(
            update(Booking)
            .where(Booking.id == booking.id, Booking.status == BookingStatus.CONFIRMED)
            .values(
                status=BookingStatus.CANCELLED,
                cancelled_at=utcnow(),
                payment_status="REFUNDED",
                refund_amount=booking.total_fare,
            )
            .execution_options(**NO_SYNC)
        )
        if result.rowcount != 1:
            session.rollback()
            raise HTTPException(409, "This ticket is already cancelled")
        session.exec(
            update(Schedule)
            .where(Schedule.id == booking.schedule_id)
            .values(available_seats=Schedule.available_seats + booking.seats)
            .execution_options(**NO_SYNC)
        )
        session.commit()
    except HTTPException:
        raise
    except Exception:
        session.rollback()
        raise
    session.refresh(booking)
    return booking
