"""Station / train / route lookups and train search."""
from dataclasses import dataclass
from datetime import date, datetime, time

from fastapi import HTTPException
from sqlmodel import Session, select

from app.models import Schedule, Station, Train, TrainStop
from app.schemas import RouteStopOut, TrainDetail, TrainRead, TrainSearchItem
from app.timeutils import now_local


@dataclass
class RouteStop:
    station_id: int
    code: str
    name: str
    arrival: time | None  # None at the origin
    departure: time | None  # None at the destination
    fare_from_origin: float


def get_station_or_404(session: Session, code: str) -> Station:
    station = session.exec(select(Station).where(Station.code == code.upper())).first()
    if station is None:
        raise HTTPException(404, f"Station '{code.upper()}' not found")
    return station


def get_train_or_404(session: Session, number: str) -> Train:
    train = session.exec(select(Train).where(Train.number == number)).first()
    if train is None:
        raise HTTPException(404, f"Train '{number}' not found")
    return train


def get_route(session: Session, train: Train) -> list[RouteStop]:
    """Ordered stops: origin, intermediate stops, destination."""
    origin = session.get(Station, train.source_station_id)
    destination = session.get(Station, train.destination_station_id)
    rows = session.exec(
        select(TrainStop, Station)
        .join(Station, TrainStop.station_id == Station.id)
        .where(TrainStop.train_id == train.id)
        .order_by(TrainStop.stop_order)
    ).all()
    route = [RouteStop(origin.id, origin.code, origin.name, None, train.departure_time, 0.0)]
    for stop, station in rows:
        route.append(
            RouteStop(
                station.id, station.code, station.name,
                stop.arrival_time, stop.departure_time, stop.fare_from_origin,
            )
        )
    route.append(
        RouteStop(destination.id, destination.code, destination.name, train.arrival_time, None, train.fare)
    )
    return route


def find_segment(route: list[RouteStop], from_code: str, to_code: str):
    """Returns (from_stop, to_stop) if the train runs from -> to in that order, else None."""
    index = {stop.code: i for i, stop in enumerate(route)}
    if from_code not in index or to_code not in index or index[from_code] >= index[to_code]:
        return None
    return route[index[from_code]], route[index[to_code]]


def segment_fare(a: RouteStop, b: RouteStop) -> float:
    return round(b.fare_from_origin - a.fare_from_origin, 2)


def segment_minutes(a: RouteStop, b: RouteStop) -> int:
    dep, arr = a.departure, b.arrival
    return ((arr.hour * 60 + arr.minute) - (dep.hour * 60 + dep.minute)) % 1440


def departure_datetime(train: Train, journey_date: date) -> datetime:
    """Moment the train leaves its origin on the given journey date (local railway time)."""
    return datetime.combine(journey_date, train.departure_time)


def train_to_read(session: Session, train: Train) -> TrainRead:
    source = session.get(Station, train.source_station_id)
    destination = session.get(Station, train.destination_station_id)
    return TrainRead(
        number=train.number,
        name=train.name,
        source_station=source.code,
        destination_station=destination.code,
        departure_time=train.departure_time,
        arrival_time=train.arrival_time,
        fare=train.fare,
        total_seats=train.total_seats,
        is_active=train.is_active,
    )


def train_to_detail(session: Session, train: Train) -> TrainDetail:
    base = train_to_read(session, train)
    route = [
        RouteStopOut(
            station_code=s.code, station_name=s.name, arrival_time=s.arrival,
            departure_time=s.departure, fare_from_origin=s.fare_from_origin,
        )
        for s in get_route(session, train)
    ]
    return TrainDetail(**base.model_dump(), route=route)


def search_trains(session: Session, from_code: str, to_code: str, journey_date: date) -> list[TrainSearchItem]:
    from_code, to_code = from_code.strip().upper(), to_code.strip().upper()
    if from_code == to_code:
        raise HTTPException(400, "Source and destination stations must be different")
    get_station_or_404(session, from_code)
    get_station_or_404(session, to_code)
    now = now_local()
    if journey_date < now.date():
        raise HTTPException(400, "Journey date cannot be in the past")

    rows = session.exec(
        select(Train, Schedule)
        .join(Schedule, Schedule.train_id == Train.id)
        .where(Train.is_active == True, Schedule.journey_date == journey_date)  # noqa: E712
    ).all()

    items: list[TrainSearchItem] = []
    for train, schedule in rows:
        segment = find_segment(get_route(session, train), from_code, to_code)
        if segment is None:
            continue
        if departure_datetime(train, journey_date) <= now:
            continue  # already departed, cannot be booked
        a, b = segment
        items.append(
            TrainSearchItem(
                train_number=train.number,
                train_name=train.name,
                from_station=from_code,
                to_station=to_code,
                journey_date=journey_date,
                departure_time=a.departure,
                arrival_time=b.arrival,
                duration_minutes=segment_minutes(a, b),
                fare_per_passenger=segment_fare(a, b),
                available_seats=schedule.available_seats,
                status="AVAILABLE" if schedule.available_seats > 0 else "SOLD_OUT",
            )
        )
    if not items:
        raise HTTPException(
            404, f"No trains found from {from_code} to {to_code} on {journey_date.isoformat()}"
        )
    items.sort(key=lambda i: i.departure_time)
    return items
