# Screenshot walkthrough

Delete this file before submitting if you like. It is a script for capturing the 8 required screenshots from
**http://127.0.0.1:8000/docs** (Swagger UI). Save each image in `screenshots/` with the exact file name shown.

Before you start: `.env` filled in, then `uvicorn app.main:app --reload`.
**Hide or crop** every password, `access_token` and reset token (draw a black box before saving).

Use a journey date in the future, for example 7 days from today.

## 1. `01_signup_login.png`
- `POST /auth/register` body: `{"name":"Asha Verma","email":"asha@example.com","password":"Passw0rd123"}` -> 201
- `POST /auth/login` username `asha@example.com` + password -> 200 (blur the token)

## 2. `02_failed_login_unauthorized.png`
- `POST /auth/login` with a wrong password -> 401 `Incorrect email or password`
- `GET /users/me` without authorizing -> 401 `Not authenticated`
- (extra) `POST /admin/stations` as a normal user -> 403

## 3. `03_forgot_reset_password.png`
- `POST /auth/forgot-password` `{"email":"asha@example.com"}` -> 200 generic message
- Copy the token from the server console (`DEV EMAIL`) -> `POST /auth/reset-password` -> 200 (blur the token)
- Reuse the same token -> 400 `already been used`

## 4. `04_admin_add_train.png`
Log in as the admin from `.env`, click **Authorize**, then:
- `POST /admin/stations` for `NDLS` (New Delhi, Delhi) and `CNB` (Kanpur Central, Kanpur)
- `POST /admin/trains`:
  `{"number":"12401","name":"Ganga Demo Express","source_station":"NDLS","destination_station":"CNB","departure_time":"06:00:00","arrival_time":"11:30:00","fare":450,"total_seats":72}` -> 201
- `PUT /admin/trains/12401/schedules/{date}` `{"available_seats":72}` -> 200

(Shortcut: `python -m scripts.seed_demo` creates demo data; still show the admin call for the screenshot.)

## 5. `05_search_train_seats.png`
- `GET /trains/search?from_station=NDLS&to_station=CNB&date=<date>` -> fare, timings, seats
- `GET /trains/12401/availability?date=<date>`

## 6. `06_book_ticket_pnr.png`
Authorize as Asha, then `POST /bookings`:
`{"train_number":"12401","journey_date":"<date>","from_station":"NDLS","to_station":"CNB","passengers":[{"name":"Asha Verma","age":29}]}` -> 201 with `pnr`

## 7. `07_view_cancel_booking.png`
- `GET /bookings` and `GET /bookings/{pnr}`
- `POST /bookings/{pnr}/cancel` -> status `CANCELLED`
- `GET /trains/12401/availability?date=<date>` -> seats back to 72
- (extra) cancel again -> 409

## 8. `08_tests_passing.png`
Run `pytest -v` in the terminal and capture the green summary.
