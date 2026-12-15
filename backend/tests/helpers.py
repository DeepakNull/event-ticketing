import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import update

from app.db.session import SessionLocal
from app.models import Event, Hold, Seat

EVENTS = "/api/v1/events"
HOLDS = "/api/v1/holds"


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def future(days: int = 30) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


def payload(**overrides) -> dict:
    data = {
        "title": "Rock Night",
        "description": "Live music under the stars",
        "venue": "Open Air Theatre",
        "starts_at": future(),
        "categories": [
            {"name": "VIP", "price_paise": 100000, "rows": 5, "seats_per_row": 10},        # 50 seats
            {"name": "General", "price_paise": 50000, "rows": 10, "seats_per_row": 10},    # 100 seats
        ],
    }
    data.update(overrides)
    return data


async def create_event(client, token, **overrides) -> dict:
    r = await client.post(EVENTS, json=payload(**overrides), headers=auth(token))
    assert r.status_code == 201, r.text
    return r.json()


async def publish(client, token, event_id) -> dict:
    r = await client.post(f"{EVENTS}/{event_id}/publish", headers=auth(token))
    assert r.status_code == 200, r.text
    return r.json()


async def set_seats(seat_ids, status, held_until=None) -> None:
    """Simulate what holds/orders do, by writing straight to the DB."""
    async with SessionLocal() as s:
        await s.execute(
            update(Seat).where(Seat.id.in_([uuid.UUID(i) for i in seat_ids]))
            .values(status=status, held_until=held_until)
        )
        await s.commit()


async def set_event_start(event_id, when) -> None:
    async with SessionLocal() as s:
        await s.execute(update(Event).where(Event.id == uuid.UUID(event_id)).values(starts_at=when))
        await s.commit()


async def age_hold(hold_id: str, minutes: int = 1) -> None:
    """Pretend a hold expired `minutes` ago (the hold row and its seats)."""
    past = datetime.now(timezone.utc) - timedelta(minutes=minutes)
    async with SessionLocal() as s:
        await s.execute(update(Hold).where(Hold.id == uuid.UUID(hold_id)).values(expires_at=past))
        await s.execute(update(Seat).where(Seat.hold_id == uuid.UUID(hold_id)).values(held_until=past))
        await s.commit()