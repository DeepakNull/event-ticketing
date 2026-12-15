"""200 users race for ONE seat against a running server.
Usage (server must be running, seed must have been run):  python -m scripts.hammer_one_seat
"""
import asyncio
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import func, select

from app.core.security import create_access_token, hash_password
from app.db.session import SessionLocal, engine
from app.models import Hold, Seat, User
from app.schemas.event import CategoryIn, EventCreate
from app.services import events as events_svc

BASE_URL = "http://localhost:8000"
N_USERS = 200
ORGANIZER_EMAIL = "demo-organizer@example.com"


async def prepare():
    emails = [f"hammer-{i}@example.com" for i in range(N_USERS)]
    async with SessionLocal() as db:
        organizer = await db.scalar(select(User).where(User.email == ORGANIZER_EMAIL))
        if organizer is None:
            sys.exit("Demo organizer not found. Run: python -m app.seed demo")

        have = set((await db.scalars(select(User.email).where(User.email.in_(emails)))).all())
        missing = [e for e in emails if e not in have]
        if missing:
            pw_hash = hash_password("HammerPass123")  # once, not 200 times
            db.add_all([User(email=e, password_hash=pw_hash, name=e.split("@")[0], role="attendee") for e in missing])
            await db.commit()
        users = (await db.scalars(select(User).where(User.email.in_(emails)))).all()

        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        data = EventCreate(
            title=f"Hammer Test {stamp}", venue="Test Hall",
            starts_at=datetime.now(timezone.utc) + timedelta(days=7),
            categories=[CategoryIn(name="General", price_paise=10000, rows=1, seats_per_row=5)],
        )
        event = await events_svc.create_event(db, organizer, data)
        await events_svc.publish_event(db, event)
        seat_id = await db.scalar(
            select(Seat.id).where(Seat.event_id == event.id).order_by(Seat.seat_number).limit(1)
        )
        tokens = [create_access_token(u.id) for u in users]
        return event.id, seat_id, tokens


async def main() -> int:
    event_id, seat_id, tokens = await prepare()
    print(f"event {event_id}, seat {seat_id}, {len(tokens)} users racing...")

    async with httpx.AsyncClient(
        base_url=BASE_URL, timeout=60, limits=httpx.Limits(max_connections=N_USERS)
    ) as client:
        responses = await asyncio.gather(
            *[
                client.post(
                    f"/api/v1/events/{event_id}/holds",
                    json={"seat_ids": [str(seat_id)]},
                    headers={"Authorization": f"Bearer {t}"},
                )
                for t in tokens
            ],
            return_exceptions=True,
        )

    codes = Counter(r.status_code if isinstance(r, httpx.Response) else type(r).__name__ for r in responses)
    ok, conflicts = codes.pop(201, 0), codes.pop(409, 0)
    print(f"{ok} success, {conflicts} conflicts")
    if codes:
        print(f"UNEXPECTED responses: {dict(codes)}")

    async with SessionLocal() as db:
        held = await db.scalar(
            select(func.count()).select_from(Seat).where(Seat.event_id == event_id, Seat.status == "held")
        )
        active = await db.scalar(
            select(func.count()).select_from(Hold).where(Hold.event_id == event_id, Hold.status == "active")
        )
    print(f"database: {held} seat held, {active} active hold")
    await engine.dispose()

    passed = ok == 1 and conflicts == N_USERS - 1 and not codes and held == 1 and active == 1
    print("PASS" if passed else "FAIL")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))