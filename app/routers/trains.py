from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlmodel import Session, select

from app.database import get_session
from app.models import Schedule, Station
from app.schemas import ScheduleRead, SearchResponse, StationRead, TrainDetail
from app.services.trains import get_train_or_404, search_trains, train_to_detail

router = APIRouter(tags=["Find a train"])


@router.get("/stations", response_model=list[StationRead])
def list_stations(session: Session = Depends(get_session)):
    return session.exec(select(Station).order_by(Station.code)).all()


@router.get("/trains/search", response_model=SearchResponse)
def search(
    from_station: str = Query(min_length=2, max_length=5, description="Station code, e.g. NDLS"),
    to_station: str = Query(min_length=2, max_length=5, description="Station code, e.g. CNB"),
    journey_date: date = Query(alias="date", description="YYYY-MM-DD"),
    session: Session = Depends(get_session),
):
    items = search_trains(session, from_station, to_station, journey_date)
    return SearchResponse(count=len(items), trains=items)


@router.get("/trains/{number}", response_model=TrainDetail)
def train_details(number: str, session: Session = Depends(get_session)):
    train = get_train_or_404(session, number)
    if not train.is_active:
        raise HTTPException(404, f"Train '{number}' not found")
    return train_to_detail(session, train)


@router.get("/trains/{number}/availability", response_model=ScheduleRead)
def seat_availability(
    number: str,
    journey_date: date = Query(alias="date", description="YYYY-MM-DD"),
    session: Session = Depends(get_session),
):
    train = get_train_or_404(session, number)
    schedule = session.exec(
        select(Schedule).where(Schedule.train_id == train.id, Schedule.journey_date == journey_date)
    ).first()
    if not train.is_active or schedule is None:
        raise HTTPException(404, f"Train {number} has no service on {journey_date.isoformat()}")
    return ScheduleRead(
        train_number=train.number,
        journey_date=journey_date,
        available_seats=schedule.available_seats,
        total_seats=train.total_seats,
        status="AVAILABLE" if schedule.available_seats > 0 else "SOLD_OUT",
    )
