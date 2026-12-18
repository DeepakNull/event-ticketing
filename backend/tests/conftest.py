import os
import uuid

from app.core.config import Settings, get_settings
from app.services.payment_gateway import get_gateway  # noqa: E402

# Point the app at the TEST database/Redis BEFORE any app module creates its engine.
_s = Settings()
assert _s.test_database_url and _s.test_redis_url, "Set TEST_DATABASE_URL and TEST_REDIS_URL in .env"
assert _s.test_database_url.endswith("_test"), "Refusing to run tests on a non-test database"
assert _s.test_redis_url.endswith("/1"), "Tests must use Redis DB 1"
os.environ["DATABASE_URL"] = _s.test_database_url
os.environ["REDIS_URL"] = _s.test_redis_url
os.environ["RATE_LIMIT_ENABLED"] = "false"
os.environ["RUN_BACKGROUND_JOBS"] = "false"
os.environ["REDIS_GATE_ENABLED"] = "true"
os.environ["HOLD_TTL_SECONDS"] = "600"
os.environ["MAX_SEATS_PER_HOLD"] = "6"
os.environ["ENV"] = "test"
os.environ["PAYMENT_GATEWAY"] = "fake"
get_settings.cache_clear()

import pytest_asyncio  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core.redis import redis_client  # noqa: E402
from app.core.security import create_access_token, hash_password  # noqa: E402
from app.db.session import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Base, User  # noqa: E402

PASSWORD = "Passw0rd123"
_PW_HASH = hash_password(PASSWORD)  # hashed once: argon2 is deliberately slow


@pytest_asyncio.fixture(scope="session", loop_scope="session", autouse=True)
async def _create_schema():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield


@pytest_asyncio.fixture(autouse=True)
async def _clean_tables():
    yield
    async with engine.begin() as conn:
        names = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
        await conn.execute(text(f"TRUNCATE {names} CASCADE"))


@pytest_asyncio.fixture(autouse=True)
async def _flush_redis():
    await redis_client.flushdb()  # DB 1 only (asserted above)
    yield

@pytest_asyncio.fixture(autouse=True)
async def _reset_fake_gateway():
    get_gateway().reset()
    yield

@pytest_asyncio.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def _user_token(client, email: str, role: str) -> str:
    r = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": PASSWORD, "name": "Test User", "role": role},
    )
    assert r.status_code == 201, r.text
    r = await client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


@pytest_asyncio.fixture
async def attendee_token(client):
    return await _user_token(client, "attendee@example.com", "attendee")


@pytest_asyncio.fixture
async def organizer_token(client):
    return await _user_token(client, "organizer@example.com", "organizer")


@pytest_asyncio.fixture
async def other_organizer_token(client):
    return await _user_token(client, "other-organizer@example.com", "organizer")


@pytest_asyncio.fixture
async def make_users():
    """make(n) inserts n attendees directly (fast) and returns [{'id', 'headers'}, ...]."""

    async def make(n: int) -> list[dict]:
        users = [
            User(email=f"user{i}-{uuid.uuid4().hex[:8]}@example.com", password_hash=_PW_HASH,
                 name=f"User {i}", role="attendee")
            for i in range(n)
        ]
        async with SessionLocal() as s:
            s.add_all(users)
            await s.commit()
        return [
            {"id": u.id, "headers": {"Authorization": f"Bearer {create_access_token(u.id)}"}}
            for u in users
        ]

    return make