# 🚆 RailConnect

A mini railway booking backend built with **FastAPI**, **SQLModel** and **SQLite**.
Administrators add stations, trains, routes, fares and seat availability. Passengers register, log in,
search trains, book tickets (and get a **PNR**), view their bookings and cancel them. Seat counts stay
correct even when many people book or cancel at the same moment.

All data is fictional. There is no frontend and no real IRCTC or payment integration (payment is simulated).

## Features

| Area | What it does |
|---|---|
| **Accounts** | Register, log in, bcrypt password hashing, JWT (python-jose), logout (server-side token revocation), forgot / reset password, own profile and own bookings only |
| **Admin** | Add/update stations, add/update/deactivate/activate trains, set intermediate stops with timings and fares, set seat availability per journey date. Admin-only (403 for normal users) |
| **Search** | By source station, destination station and date. Shows timings, fare, seats left, handles unknown stations, wrong direction, past dates and "no trains" |
| **Booking** | Unique 10-digit PNR, 1-6 passengers per booking, booking history, cancellation with refund simulation, seat count updated on book and cancel |
| **Reliability** | SQLite database, input validation with readable errors, DB transactions, atomic seat updates (no overselling), idempotent cancellation (seats released once), automated tests |

## Packages

Python 3.11+ and: `fastapi`, `uvicorn[standard]`, `sqlmodel`, `pydantic-settings`, `python-jose[cryptography]`,
`bcrypt`, `email-validator`, `python-multipart` (login form), `httpx` (test client), `pytest`, `tzdata` (time zones on Windows).

## Installation

```bash
git clone https://github.com/YOUR-USERNAME/railconnect.git
cd railconnect

python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env               # Windows: copy .env.example .env
```

Open `.env` and set real values. Generate a secret key with:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

| Variable | Meaning |
|---|---|
| `SECRET_KEY` | **Required.** Signs JWTs (min 32 chars). Never commit it. |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD`, `ADMIN_NAME` | First administrator, created automatically on startup |
| `DATABASE_URL` | Default `sqlite:///./railconnect.db` |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Default 30 |
| `RESET_TOKEN_EXPIRE_MINUTES` | Default 15 |
| `CANCELLATION_CUTOFF_HOURS` | No cancellation within this many hours of departure (default 2) |

## Run the server

```bash
uvicorn app.main:app --reload
```

Open **http://127.0.0.1:8000/docs**. Click **Authorize** and log in with your e-mail as the *username*.

Optional: load fictional demo stations, trains and 14 days of schedules:

```bash
python -m scripts.seed_demo
```

## Run the tests

```bash
pytest -v
```

Tests use a temporary SQLite file and their own secrets, so they never touch your real database or `.env`.
They cover successful and failed requests for every area, plus real multi-threaded races
(10 people fighting for 5 seats, 8 simultaneous cancellations of one ticket).

## Important endpoints

| Method | Endpoint | Who | Purpose |
|---|---|---|---|
| POST | `/auth/register` | public | Create an account |
| POST | `/auth/login` | public | Get a JWT (form: `username` = email, `password`) |
| POST | `/auth/logout` | user | Revoke the current token |
| POST | `/auth/forgot-password` | public | Send (simulated) reset token |
| POST | `/auth/reset-password` | public | Set a new password with the token |
| GET | `/users/me` | user | Own profile |
| POST | `/admin/stations` | admin | Add a station |
| POST | `/admin/trains` | admin | Add a train |
| PATCH | `/admin/trains/{number}` | admin | Update name, timings, fare, seats |
| PATCH | `/admin/trains/{number}/deactivate` | admin | Stop sales for a train |
| PUT | `/admin/trains/{number}/route` | admin | Set intermediate stops, timings, fares |
| PUT | `/admin/trains/{number}/schedules/{date}` | admin | Set seat availability for a date |
| GET | `/trains/search?from_station=NDLS&to_station=CNB&date=YYYY-MM-DD` | public | Find trains, fare, seats |
| GET | `/trains/{number}/availability?date=YYYY-MM-DD` | public | Seats left |
| POST | `/bookings` | user | Book a ticket, receive a PNR |
| GET | `/bookings` | user | Own booking history (`?status=CONFIRMED/CANCELLED`) |
| GET | `/bookings/{pnr}` | user | One of your bookings |
| POST | `/bookings/{pnr}/cancel` | user | Cancel and release seats |

## How the tricky parts work

**No overselling (two people, one seat).** Seats are taken with a single conditional statement:
`UPDATE ... SET available_seats = available_seats - n WHERE id = ? AND available_seats >= n`.
The database lets only one writer through at a time, and we check that exactly one row changed. If it did
not, the request gets `409 Sold out`. A `CHECK (available_seats >= 0)` constraint is the safety net.
The booking row is inserted in the same transaction, so either both happen or neither does.

**No repeated seat release.** Cancellation only succeeds for the request that flips the booking from
`CONFIRMED` to `CANCELLED` (`WHERE status = 'CONFIRMED'`). Every other attempt gets `409`, so seats are
released exactly once, even with simultaneous requests.

**Double booking.** The same passenger name cannot hold two confirmed tickets on the same train and date for
overlapping legs of the journey.

**Logout.** JWTs are stateless, so every token carries a unique id (`jti`). Logout stores that id in a
`revoked_tokens` table and every protected request checks it. Tokens also expire on their own (30 min default).
Resetting a password bumps the user's `token_version`, which invalidates all older tokens.

**Forgot / reset password.** `/auth/forgot-password` always gives the same answer (it never reveals whether an
email is registered). A random token is created, only its SHA-256 hash is stored, it expires after 15 minutes
and it can be used once (consumed atomically). A new request invalidates older tokens. The "email" is simulated:
it is printed in the server console (look for `===== DEV EMAIL =====`) and never returned by the API.

**Passwords and secrets.** Passwords are hashed with bcrypt. Secrets come from environment variables. Validation
errors never echo submitted values back.

## Project layout

```
app/
  main.py          app, startup, error format
  config.py        settings from environment
  database.py      engine, sessions, SQLite pragmas
  models.py        tables
  schemas.py       request/response models and validation
  security.py      bcrypt + JWT helpers
  deps.py          current-user and admin guards
  email_dev.py     simulated email
  routers/         auth, users, admin, trains, bookings
  services/        search + booking/cancellation transactions
scripts/seed_demo.py
tests/
screenshots/
```

## Screenshots

Taken from my own running application. Tokens and passwords are hidden.

### 1. Signup and login
![Signup and login](screenshots/01_signup_login.png)

### 2. Failed login and unauthorized access
![Failed login and unauthorized access](screenshots/02_failed_login_unauthorized.png)

### 3. Forgot password and reset password
![Forgot and reset password](screenshots/03_forgot_reset_password.png)

### 4. Admin adding a train
![Admin adds a train](screenshots/04_admin_add_train.png)

### 5. Searching for a train and checking seats
![Search and seat availability](screenshots/05_search_train_seats.png)

### 6. Booking a ticket and receiving a PNR
![Booking with PNR](screenshots/06_book_ticket_pnr.png)

### 7. Viewing and cancelling a booking
![View and cancel booking](screenshots/07_view_cancel_booking.png)

### 8. Tests running successfully
![Tests passing](screenshots/08_tests_passing.png)
