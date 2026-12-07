import asyncio
import sys
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.core.security import hash_password
from app.db.session import SessionLocal, engine
from app.models import Event, User
from app.schemas.event import CategoryIn, EventCreate
from app.services import events as svc

DEMO_PASSWORD = "DemoPass123"
ORGANIZER = ("demo-organizer@example.com", "Demo Organizer", "organizer")
ATTENDEES = [
    ("demo-attendee1@example.com", "Asha Attendee", "attendee"),
    ("demo-attendee2@example.com", "Ravi Attendee", "attendee"),
    ("demo-attendee3@example.com", "Meera Attendee", "attendee"),
]


def demo_events(now: datetime) -> list[EventCreate]:
    return [
        EventCreate(  # 50 seats
            title="Indie Music Night", description="An open-air evening of indie bands.",
            venue="Open Air Theatre", starts_at=now + timedelta(days=14),
            categories=[CategoryIn(name="General", price_paise=30000, rows=5, seats_per_row=10)],
        ),
        EventCreate(  # 500 seats in 3 categories: this one is reused for the load test
            title="Campus Fest: Main Concert", description="The big headline night of the fest.",
            venue="Main Auditorium", starts_at=now + timedelta(days=21),
            categories=[
                CategoryIn(name="VIP", price_paise=150000, rows=5, seats_per_row=20),       # 100
                CategoryIn(name="Premium", price_paise=80000, rows=10, seats_per_row=20),   # 200
                CategoryIn(name="General", price_paise=40000, rows=10, seats_per_row=20),   # 200
            ],
        ),
        EventCreate(  # free, 100 seats
            title="Free Coding Meetup", description="Talks, pizza and pair programming.",
            venue="CS Seminar Hall", starts_at=now + timedelta(days=7),
            categories=[CategoryIn(name="Open", price_paise=0, rows=10, seats_per_row=10)],
        ),
    ]


async def get_or_create_user(db, email, name, role, pw_hash) -> User:
    user = await db.scalar(select(User).where(User.email == email))
    if user is None:
        user = User(email=email, password_hash=pw_hash, name=name, role=role)
        db.add(user)
        await db.commit()
        print(f"created user  {email}")
    return user


async def seed_demo() -> None:
    pw_hash = hash_password(DEMO_PASSWORD)  # hash once, reuse for every demo user
    async with SessionLocal() as db:
        organizer = await get_or_create_user(db, *ORGANIZER, pw_hash)
        for email, name, role in ATTENDEES:
            await get_or_create_user(db, email, name, role, pw_hash)

        for data in demo_events(datetime.now(timezone.utc)):
            exists = await db.scalar(
                select(Event.id).where(Event.organizer_id == organizer.id, Event.title == data.title)
            )
            if exists:
                print(f"skipped event {data.title!r} (already there)")
                continue
            event = await svc.create_event(db, organizer, data)
            await svc.publish_event(db, event)
            print(f"created event {data.title!r}")
    await engine.dispose()
    print(f"\nDemo logins use password: {DEMO_PASSWORD}")


def main() -> None:
    if len(sys.argv) != 2 or sys.argv[1] != "demo":
        sys.exit("usage: python -m app.seed demo")
    asyncio.run(seed_demo())


if __name__ == "__main__":
    main()