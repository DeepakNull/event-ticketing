import uuid

from app.core.security import create_access_token

REGISTER = "/api/v1/auth/register"
LOGIN = "/api/v1/auth/login"
ME = "/api/v1/me"


def body(**overrides):
    data = {"email": "asha@example.com", "password": "Passw0rd123", "name": "Asha"}
    data.update(overrides)
    return data


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def test_register_ok(client):
    r = await client.post(REGISTER, json=body())
    assert r.status_code == 201
    data = r.json()
    assert data["email"] == "asha@example.com"
    assert data["role"] == "attendee"
    assert "password" not in data and "password_hash" not in data


async def test_register_duplicate_email_409(client):
    await client.post(REGISTER, json=body())
    r = await client.post(REGISTER, json=body(email="ASHA@example.com"))  # same email, different case
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "EMAIL_TAKEN"


async def test_register_weak_password_422(client):
    for pw in ["short1", "onlyletters", "12345678"]:  # too short / no digit / no letter
        r = await client.post(REGISTER, json=body(password=pw))
        assert r.status_code == 422
        assert r.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_login_ok(client):
    await client.post(REGISTER, json=body())
    r = await client.post(LOGIN, json={"email": "asha@example.com", "password": "Passw0rd123"})
    assert r.status_code == 200
    data = r.json()
    assert data["token_type"] == "bearer" and data["access_token"]
    me = await client.get(ME, headers=auth(data["access_token"]))
    assert me.status_code == 200 and me.json()["email"] == "asha@example.com"


async def test_login_wrong_password_401(client):
    await client.post(REGISTER, json=body())
    r = await client.post(LOGIN, json={"email": "asha@example.com", "password": "WrongPass999"})
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "INVALID_CREDENTIALS"


async def test_me_without_token_401(client):
    r = await client.get(ME)
    assert r.status_code == 401


async def test_me_with_expired_token_401(client):
    user_id = (await client.post(REGISTER, json=body())).json()["id"]
    expired = create_access_token(uuid.UUID(user_id), expires_minutes=-1)
    r = await client.get(ME, headers=auth(expired))
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "TOKEN_EXPIRED"


async def test_attendee_blocked_from_organizer_route(client, attendee_token, organizer_token):
    r = await client.get("/api/v1/organizer/ping", headers=auth(attendee_token))
    assert r.status_code == 403
    r = await client.get("/api/v1/organizer/ping", headers=auth(organizer_token))
    assert r.status_code == 200