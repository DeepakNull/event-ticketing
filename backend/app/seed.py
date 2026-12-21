import asyncio
from datetime import datetime, timedelta, timezone

import argparse
import math
import random
import uuid

from sqlalchemy import delete, insert, update

from app.models import Category, Hold, Order, OrderItem, Payment, Refund, Seat, Ticket
from app.services.orders import new_ticket_code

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

ANALYTICS_TITLE = "Analytics Demo Festival"
N_BUYERS = 300


async def _delete_event_data(db, event_id) -> None:
    order_ids = select(Order.id).where(Order.event_id == event_id)
    await db.execute(delete(Refund).where(Refund.order_id.in_(order_ids)))
    await db.execute(delete(Payment).where(Payment.order_id.in_(order_ids)))
    await db.execute(delete(Ticket).where(Ticket.event_id == event_id))
    await db.execute(delete(OrderItem).where(OrderItem.order_id.in_(order_ids)))
    await db.execute(delete(Order).where(Order.event_id == event_id))
    await db.execute(update(Seat).where(Seat.event_id == event_id).values(hold_id=None))
    await db.execute(delete(Hold).where(Hold.event_id == event_id))
    await db.execute(delete(Seat).where(Seat.event_id == event_id))
    await db.execute(delete(Category).where(Category.event_id == event_id))
    await db.execute(delete(Event).where(Event.id == event_id))
    await db.commit()


async def seed_analytics(n_orders: int, reset: bool) -> None:
    """A big event with n_orders PAID orders spread over the last 48 hours (+ refunds, abandoned holds and orders)."""
    rng = random.Random(42)  # same seed = same data every run
    now = datetime.now(timezone.utc)
    pw_hash = hash_password(DEMO_PASSWORD)
    async with SessionLocal() as db:
        organizer = await get_or_create_user(db, *ORGANIZER, pw_hash)
        event = await db.scalar(select(Event).where(Event.organizer_id == organizer.id, Event.title == ANALYTICS_TITLE))
        if event is not None and not reset:
            print(f"skipped: '{ANALYTICS_TITLE}' already exists ({event.id}). Use --reset to rebuild it.")
            return
        if event is not None:
            await _delete_event_data(db, event.id)
            print("removed the old analytics event")

        emails = [f"seed-buyer-{i}@example.com" for i in range(N_BUYERS)]
        have = set((await db.scalars(select(User.email).where(User.email.in_(emails)))).all())
        db.add_all([User(email=e, password_hash=pw_hash, name=f"Buyer {i}", role="attendee")
                    for i, e in enumerate(emails) if e not in have])
        await db.commit()
        buyers = list((await db.scalars(select(User.id).where(User.email.in_(emails)))).all())

        # size the event so it can hold every ticket (~1.45 per order) with headroom
        total_seats = math.ceil(n_orders * 1.45 * 1.25)
        per_row = 50
        categories = [
            CategoryIn(name=name, price_paise=price, rows=min(100, max(1, math.ceil(total_seats * share / per_row))),
                       seats_per_row=per_row)
            for name, price, share in (("VIP", 150000, 0.10), ("Premium", 80000, 0.30), ("General", 40000, 0.60))
        ]
        event = Event(organizer_id=organizer.id, title=ANALYTICS_TITLE, description="Synthetic data for the dashboard.",
                      venue="Stadium Ground", starts_at=now + timedelta(days=14), status="published")
        db.add(event)
        await db.flush()
        await svc.add_categories_and_seats(db, event.id, categories)  # bypasses the 2,000-seat API cap on purpose
        await db.commit()

        price_of = {c.id: c.price_paise for c in (await db.scalars(select(Category).where(Category.event_id == event.id))).all()}
        pools: dict = {}
        for seat_id, category_id in (await db.execute(select(Seat.id, Seat.category_id).where(Seat.event_id == event.id))).all():
            pools.setdefault(category_id, []).append(seat_id)
        for pool in pools.values():
            rng.shuffle(pool)
        by_price = sorted(price_of, key=lambda c: -price_of[c])  # VIP, Premium, General

        window_start = now - timedelta(hours=48)
        holds, orders, items, tickets, payments, refunds, sold = [], [], [], [], [], [], []
        paid = 0
        while paid < n_orders:
            n_tickets = rng.choices([1, 2, 3], weights=[65, 25, 10])[0]
            cat = rng.choices(by_price, weights=[10, 30, 60])[0]
            if len(pools[cat]) < n_tickets:
                cat = next((c for c in by_price if len(pools[c]) >= n_tickets), None)
                if cat is None:
                    print("ran out of seats: lower --orders")
                    break
            seats_taken = [pools[cat].pop() for _ in range(n_tickets)]
            buyer = rng.choice(buyers)
            # betavariate(0.6, 0.6) is U-shaped: a launch rush and a last-minute rush with a quiet middle
            paid_at = min(window_start + timedelta(hours=48 * rng.betavariate(0.6, 0.6)), now - timedelta(minutes=1))
            amount = price_of[cat] * n_tickets
            refunded = rng.random() < 0.06
            hold_id, order_id, pay_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
            paid += 1
            holds.append(dict(id=hold_id, event_id=event.id, user_id=buyer, status="converted",
                              expires_at=paid_at + timedelta(minutes=5),
                              created_at=paid_at - timedelta(minutes=rng.randint(2, 9))))
            orders.append(dict(id=order_id, user_id=buyer, event_id=event.id, hold_id=hold_id,
                               status="refunded" if refunded else "paid", amount_paise=amount, currency="INR",
                               idempotency_key=f"seed-{paid}", gateway_order_id=f"order_seed_{paid}", paid_at=paid_at,
                               created_at=paid_at - timedelta(minutes=rng.randint(1, 4))))
            payments.append(dict(id=pay_id, order_id=order_id, gateway_payment_id=f"pay_seed_{paid}",
                                 status="refunded" if refunded else "captured", amount_paise=amount,
                                 method="upi", raw={}, created_at=paid_at))
            for seat_id in seats_taken:
                items.append(dict(id=uuid.uuid4(), order_id=order_id, seat_id=seat_id, price_paise=price_of[cat]))
                tickets.append(dict(id=uuid.uuid4(), order_id=order_id, event_id=event.id, seat_id=seat_id,
                                    user_id=buyer, code=new_ticket_code(),
                                    status="refunded" if refunded else "valid", created_at=paid_at))
            if refunded:
                refunds.append(dict(id=uuid.uuid4(), order_id=order_id, payment_id=pay_id, amount_paise=amount,
                                    status="processed", reason="seed",
                                    processed_at=min(paid_at + timedelta(hours=rng.randint(1, 20)), now),
                                    created_at=paid_at + timedelta(minutes=30)))
            else:
                sold.extend(seats_taken)

        for i in range(int(n_orders * 0.05)):  # customers who started paying but never finished
            at = window_start + timedelta(hours=48 * rng.random())
            hold_id = uuid.uuid4()
            holds.append(dict(id=hold_id, event_id=event.id, user_id=rng.choice(buyers), status="expired",
                              expires_at=at + timedelta(minutes=15), created_at=at))
            orders.append(dict(id=uuid.uuid4(), user_id=holds[-1]["user_id"], event_id=event.id, hold_id=hold_id,
                               status="expired", amount_paise=80000, currency="INR", idempotency_key=f"seed-unpaid-{i}",
                               gateway_order_id=f"order_seed_unpaid_{i}", paid_at=None, created_at=at))
        for _ in range(int(n_orders * 0.25)):  # holds that never became orders
            at = window_start + timedelta(hours=48 * rng.random())
            holds.append(dict(id=uuid.uuid4(), event_id=event.id, user_id=rng.choice(buyers), status="expired",
                              expires_at=at + timedelta(minutes=10), created_at=at))

        for model, data in ((Hold, holds), (Order, orders), (OrderItem, items), (Payment, payments),
                            (Ticket, tickets), (Refund, refunds)):
            if data:
                await db.execute(insert(model), data)
        for i in range(0, len(sold), 2000):
            await db.execute(update(Seat).where(Seat.id.in_(sold[i : i + 2000])).values(status="sold"))
        await db.commit()
        print(f"created '{ANALYTICS_TITLE}' ({event.id})")
        print(f"  {paid} paid orders ({len(refunds)} refunded), {len(tickets)} tickets, spread over the last 48 hours")
        print(f"  log in as {ORGANIZER[0]} (password {DEMO_PASSWORD}) and open this event's dashboard")
    await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.seed")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo", help="demo users and 3 published events")
    an = sub.add_parser("analytics", help="one big event with synthetic sales for the dashboard")
    an.add_argument("--orders", type=int, default=3000, help="number of PAID orders (default 3000)")
    an.add_argument("--reset", action="store_true", help="delete and rebuild the analytics event")
    args = parser.parse_args()
    asyncio.run(seed_demo() if args.cmd == "demo" else seed_analytics(args.orders, args.reset))


if __name__ == "__main__":
    main()