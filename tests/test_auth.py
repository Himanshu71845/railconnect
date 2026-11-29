from datetime import timedelta

from sqlmodel import Session, select

from app.database import engine
from app.email_dev import OUTBOX
from app.models import PasswordResetToken
from app.timeutils import utcnow
from tests.helpers import auth_header, login, make_user, register


# ------------------------------------------------------------ register / login
def test_register_success_never_returns_password(client):
    r = register(client, "asha@example.com")
    assert r.status_code == 201
    body = r.json()
    assert body["email"] == "asha@example.com"
    assert body["is_admin"] is False
    assert "password" not in body and "hashed_password" not in body


def test_register_duplicate_email_rejected_case_insensitively(client):
    assert register(client, "asha@example.com").status_code == 201
    r = register(client, "ASHA@Example.com")
    assert r.status_code == 409
    assert "already exists" in r.json()["detail"]


def test_register_weak_password_gives_useful_message_without_echoing_it(client):
    r = register(client, "asha@example.com", password="abc1")
    assert r.status_code == 422
    body = r.json()
    assert body["detail"] == "Validation failed"
    assert body["errors"][0]["field"] == "password"
    assert "at least 8 characters" in body["errors"][0]["message"]
    assert "abc1" not in r.text


def test_register_password_needs_letter_and_digit(client):
    assert register(client, "a@example.com", password="onlyletters").status_code == 422
    assert register(client, "b@example.com", password="12345678").status_code == 422


def test_register_invalid_email(client):
    r = register(client, "not-an-email")
    assert r.status_code == 422
    assert r.json()["errors"][0]["field"] == "email"


def test_login_success_returns_bearer_token(client):
    register(client, "asha@example.com")
    r = login(client, "asha@example.com")
    assert r.status_code == 200
    body = r.json()
    assert body["token_type"] == "bearer"
    assert body["access_token"] and body["expires_in"] == 30 * 60


def test_login_wrong_password_and_unknown_user_look_identical(client):
    register(client, "asha@example.com")
    wrong = login(client, "asha@example.com", "WrongPass999")
    unknown = login(client, "nobody@example.com")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


# ---------------------------------------------------------- protected access
def test_profile_requires_token(client):
    assert client.get("/users/me").status_code == 401
    assert client.get("/users/me", headers=auth_header("garbage.token.value")).status_code == 401


def test_profile_returns_own_data(client, user_headers):
    r = client.get("/users/me", headers=user_headers)
    assert r.status_code == 200
    assert r.json()["email"] == "asha@example.com"


# ------------------------------------------------------------------- logout
def test_logout_revokes_the_token(client, user_headers):
    assert client.get("/users/me", headers=user_headers).status_code == 200
    assert client.post("/auth/logout", headers=user_headers).status_code == 200
    r = client.get("/users/me", headers=user_headers)
    assert r.status_code == 401
    assert "revoked" in r.json()["detail"].lower()
    # Logging out twice with the same token is also refused
    assert client.post("/auth/logout", headers=user_headers).status_code == 401


def test_logout_only_revokes_that_one_token(client):
    register(client, "asha@example.com")
    first = auth_header(login(client, "asha@example.com").json()["access_token"])
    second = auth_header(login(client, "asha@example.com").json()["access_token"])
    client.post("/auth/logout", headers=first)
    assert client.get("/users/me", headers=first).status_code == 401
    assert client.get("/users/me", headers=second).status_code == 200


# ----------------------------------------------- forgot / reset password flow
def _request_reset(client, email):
    r = client.post("/auth/forgot-password", json={"email": email})
    assert r.status_code == 200
    return r


def test_forgot_password_does_not_reveal_whether_email_exists(client):
    register(client, "asha@example.com")
    known = _request_reset(client, "asha@example.com").json()
    unknown = _request_reset(client, "ghost@example.com").json()
    assert known == unknown
    assert len(OUTBOX) == 1  # only the real account got a (simulated) email


def test_full_reset_flow(client):
    register(client, "asha@example.com")
    old_headers = auth_header(login(client, "asha@example.com").json()["access_token"])

    response = _request_reset(client, "asha@example.com")
    reset_token = OUTBOX[0]["body"].split()[-1]
    assert reset_token not in response.text  # the token only appears in the simulated email

    r = client.post("/auth/reset-password", json={"token": reset_token, "new_password": "NewPassw0rd456"})
    assert r.status_code == 200

    assert login(client, "asha@example.com", "Passw0rd123").status_code == 401  # old password dead
    assert login(client, "asha@example.com", "NewPassw0rd456").status_code == 200
    assert client.get("/users/me", headers=old_headers).status_code == 401  # old sessions dead


def test_reset_token_works_only_once(client):
    register(client, "asha@example.com")
    _request_reset(client, "asha@example.com")
    token = OUTBOX[0]["body"].split()[-1]
    assert client.post("/auth/reset-password", json={"token": token, "new_password": "NewPassw0rd456"}).status_code == 200
    again = client.post("/auth/reset-password", json={"token": token, "new_password": "Another1Pass99"})
    assert again.status_code == 400
    assert "already been used" in again.json()["detail"]
    assert login(client, "asha@example.com", "NewPassw0rd456").status_code == 200


def test_expired_reset_token_is_rejected(client):
    register(client, "asha@example.com")
    _request_reset(client, "asha@example.com")
    token = OUTBOX[0]["body"].split()[-1]
    with Session(engine) as session:
        record = session.exec(select(PasswordResetToken)).one()
        record.expires_at = utcnow() - timedelta(minutes=1)
        session.add(record)
        session.commit()
    r = client.post("/auth/reset-password", json={"token": token, "new_password": "NewPassw0rd456"})
    assert r.status_code == 400
    assert "expired" in r.json()["detail"]
    assert login(client, "asha@example.com", "Passw0rd123").status_code == 200  # password unchanged


def test_unknown_or_malformed_reset_token_rejected(client):
    r = client.post("/auth/reset-password", json={"token": "x" * 43, "new_password": "NewPassw0rd456"})
    assert r.status_code == 400
    r = client.post("/auth/reset-password", json={"token": "short", "new_password": "NewPassw0rd456"})
    assert r.status_code == 422


def test_new_reset_request_invalidates_the_previous_token(client):
    register(client, "asha@example.com")
    _request_reset(client, "asha@example.com")
    _request_reset(client, "asha@example.com")
    first, second = (m["body"].split()[-1] for m in OUTBOX)
    body = {"new_password": "NewPassw0rd456"}
    assert client.post("/auth/reset-password", json={"token": first, **body}).status_code == 400
    assert client.post("/auth/reset-password", json={"token": second, **body}).status_code == 200


def test_reset_password_must_follow_password_rules(client):
    register(client, "asha@example.com")
    _request_reset(client, "asha@example.com")
    token = OUTBOX[0]["body"].split()[-1]
    assert client.post("/auth/reset-password", json={"token": token, "new_password": "weak"}).status_code == 422
    # the token was not burned by the invalid request
    assert client.post("/auth/reset-password", json={"token": token, "new_password": "NewPassw0rd456"}).status_code == 200
