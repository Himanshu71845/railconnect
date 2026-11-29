"""Test setup. Environment is configured BEFORE the app is imported, so the tests always use
a throw-away SQLite file and can never touch your real railconnect.db or .env secrets."""
import os
import tempfile
from pathlib import Path

_tmp = tempfile.mkdtemp(prefix="railconnect-tests-")
os.environ["SECRET_KEY"] = "test-only-secret-key-0123456789-abcdefghijklmnop"
os.environ["DATABASE_URL"] = f"sqlite:///{Path(_tmp, 'test.db').as_posix()}"
os.environ["BCRYPT_ROUNDS"] = "4"  # fast hashing for tests
os.environ["ACCESS_TOKEN_EXPIRE_MINUTES"] = "30"
os.environ["RESET_TOKEN_EXPIRE_MINUTES"] = "15"
os.environ["CANCELLATION_CUTOFF_HOURS"] = "2"
os.environ["ADMIN_NAME"] = "Test Admin"
os.environ["ADMIN_EMAIL"] = "admin@test.example"
os.environ["ADMIN_PASSWORD"] = "AdminPass123"

from datetime import timedelta  # noqa: E402

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlmodel import SQLModel  # noqa: E402

from app.database import engine  # noqa: E402
from app.email_dev import OUTBOX  # noqa: E402
from app.main import app  # noqa: E402
from app.timeutils import now_local  # noqa: E402
from tests.helpers import auth_header, make_user  # noqa: E402


@pytest.fixture()
def client():
    SQLModel.metadata.drop_all(engine)
    SQLModel.metadata.create_all(engine)
    OUTBOX.clear()
    with TestClient(app) as test_client:  # runs startup -> creates the admin account
        yield test_client


@pytest.fixture()
def admin_headers(client):
    response = client.post(
        "/auth/login", data={"username": "admin@test.example", "password": "AdminPass123"}
    )
    assert response.status_code == 200, response.text
    return auth_header(response.json()["access_token"])


@pytest.fixture()
def user_headers(client):
    return make_user(client, "asha@example.com")


@pytest.fixture()
def other_headers(client):
    return make_user(client, "ravi@example.com", name="Ravi Kumar")


@pytest.fixture()
def journey_date():
    return (now_local().date() + timedelta(days=7)).isoformat()


@pytest.fixture()
def train_setup(client, admin_headers, journey_date):
    """Stations NDLS, ALJN, CNB and train 12345 (NDLS -> CNB, 10 seats total, 5 available)."""
    for code, name, city in [
        ("NDLS", "New Delhi", "Delhi"),
        ("ALJN", "Aligarh Junction", "Aligarh"),
        ("CNB", "Kanpur Central", "Kanpur"),
    ]:
        r = client.post("/admin/stations", json={"code": code, "name": name, "city": city}, headers=admin_headers)
        assert r.status_code == 201, r.text
    r = client.post(
        "/admin/trains",
        json={
            "number": "12345", "name": "Test Express",
            "source_station": "NDLS", "destination_station": "CNB",
            "departure_time": "06:00:00", "arrival_time": "11:30:00",
            "fare": 450, "total_seats": 10,
        },
        headers=admin_headers,
    )
    assert r.status_code == 201, r.text
    r = client.put(
        f"/admin/trains/12345/schedules/{journey_date}", json={"available_seats": 5}, headers=admin_headers
    )
    assert r.status_code == 200, r.text
    return {"number": "12345", "date": journey_date}
