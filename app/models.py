from datetime import date, datetime, time

from sqlalchemy import JSON, CheckConstraint, Column, UniqueConstraint
from sqlmodel import Field, SQLModel

from .timeutils import utcnow


class BookingStatus:
    CONFIRMED = "CONFIRMED"
    CANCELLED = "CANCELLED"


class User(SQLModel, table=True):
    __tablename__ = "users"

    id: int | None = Field(default=None, primary_key=True)
    name: str
    email: str = Field(unique=True, index=True)
    hashed_password: str
    is_admin: bool = False
    is_active: bool = True
    # Bumped on password reset; JWTs carrying an older value stop working.
    token_version: int = 0
    created_at: datetime = Field(default_factory=utcnow)


class Station(SQLModel, table=True):
    __tablename__ = "stations"

    id: int | None = Field(default=None, primary_key=True)
    code: str = Field(unique=True, index=True)
    name: str
    city: str


class Train(SQLModel, table=True):
    __tablename__ = "trains"

    id: int | None = Field(default=None, primary_key=True)
    number: str = Field(unique=True, index=True)
    name: str
    source_station_id: int = Field(foreign_key="stations.id")
    destination_station_id: int = Field(foreign_key="stations.id")
    departure_time: time  # departure from the source station
    arrival_time: time  # arrival at the destination station
    fare: float  # full-route fare per passenger
    total_seats: int
    is_active: bool = True
    created_at: datetime = Field(default_factory=utcnow)


class TrainStop(SQLModel, table=True):
    """Intermediate stops between a train's source and destination."""

    __tablename__ = "train_stops"
    __table_args__ = (
        UniqueConstraint("train_id", "stop_order"),
        UniqueConstraint("train_id", "station_id"),
    )

    id: int | None = Field(default=None, primary_key=True)
    train_id: int = Field(foreign_key="trains.id", index=True)
    station_id: int = Field(foreign_key="stations.id")
    stop_order: int
    arrival_time: time
    departure_time: time
    fare_from_origin: float


class Schedule(SQLModel, table=True):
    """One run of a train on one date, with its live seat count."""

    __tablename__ = "train_schedules"
    __table_args__ = (
        UniqueConstraint("train_id", "journey_date"),
        CheckConstraint("available_seats >= 0", name="ck_available_seats_non_negative"),
    )

    id: int | None = Field(default=None, primary_key=True)
    train_id: int = Field(foreign_key="trains.id", index=True)
    journey_date: date
    available_seats: int


class Booking(SQLModel, table=True):
    __tablename__ = "bookings"

    id: int | None = Field(default=None, primary_key=True)
    pnr: str = Field(unique=True, index=True)
    user_id: int = Field(foreign_key="users.id", index=True)
    train_id: int = Field(foreign_key="trains.id")
    schedule_id: int = Field(foreign_key="train_schedules.id", index=True)
    # Snapshot of what the passenger booked (stays correct if admin edits the train later)
    train_number: str
    train_name: str
    from_station: str
    to_station: str
    journey_date: date
    departure_time: time
    arrival_time: time
    passengers: list = Field(default_factory=list, sa_column=Column(JSON))
    seats: int
    total_fare: float
    status: str = BookingStatus.CONFIRMED
    payment_status: str = "PAID"
    refund_amount: float | None = None
    created_at: datetime = Field(default_factory=utcnow)
    cancelled_at: datetime | None = None


class RevokedToken(SQLModel, table=True):
    """Server-side JWT denylist used by logout."""

    __tablename__ = "revoked_tokens"

    jti: str = Field(primary_key=True)
    expires_at: datetime


class PasswordResetToken(SQLModel, table=True):
    __tablename__ = "password_reset_tokens"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", index=True)
    token_hash: str = Field(unique=True, index=True)  # only the hash is stored
    expires_at: datetime
    used: bool = False
    created_at: datetime = Field(default_factory=utcnow)
