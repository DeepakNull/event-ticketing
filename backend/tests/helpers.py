import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import update

from app.db.session import SessionLocal
from app.models import Event, Hold, Seat, Ticket
from sqlalchemy import func, select  

from app.services.payment_gateway import build_razorpay_event, get_gateway


FREE_CATEGORIES = [{"name": "Open", "price_paise": 0, "rows": 2, "seats_per_row": 5}]

EVENTS = "/api/v1/events"
HOLDS = "/api/v1/holds"
WEBHOOK = "/api/v1/webhooks/razorpay"
ME_TICKETS = "/api/v1/me/tickets"
ORDERS = "/api/v1/orders"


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
        
        
async def published_event(client, token, **overrides):
    """Create + publish an event. Returns (event, seats). Seats come back VIP first, General last."""
    event = await create_event(client, token, **overrides)
    await publish(client, token, event["id"])
    seats = (await client.get(f"{EVENTS}/{event['id']}/seats")).json()
    return event, seats


async def place_hold(client, event_id, user, seat_ids) -> dict:
    r = await client.post(f"{EVENTS}/{event_id}/holds", json={"seat_ids": seat_ids}, headers=user["headers"])
    assert r.status_code == 201, r.text
    return r.json()


async def do_checkout(client, hold_id, user, key="test-key-0001", json=None):
    return await client.post(
        f"{HOLDS}/{hold_id}/checkout", json=json, headers={**user["headers"], "Idempotency-Key": key}
    )


async def count(model, *conditions) -> int:
    async with SessionLocal() as s:
        return await s.scalar(select(func.count()).select_from(model).where(*conditions))
    
    
def webhook_body(event_type: str, gateway_order_id: str, payment_id: str, amount_paise: int) -> bytes:
    return build_razorpay_event(event_type, gateway_order_id, payment_id, amount_paise)


async def deliver(client, body: bytes, event_id: str | None, signature: str | None = None):
    """POST a webhook the way Razorpay does. signature=None means 'sign it correctly'."""
    headers = {
        "X-Razorpay-Signature": signature if signature is not None else get_gateway().sign_webhook(body),
        "Content-Type": "application/json",
    }
    if event_id:
        headers["X-Razorpay-Event-Id"] = event_id
    return await client.post(WEBHOOK, content=body, headers=headers)


async def free_event(client, token, **overrides):
    """A published event with 10 free seats (A1-A5, B1-B5). Returns (event, seats)."""
    return await published_event(client, token, categories=FREE_CATEGORIES, **overrides)


async def buy_free_tickets(client, event, seats, user, n=1, start=0) -> list[dict]:
    """Hold seats[start:start+n], check out (free = instantly paid) and return the user's tickets for those seats."""
    ids = [s["id"] for s in seats[start : start + n]]
    hold = await place_hold(client, event["id"], user, ids)
    r = await do_checkout(client, hold["id"], user, key=f"buy-{uuid.uuid4().hex[:12]}")
    assert r.status_code == 200 and r.json()["status"] == "paid", r.text
    groups = (await client.get(ME_TICKETS, headers=user["headers"])).json()
    return [t for g in groups for t in g["tickets"] if t["seat_id"] in ids]


async def scan(client, event_id, headers, **body):
    return await client.post(f"{EVENTS}/{event_id}/check-in", json=body, headers=headers)


async def set_ticket_status(ticket_id: str, status: str) -> None:
    async with SessionLocal() as s:
        await s.execute(update(Ticket).where(Ticket.id == uuid.UUID(ticket_id)).values(status=status))
        await s.commit()
        
async def open_paid_order(client, event, seats, user, n=1, start=0) -> dict:
    """Hold + checkout on a PAID event. The order stays pending: nobody has paid yet."""
    ids = [s["id"] for s in seats[start : start + n]]
    hold = await place_hold(client, event["id"], user, ids)
    r = await do_checkout(client, hold["id"], user, key=f"open-{uuid.uuid4().hex[:12]}")
    assert r.status_code == 200 and r.json()["requires_payment"], r.text
    body = r.json()
    return {"user": user, "hold": hold, "seat_ids": ids, "order_id": body["order_id"],
            "gorder": body["gateway_order_id"], "amount": body["amount_paise"]}


async def buy_paid_tickets(client, event, seats, user, n=1, start=0) -> dict:
    """Hold, check out and 'pay' with the fake gateway (through the real webhook handler). Returns the order + tickets."""
    o = await open_paid_order(client, event, seats, user, n=n, start=start)
    r = await client.post(f"/api/v1/dev/fake-pay/{o['order_id']}", headers=user["headers"])
    assert r.status_code == 200 and r.json()["status"] == "paid", r.text
    groups = (await client.get(ME_TICKETS, headers=user["headers"])).json()
    o["tickets"] = [t for g in groups for t in g["tickets"] if t["seat_id"] in o["seat_ids"]]
    return o