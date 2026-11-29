def auth_header(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def register(client, email, name="Asha Verma", password="Passw0rd123"):
    return client.post("/auth/register", json={"name": name, "email": email, "password": password})


def login(client, email, password="Passw0rd123"):
    return client.post("/auth/login", data={"username": email, "password": password})


def make_user(client, email, name="Asha Verma", password="Passw0rd123") -> dict:
    assert register(client, email, name, password).status_code == 201
    response = login(client, email, password)
    assert response.status_code == 200
    return auth_header(response.json()["access_token"])


def booking_payload(setup, names=("Asha Verma",), from_station="NDLS", to_station="CNB", **extra):
    payload = {
        "train_number": setup["number"],
        "journey_date": setup["date"],
        "from_station": from_station,
        "to_station": to_station,
        "passengers": [{"name": n, "age": 30} for n in names],
    }
    payload.update(extra)
    return payload


def seats_left(client, setup) -> int:
    response = client.get(f"/trains/{setup['number']}/availability", params={"date": setup["date"]})
    assert response.status_code == 200, response.text
    return response.json()["available_seats"]
