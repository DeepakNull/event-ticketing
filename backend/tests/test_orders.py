import asyncio
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update

from app.core.config import get_settings
from app.core.redis import redis_client
from app.db.session import SessionLocal
from app.models import Hold, Order, OrderItem, Payment, Seat, Ticket
from app.services import seat_gate
from app.services.orders import fulfil_order
from app.services.payment_gateway import GatewayError, get_gateway
from tests.helpers import (
    EVENTS, HOLDS, FREE_CATEGORIES, age_hold, count, do_checkout, place_hold, published_event,
)

ORDERS = "/api/v1/orders"


# ---------------------------------------------------------------- 1
async def test_price_is_read_from_the_database_not_the_client(client, organizer_token, make_users):
    event, seats = await published_event(client, organizer_token)  # VIP 100000, General 50000
    u, = await make_users(1)
    hold = await place_hold(client, event["id"], u, [seats[0]["id"], seats[-1]["id"]])  # one VIP + one General

    r = await do_checkout(client, hold["id"], u, json={"amount_paise": 1, "price_paise": 1, "total": 1})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["amount_paise"] == 150000 and body["status"] == "pending"
    assert body["requires_payment"] is True and body["gateway_order_id"] and body["key_id"]

    async with SessionLocal() as s:
        order = await s.get(Order, uuid.UUID(body["order_id"]))
        prices = sorted((await s.scalars(select(OrderItem.price_paise).where(OrderItem.order_id == order.id))).all())
    assert order.amount_paise == 150000 and prices == [50000, 100000]


# ---------------------------------------------------------------- 2
async def test_repeated_idempotency_key_creates_one_order(client, organizer_token, make_users):
    event, seats = await published_event(client, organizer_token)
    u, v = await make_users(2)
    hold = await place_hold(client, event["id"], u, [seats[0]["id"], seats[1]["id"]])

    first = (await do_checkout(client, hold["id"], u, key="idem-key-0001")).json()
    again = (await do_checkout(client, hold["id"], u, key="idem-key-0001")).json()
    assert again["order_id"] == first["order_id"] and again["gateway_order_id"] == first["gateway_order_id"]

    other_key = (await do_checkout(client, hold["id"], u, key="idem-key-0002")).json()  # one live order per hold
    assert other_key["order_id"] == first["order_id"]
    assert await count(Order, Order.user_id == u["id"]) == 1

    # the same key on a different hold is a client bug
    event2, seats2 = await published_event(client, organizer_token, title="Second event")
    hold2 = await place_hold(client, event2["id"], u, [seats2[0]["id"]])
    r = await do_checkout(client, hold2["id"], u, key="idem-key-0001")
    assert r.status_code == 409 and r.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"

    # five simultaneous requests with one key (a double-click storm): still exactly one order
    hold_v = await place_hold(client, event["id"], v, [seats[5]["id"]])
    results = await asyncio.gather(*[do_checkout(client, hold_v["id"], v, key="storm-key-0001") for _ in range(5)])
    assert {r.status_code for r in results} == {200}
    assert len({r.json()["order_id"] for r in results}) == 1
    assert await count(Order, Order.user_id == v["id"]) == 1


# ---------------------------------------------------------------- 3
async def test_expired_hold_gets_409_and_someone_elses_hold_gets_403(client, organizer_token, make_users):
    event, seats = await published_event(client, organizer_token)
    a, b = await make_users(2)
    hold = await place_hold(client, event["id"], a, [seats[0]["id"]])

    assert (await do_checkout(client, hold["id"], b)).status_code == 403
    assert (await do_checkout(client, str(uuid.uuid4()), a)).status_code == 404
    r = await client.post(f"{HOLDS}/{hold['id']}/checkout", headers=a["headers"])  # no Idempotency-Key header
    assert r.status_code == 400 and r.json()["error"]["code"] == "IDEMPOTENCY_KEY_REQUIRED"

    await age_hold(hold["id"])
    r = await do_checkout(client, hold["id"], a)
    assert r.status_code == 409 and r.json()["error"]["code"] == "HOLD_EXPIRED"
    assert await count(Order) == 0
    assert get_gateway().orders == {}  # we never even called the gateway


# ---------------------------------------------------------------- 4
async def test_free_event_gets_tickets_immediately(client, organizer_token, make_users):
    event, seats = await published_event(client, organizer_token, categories=FREE_CATEGORIES)
    u, = await make_users(1)
    ids = [s["id"] for s in seats[:3]]
    hold = await place_hold(client, event["id"], u, ids)

    r = await do_checkout(client, hold["id"], u)
    body = r.json()
    assert r.status_code == 200 and body["status"] == "paid" and body["amount_paise"] == 0
    assert body["requires_payment"] is False and body["gateway_order_id"] is None
    assert get_gateway().orders == {}  # no payment provider involved

    order = (await client.get(f"{ORDERS}/{body['order_id']}", headers=u["headers"])).json()
    assert order["status"] == "paid" and order["paid_at"]
    assert len(order["tickets"]) == 3
    assert len({t["code"] for t in order["tickets"]}) == 3 and all(t["status"] == "valid" for t in order["tickets"])
    assert {t["seat_id"] for t in order["tickets"]} == set(ids)

    statuses = {s["id"]: s["status"] for s in (await client.get(f"{EVENTS}/{event['id']}/seats")).json()}
    assert all(statuses[i] == "sold" for i in ids)
    assert (await client.get(f"{HOLDS}/{hold['id']}", headers=u["headers"])).json()["status"] == "converted"
    mine = (await client.get("/api/v1/me/orders", headers=u["headers"])).json()
    assert [o["id"] for o in mine] == [body["order_id"]] and mine[0]["ticket_count"] == 3


# ---------------------------------------------------------------- 5
async def test_concurrent_fulfil_order_produces_exactly_n_tickets(client, organizer_token, make_users):
    event, seats = await published_event(client, organizer_token)
    u, = await make_users(1)
    hold = await place_hold(client, event["id"], u, [s["id"] for s in seats[:4]])
    checkout = (await do_checkout(client, hold["id"], u)).json()
    order_id = uuid.UUID(checkout["order_id"])
    payment = get_gateway().simulate_payment(checkout["gateway_order_id"], checkout["amount_paise"])

    async def run(source: str):
        async with SessionLocal() as db:  # its own session = its own DB connection, so the locks are exercised
            return await fulfil_order(db, order_id, source=source, payment=payment)

    results = await asyncio.gather(*[run(f"racer-{i}") for i in range(6)])

    assert all(o.status == "paid" for o in results)
    assert await count(Ticket, Ticket.order_id == order_id) == 4
    assert await count(Seat, Seat.status == "sold") == 4
    assert await count(Payment, Payment.order_id == order_id) == 1  # the same payment id, recorded once
    async with SessionLocal() as s:
        assert (await s.get(Hold, uuid.UUID(hold["id"]))).status == "converted"


# ---------------------------------------------------------------- 6
async def test_bad_checkout_signature_gets_400(client, organizer_token, make_users):
    event, seats = await published_event(client, organizer_token)
    a, b = await make_users(2)
    hold = await place_hold(client, event["id"], a, [seats[0]["id"]])
    checkout = (await do_checkout(client, hold["id"], a)).json()
    gw = get_gateway()
    payment = gw.simulate_payment(checkout["gateway_order_id"], checkout["amount_paise"])
    good = gw.sign_checkout(checkout["gateway_order_id"], payment.id)
    url = f"{ORDERS}/{checkout['order_id']}/verify-payment"

    def body(**overrides):
        data = {
            "razorpay_order_id": checkout["gateway_order_id"],
            "razorpay_payment_id": payment.id,
            "razorpay_signature": good,
        }
        return {**data, **overrides}

    r = await client.post(url, json=body(razorpay_signature="0" * 64), headers=a["headers"])
    assert r.status_code == 400 and r.json()["error"]["code"] == "INVALID_SIGNATURE"
    r = await client.post(url, json=body(razorpay_payment_id="pay_someone_elses"), headers=a["headers"])
    assert r.status_code == 400  # signature no longer matches the payment id
    r = await client.post(url, json=body(razorpay_order_id="order_other"), headers=a["headers"])
    assert r.status_code == 400 and r.json()["error"]["code"] == "ORDER_MISMATCH"
    assert await count(Ticket) == 0  # nothing was fulfilled by any of those

    assert (await client.post(url, json=body(), headers=b["headers"])).status_code == 403  # not B's order

    r = await client.post(url, json=body(), headers=a["headers"])
    assert r.status_code == 200 and r.json()["status"] == "paid" and len(r.json()["tickets"]) == 1
    r = await client.post(url, json=body(), headers=a["headers"])  # verifying twice is harmless
    assert r.status_code == 200 and await count(Ticket) == 1


# ---------------------------------------------------------------- 7
async def test_amount_is_sent_in_paise_and_hold_is_extended(client, organizer_token, make_users):
    cats = [{"name": "Odd", "price_paise": 49900, "rows": 1, "seats_per_row": 5}]  # Rs 499.00 each
    event, seats = await published_event(client, organizer_token, categories=cats)
    u, = await make_users(1)
    ids = [s["id"] for s in seats[:2]]
    hold = await place_hold(client, event["id"], u, ids)

    # a customer who dawdled: only 60 seconds left on the hold (in Postgres AND in Redis)
    soon = datetime.now(timezone.utc) + timedelta(seconds=60)
    async with SessionLocal() as s:
        await s.execute(update(Hold).where(Hold.id == uuid.UUID(hold["id"])).values(expires_at=soon))
        await s.execute(update(Seat).where(Seat.hold_id == uuid.UUID(hold["id"])).values(held_until=soon))
        await s.commit()
    for seat_id in ids:
        await redis_client.expire(seat_gate.seat_key(event["id"], seat_id), 60)

    body = (await do_checkout(client, hold["id"], u)).json()
    assert body["amount_paise"] == 99800  # 2 x 49900
    gorder = get_gateway().orders[body["gateway_order_id"]]
    assert gorder.amount_paise == 99800 and gorder.currency == "INR" and gorder.receipt == body["order_id"]

    grace = get_settings().payment_grace_minutes * 60
    view = (await client.get(f"{HOLDS}/{hold['id']}", headers=u["headers"])).json()
    assert grace - 15 <= view["seconds_left"] <= grace  # extended in Postgres
    for seat_id in ids:
        assert grace - 15 <= await redis_client.ttl(seat_gate.seat_key(event["id"], seat_id)) <= grace  # and in Redis
    async with SessionLocal() as s:
        until = (await s.scalars(select(Seat.held_until).where(Seat.hold_id == uuid.UUID(hold["id"])))).all()
    assert len(until) == 2 and all(t > soon + timedelta(minutes=3) for t in until)


# ---------------------------------------------------------------- 8
async def test_gateway_failure_leaves_the_hold_intact(client, organizer_token, make_users, monkeypatch):
    event, seats = await published_event(client, organizer_token)
    u, = await make_users(1)
    seat_id = seats[0]["id"]
    hold = await place_hold(client, event["id"], u, [seat_id])

    async def gateway_down(*args, **kwargs):
        raise GatewayError("provider is down")

    monkeypatch.setattr(get_gateway(), "create_order", gateway_down)
    r = await do_checkout(client, hold["id"], u)
    assert r.status_code == 502 and r.json()["error"]["code"] == "PAYMENT_GATEWAY_ERROR"

    assert await count(Order) == 0 and await count(OrderItem) == 0  # no dangling order
    view = (await client.get(f"{HOLDS}/{hold['id']}", headers=u["headers"])).json()
    assert view["status"] == "active" and view["seconds_left"] > 0 and len(view["seats"]) == 1
    statuses = {s["id"]: s["status"] for s in (await client.get(f"{EVENTS}/{event['id']}/seats")).json()}
    assert statuses[seat_id] == "held"
    assert await redis_client.exists(seat_gate.seat_key(event["id"], seat_id)) == 1

    monkeypatch.undo()  # the provider is back: the very same request now works
    r = await do_checkout(client, hold["id"], u)
    assert r.status_code == 200 and r.json()["requires_payment"] is True
    assert await count(Order) == 1