from datetime import date, datetime, time
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)


def _upper(value: str) -> str:
    return value.upper()


StationCode = Annotated[
    str,
    StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z]{2,5}$"),
    AfterValidator(_upper),
]
ShortName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=80)]


def _check_password(value: str) -> str:
    if len(value) < 8:
        raise ValueError("Password must be at least 8 characters long")
    if len(value.encode("utf-8")) > 72:
        raise ValueError("Password must be at most 72 bytes long (bcrypt limit)")
    if not any(c.isalpha() for c in value) or not any(c.isdigit() for c in value):
        raise ValueError("Password must contain at least one letter and one digit")
    return value


Password = Annotated[str, AfterValidator(_check_password)]


class MessageOut(BaseModel):
    message: str


# ---------------------------------------------------------------- accounts
class UserCreate(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=60)]
    email: EmailStr
    password: Password

    @field_validator("email")
    @classmethod
    def _lower_email(cls, v: str) -> str:
        return v.lower()


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    email: str
    is_admin: bool
    created_at: datetime


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    new_password: Password


# ---------------------------------------------------------------- stations
class StationCreate(BaseModel):
    code: StationCode
    name: ShortName
    city: ShortName


class StationUpdate(BaseModel):
    name: ShortName | None = None
    city: ShortName | None = None


class StationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    code: str
    name: str
    city: str


# ------------------------------------------------------------------ trains
class TrainCreate(BaseModel):
    number: str = Field(pattern=r"^\d{5}$", description="5-digit train number")
    name: ShortName
    source_station: StationCode
    destination_station: StationCode
    departure_time: time
    arrival_time: time
    fare: float = Field(gt=0, le=100_000, description="Full-route fare per passenger")
    total_seats: int = Field(ge=1, le=2000)

    @model_validator(mode="after")
    def _different_stations(self):
        if self.source_station == self.destination_station:
            raise ValueError("Source and destination stations must be different")
        return self


class TrainUpdate(BaseModel):
    name: ShortName | None = None
    departure_time: time | None = None
    arrival_time: time | None = None
    fare: float | None = Field(default=None, gt=0, le=100_000)
    total_seats: int | None = Field(default=None, ge=1, le=2000)


class RouteStopIn(BaseModel):
    station: StationCode
    arrival_time: time
    departure_time: time
    fare_from_origin: float = Field(gt=0, le=100_000)


class RouteIn(BaseModel):
    stops: list[RouteStopIn] = Field(default_factory=list, max_length=30)


class RouteStopOut(BaseModel):
    station_code: str
    station_name: str
    arrival_time: time | None
    departure_time: time | None
    fare_from_origin: float


class TrainRead(BaseModel):
    number: str
    name: str
    source_station: str
    destination_station: str
    departure_time: time
    arrival_time: time
    fare: float
    total_seats: int
    is_active: bool


class TrainDetail(TrainRead):
    route: list[RouteStopOut]


class ScheduleSet(BaseModel):
    available_seats: int = Field(ge=0, le=2000)


class ScheduleRead(BaseModel):
    train_number: str
    journey_date: date
    available_seats: int
    total_seats: int
    status: Literal["AVAILABLE", "SOLD_OUT"]


class TrainSearchItem(BaseModel):
    train_number: str
    train_name: str
    from_station: str
    to_station: str
    journey_date: date
    departure_time: time
    arrival_time: time
    duration_minutes: int
    fare_per_passenger: float
    available_seats: int
    status: Literal["AVAILABLE", "SOLD_OUT"]


class SearchResponse(BaseModel):
    count: int
    trains: list[TrainSearchItem]


# ---------------------------------------------------------------- bookings
class PassengerIn(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
    age: int = Field(ge=1, le=120)


class BookingCreate(BaseModel):
    train_number: str = Field(pattern=r"^\d{5}$")
    journey_date: date
    from_station: StationCode
    to_station: StationCode
    passengers: list[PassengerIn] = Field(min_length=1, max_length=6)
    simulate_payment: Literal["SUCCESS", "FAILED"] = "SUCCESS"

    @model_validator(mode="after")
    def _different_stations(self):
        if self.from_station == self.to_station:
            raise ValueError("from_station and to_station must be different")
        return self


class BookingRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    pnr: str
    status: str
    payment_status: str
    train_number: str
    train_name: str
    from_station: str
    to_station: str
    journey_date: date
    departure_time: time
    arrival_time: time
    passengers: list[PassengerIn]
    seats: int
    total_fare: float
    refund_amount: float | None
    created_at: datetime
    cancelled_at: datetime | None
