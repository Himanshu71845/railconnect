"""Fill the database with fictional demo data (stations, trains, 14 days of schedules).

    python -m scripts.seed_demo

Safe to run more than once. Needs the same .env as the server.
"""
from datetime import time, timedelta

from sqlmodel import Session, select

from app.database import engine, init_db
from app.models import Schedule, Station, Train, TrainStop
from app.timeutils import now_local

STATIONS = [
    ("NDLS", "New Delhi", "Delhi"),
    ("ALJN", "Aligarh Junction", "Aligarh"),
    ("TDLX", "Tundla Junction", "Firozabad"),
    ("CNB", "Kanpur Central", "Kanpur"),
    ("PRYJ", "Prayagraj Junction", "Prayagraj"),
]

# number, name, source, destination, departs, arrives, fare, seats, [(station, arr, dep, fare_from_origin)]
TRAINS = [
    ("12401", "Ganga Demo Express", "NDLS", "CNB", time(6, 0), time(11, 30), 450.0, 72,
     [("ALJN", time(7, 30), time(7, 35), 150.0), ("TDLX", time(8, 50), time(8, 55), 260.0)]),
    ("12402", "Kanpur Demo Shatabdi", "NDLS", "CNB", time(16, 0), time(20, 10), 900.0, 60, []),
    ("12501", "Sangam Demo Mail", "CNB", "PRYJ", time(21, 0), time(0, 30), 300.0, 120, []),
]


def main() -> None:
    init_db()
    with Session(engine) as session:
        by_code = {}
        for code, name, city in STATIONS:
            st = session.exec(select(Station).where(Station.code == code)).first()
            if st is None:
                st = Station(code=code, name=name, city=city)
                session.add(st)
                session.commit()
                session.refresh(st)
            by_code[code] = st

        today = now_local().date()
        for number, name, src, dst, dep, arr, fare, seats, stops in TRAINS:
            train = session.exec(select(Train).where(Train.number == number)).first()
            if train is None:
                train = Train(
                    number=number, name=name, source_station_id=by_code[src].id,
                    destination_station_id=by_code[dst].id, departure_time=dep, arrival_time=arr,
                    fare=fare, total_seats=seats,
                )
                session.add(train)
                session.commit()
                session.refresh(train)
                for order, (code, s_arr, s_dep, s_fare) in enumerate(stops, start=1):
                    session.add(TrainStop(
                        train_id=train.id, station_id=by_code[code].id, stop_order=order,
                        arrival_time=s_arr, departure_time=s_dep, fare_from_origin=s_fare,
                    ))
                session.commit()
            for offset in range(14):
                day = today + timedelta(days=offset)
                exists = session.exec(
                    select(Schedule).where(Schedule.train_id == train.id, Schedule.journey_date == day)
                ).first()
                if exists is None:
                    session.add(Schedule(train_id=train.id, journey_date=day, available_seats=seats))
            session.commit()
    print("Demo data ready: stations NDLS, ALJN, TDLX, CNB, PRYJ; trains 12401, 12402, 12501.")


if __name__ == "__main__":
    main()
