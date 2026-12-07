import os

# Point the app at the TEST database BEFORE any app module creates its engine.
from app.core.config import Settings, get_settings

_s = Settings()
assert _s.test_database_url and _s.test_redis_url, "Set TEST_DATABASE_URL and TEST_REDIS_URL in .env"
assert _s.test_database_url.endswith("_test"), "Refusing to run tests on a non-test database"
os.environ["DATABASE_URL"] = _s.test_database_url
os.environ["REDIS_URL"] = _s.test_redis_url
os.environ["RATE_LIMIT_ENABLED"] = "false"
os.environ["ENV"] = "test"
get_settings.cache_clear()

import pytest_asyncio  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.db.session import engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Base  # noqa: E402

PASSWORD = "Passw0rd123"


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


@pytest_asyncio.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def _user_token(client, email: str, role: str) -> str:
    r = await client.post("/api/v1/auth/register",
                          json={"email": email, "password": PASSWORD, "name": "Test User", "role": role})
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