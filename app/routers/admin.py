from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, update
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.database import get_session
from app.deps import require_admin
from app.models import Schedule, Station, Train, TrainStop
from app.schemas import (
    RouteIn,
    ScheduleRead,
    ScheduleSet,
    StationCreate,
    StationRead,
    StationUpdate,
    TrainCreate,
    TrainDetail,
    TrainRead,
    TrainUpdate,
)
from app.services.trains import (
    get_station_or_404,
    get_train_or_404,
    train_to_detail,
    train_to_read,
)
from app.timeutils import now_local

# Every route in this router needs a valid admin token.
router = APIRouter(prefix="/admin", tags=["Admin"], dependencies=[Depends(require_admin)])


# ---------------------------------------------------------------- stations
@router.post("/stations", response_model=StationRead, status_code=201)
def add_station(data: StationCreate, session: Session = Depends(get_session)):
    if session.exec(select(Station).where(Station.code == data.code)).first():
        raise HTTPException(409, f"Station '{data.code}' already exists")
    station = Station(code=data.code, name=data.name, city=data.city)
    session.add(station)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(409, f"Station '{data.code}' already exists")
    session.refresh(station)
    return station


@router.patch("/stations/{code}", response_model=StationRead)
def update_station(code: str, data: StationUpdate, session: Session = Depends(get_session)):
    station = get_station_or_404(session, code)
    for field, value in data.model_dump(exclude_unset=True, exclude_none=True).items():
        setattr(station, field, value)
    session.add(station)
    session.commit()
    session.refresh(station)
    return station


# ------------------------------------------------------------------ trains
@router.post("/trains", response_model=TrainRead, status_code=201)
def add_train(data: TrainCreate, session: Session = Depends(get_session)):
    source = get_station_or_404(session, data.source_station)
    destination = get_station_or_404(session, data.destination_station)
    if session.exec(select(Train).where(Train.number == data.number)).first():
        raise HTTPException(409, f"Train '{data.number}' already exists")
    train = Train(
        number=data.number,
        name=data.name,
        source_station_id=source.id,
        destination_station_id=destination.id,
        departure_time=data.departure_time,
        arrival_time=data.arrival_time,
        fare=data.fare,
        total_seats=data.total_seats,
    )
    session.add(train)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(409, f"Train '{data.number}' already exists")
    session.refresh(train)
    return train_to_read(session, train)


@router.get("/trains", response_model=list[TrainRead])
def list_all_trains(active: bool | None = None, session: Session = Depends(get_session)):
    """All trains, including deactivated ones."""
    query = select(Train).order_by(Train.number)
    if active is not None:
        query = query.where(Train.is_active == active)
    return [train_to_read(session, t) for t in session.exec(query).all()]


@router.patch("/trains/{number}", response_model=TrainRead)
def update_train(number: str, data: TrainUpdate, session: Session = Depends(get_session)):
    """Change name, timings, fare or total seats. Existing bookings keep the fare they paid."""
    train = get_train_or_404(session, number)
    changes = data.model_dump(exclude_unset=True, exclude_none=True)
    if "fare" in changes:
        top_stop_fare = session.exec(
            select(TrainStop.fare_from_origin)
            .where(TrainStop.train_id == train.id)
            .order_by(TrainStop.fare_from_origin.desc())
        ).first()
        if top_stop_fare is not None and changes["fare"] <= top_stop_fare:
            raise HTTPException(
                400, f"Fare must be higher than the highest intermediate-stop fare ({top_stop_fare})"
            )
    for field, value in changes.items():
        setattr(train, field, value)
    session.add(train)
    session.commit()
    session.refresh(train)
    return train_to_read(session, train)


@router.patch("/trains/{number}/deactivate", response_model=TrainRead)
def deactivate_train(number: str, session: Session = Depends(get_session)):
    """Hides the train from search and blocks new bookings. Existing tickets are not touched."""
    train = get_train_or_404(session, number)
    train.is_active = False
    session.add(train)
    session.commit()
    return train_to_read(session, train)


@router.patch("/trains/{number}/activate", response_model=TrainRead)
def activate_train(number: str, session: Session = Depends(get_session)):
    train = get_train_or_404(session, number)
    train.is_active = True
    session.add(train)
    session.commit()
    return train_to_read(session, train)


# ------------------------------------------------------------------ routes
@router.put("/trains/{number}/route", response_model=TrainDetail)
def set_route(number: str, data: RouteIn, session: Session = Depends(get_session)):
    """Replace the intermediate stops (in travel order) with timings and cumulative fares."""
    train = get_train_or_404(session, number)
    seen = {train.source_station_id, train.destination_station_id}
    last_fare = 0.0
    prepared = []
    for order, stop in enumerate(data.stops, start=1):
        station = get_station_or_404(session, stop.station)
        if station.id in seen:
            raise HTTPException(400, f"Station '{station.code}' appears more than once on this route")
        seen.add(station.id)
        if not last_fare < stop.fare_from_origin < train.fare:
            raise HTTPException(
                400,
                f"fare_from_origin for {station.code} must increase along the route and stay "
                f"below the full fare ({train.fare})",
            )
        last_fare = stop.fare_from_origin
        prepared.append(
            TrainStop(
                train_id=train.id, station_id=station.id, stop_order=order,
                arrival_time=stop.arrival_time, departure_time=stop.departure_time,
                fare_from_origin=stop.fare_from_origin,
            )
        )
    session.exec(delete(TrainStop).where(TrainStop.train_id == train.id))
    session.add_all(prepared)
    session.commit()
    return train_to_detail(session, train)


# --------------------------------------------------------------- schedules
@router.put("/trains/{number}/schedules/{journey_date}", response_model=ScheduleRead)
def set_seat_availability(
    number: str, journey_date: date, data: ScheduleSet, session: Session = Depends(get_session)
):
    """Create or update the run of a train on one date and set its available seats."""
    train = get_train_or_404(session, number)
    if journey_date < now_local().date():
        raise HTTPException(400, "Journey date cannot be in the past")
    if data.available_seats > train.total_seats:
        raise HTTPException(400, f"available_seats cannot exceed the train's total seats ({train.total_seats})")
    result = session.exec(
        update(Schedule)
        .where(Schedule.train_id == train.id, Schedule.journey_date == journey_date)
        .values(available_seats=data.available_seats)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount == 0:
        session.add(Schedule(train_id=train.id, journey_date=journey_date, available_seats=data.available_seats))
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(409, "Schedule was changed at the same time, please retry")
    return ScheduleRead(
        train_number=train.number,
        journey_date=journey_date,
        available_seats=data.available_seats,
        total_seats=train.total_seats,
        status="AVAILABLE" if data.available_seats > 0 else "SOLD_OUT",
    )


@router.get("/trains/{number}/schedules", response_model=list[ScheduleRead])
def list_schedules(number: str, session: Session = Depends(get_session)):
    train = get_train_or_404(session, number)
    rows = session.exec(
        select(Schedule)
        .where(Schedule.train_id == train.id, Schedule.journey_date >= now_local().date())
        .order_by(Schedule.journey_date)
    ).all()
    return [
        ScheduleRead(
            train_number=train.number, journey_date=r.journey_date, available_seats=r.available_seats,
            total_seats=train.total_seats, status="AVAILABLE" if r.available_seats > 0 else "SOLD_OUT",
        )
        for r in rows
    ]
