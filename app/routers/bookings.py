from typing import Literal

from fastapi import APIRouter, Depends, Path, Query
from sqlmodel import Session, select

from app.database import get_session
from app.deps import get_current_user
from app.models import Booking, User
from app.schemas import BookingCreate, BookingRead
from app.services.bookings import cancel_booking, create_booking
from fastapi import HTTPException

router = APIRouter(prefix="/bookings", tags=["Bookings"])

PNR = Path(pattern=r"^\d{10}$", description="10-digit PNR")


@router.post("", response_model=BookingRead, status_code=201)
def book_ticket(
    data: BookingCreate,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """Books seats, returns the confirmation with a unique PNR. `simulate_payment` can be SUCCESS or FAILED."""
    return create_booking(session, user, data)


@router.get("", response_model=list[BookingRead])
def my_bookings(
    status: Literal["CONFIRMED", "CANCELLED"] | None = Query(default=None),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    query = select(Booking).where(Booking.user_id == user.id).order_by(Booking.created_at.desc())
    if status:
        query = query.where(Booking.status == status)
    return session.exec(query).all()


@router.get("/{pnr}", response_model=BookingRead)
def get_booking(
    pnr: str = PNR,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    booking = session.exec(select(Booking).where(Booking.pnr == pnr, Booking.user_id == user.id)).first()
    if booking is None:  # same answer for "does not exist" and "belongs to someone else"
        raise HTTPException(404, "Booking not found")
    return booking


@router.post("/{pnr}/cancel", response_model=BookingRead)
def cancel_ticket(
    pnr: str = PNR,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    return cancel_booking(session, user, pnr)
