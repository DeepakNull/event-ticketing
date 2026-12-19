import asyncio
import uuid

import httpx
from sqlalchemy import select

from app.core.redis import redis_client
from app.db.session import SessionLocal
from app.models import Hold, Order, Payment, Refund, Ticket, WebhookEvent
from app.services import orders as orders_svc
from app.services.holds import release_expired_holds
from app.services.payment_gateway import get_gateway
from app.services.reconciler import reconcile_pending_orders
from tests.helpers import (
    WEBHOOK, EVENTS, age_hold, count, deliver, do_checkout, place_hold, published_event, webhook_body,
)


# ---------------------------------------------------------------- helpers
async def pending_order(client, event, seats, user, start=0, n=2) -> dict:
    ids = [s["id"] for s in seats[start : start + n]]
    hold = await place_hold(client, event["id"], user, ids)
    checkout = (await do_checkout(client, hold["id"], user)).json()
    return {
        "user": user, "hold": hold, "seat_ids": ids, "n": n, "event": event,
        "order_id": uuid.UUID(checkout["order_id"]),
        "gorder": checkout["gateway_order_id"], "amount": checkout["amount_paise"],
    }


async def order_row(order_id) -> Order:
    async with SessionLocal() as s:
        return await s.get(Order, order_id)


async def payment_map(order_id) -> dict:
    async with SessionLocal() as s:
        rows = (await s.scalars(select(Payment).where(Payment.order_id == order_id))).all()
    return {p.gateway_payment_id: p.status for p in rows}


async def webhook_rows() -> list[WebhookEvent]:
    async with SessionLocal() as s:
        return list((await s.scalars(select(WebhookEvent).order_by(WebhookEvent.received_at))).all())


async def refund_rows(order_id) -> list[Refund]:
    async with SessionLocal() as s:
        return list((await s.scalars(select(Refund).where(Refund.order_id == order_id))).all())


async def seat_statuses(client, event_id) -> dict:
    return {s["id"]: s["status"] for s in (await client.get(f"{EVENTS}/{event_id}/seats")).json()}


# ---------------------------------------------------------------- 1
async def test_bad_signature_changes_nothing(client, organizer_token, make_users):
    event, seats = await published_event(client, organizer_token)
    u, = await make_users(1)
    o = await pending_order(client, event, seats, u)
    body = webhook_body("payment.captured", o["gorder"], "pay_1", o["amount"])

    r = await deliver(client, body, "evt_1", signature="0" * 64)
    assert r.status_code == 400 and r.json()["error"]["code"] == "INVALID_SIGNATURE"
    r = await client.post(WEBHOOK, content=body, headers={"X-Razorpay-Event-Id": "evt_1"})  # no signature header
    assert r.status_code == 400
    r = await deliver(client, body + b" ", "evt_1", signature=get_gateway().sign_webhook(body))  # body altered after signing
    assert r.status_code == 400

    assert await count(WebhookEvent) == 0 and await count(Payment) == 0 and await count(Ticket) == 0
    assert (await order_row(o["order_id"])).status == "pending"


# ---------------------------------------------------------------- 2
async def test_duplicate_event_gives_one_fulfilment(client, organizer_token, make_users):
    event, seats = await published_event(client, organizer_token)
    u, = await make_users(1)
    o = await pending_order(client, event, seats, u, n=3)
    body = webhook_body("payment.captured", o["gorder"], "pay_dup", o["amount"])

    first = await deliver(client, body, "evt_dup")
    assert first.status_code == 200 and first.json()["status"] == "ok"
    second = await deliver(client, body, "evt_dup")
    assert second.status_code == 200 and second.json()["status"] == "duplicate"
    storm = await asyncio.gather(*[deliver(client, body, "evt_dup") for _ in range(5)])
    assert {r.status_code for r in storm} == {200}

    assert await count(Ticket, Ticket.order_id == o["order_id"]) == 3
    assert await count(WebhookEvent) == 1 and await count(Payment) == 1
    row = (await webhook_rows())[0]
    assert row.status == "processed" and row.processed_at is not None


# ---------------------------------------------------------------- 3
async def test_order_paid_before_payment_captured_ends_in_the_right_state(client, organizer_token, make_users):
    event, seats = await published_event(client, organizer_token)
    u, = await make_users(1)
    o = await pending_order(client, event, seats, u)

    r = await deliver(client, webhook_body("order.paid", o["gorder"], "pay_ooo", o["amount"]), "evt_order_paid")
    assert r.status_code == 200
    assert (await order_row(o["order_id"])).status == "paid"
    assert await payment_map(o["order_id"]) == {"pay_ooo": "captured"}

    # the events that "should" have come first now arrive late
    for event_type, event_id in (("payment.captured", "evt_late_captured"), ("payment.authorized", "evt_late_authorized")):
        r = await deliver(client, webhook_body(event_type, o["gorder"], "pay_ooo", o["amount"]), event_id)
        assert r.status_code == 200

    assert await payment_map(o["order_id"]) == {"pay_ooo": "captured"}  # never went backwards
    assert (await order_row(o["order_id"])).status == "paid"
    assert await count(Ticket, Ticket.order_id == o["order_id"]) == 2
    notes = {w.event_id: w.error for w in await webhook_rows()}
    assert notes["evt_order_paid"] is None  # this one did the work
    assert notes["evt_late_captured"] and notes["evt_late_authorized"]  # these two were recorded as no-ops


# ---------------------------------------------------------------- 4
async def test_payment_failed_after_captured_is_ignored(client, organizer_token, make_users):
    event, seats = await published_event(client, organizer_token)
    u, = await make_users(1)
    o = await pending_order(client, event, seats, u)

    # a failed attempt does NOT fail the order: the customer can retry
    r = await deliver(client, webhook_body("payment.failed", o["gorder"], "pay_try1", o["amount"]), "evt_f1")
    assert r.status_code == 200
    assert (await order_row(o["order_id"])).status == "pending"
    assert await payment_map(o["order_id"]) == {"pay_try1": "failed"}

    r = await deliver(client, webhook_body("payment.captured", o["gorder"], "pay_try2", o["amount"]), "evt_c2")
    assert r.status_code == 200 and (await order_row(o["order_id"])).status == "paid"

    # a stale failure for the captured payment shows up late
    r = await deliver(client, webhook_body("payment.failed", o["gorder"], "pay_try2", o["amount"]), "evt_f2")
    assert r.status_code == 200
    assert await payment_map(o["order_id"]) == {"pay_try1": "failed", "pay_try2": "captured"}
    assert (await order_row(o["order_id"])).status == "paid"
    assert await count(Ticket, Ticket.order_id == o["order_id"]) == 2


# ---------------------------------------------------------------- 5
async def test_webhook_that_never_arrives_is_fixed_by_the_reconciler(client, organizer_token, make_users):
    event, seats = await published_event(client, organizer_token)
    u, = await make_users(1)
    o = await pending_order(client, event, seats, u)
    payment = get_gateway().simulate_payment(o["gorder"], o["amount"])  # the customer paid; no webhook ever came
    assert (await order_row(o["order_id"])).status == "pending"

    stats = await reconcile_pending_orders()  # default: only orders older than 3 minutes
    assert stats["checked"] == 0 and (await order_row(o["order_id"])).status == "pending"

    stats = await reconcile_pending_orders(min_age_seconds=0)
    assert stats["fulfilled"] == 1 and stats["errors"] == 0
    assert (await order_row(o["order_id"])).status == "paid"
    assert await count(Ticket, Ticket.order_id == o["order_id"]) == 2
    assert await payment_map(o["order_id"]) == {payment.id: "captured"}

    assert (await reconcile_pending_orders(min_age_seconds=0))["checked"] == 0  # paid orders aren't candidates


# ---------------------------------------------------------------- 6
async def test_webhook_and_reconciler_racing_produce_one_set_of_tickets(client, organizer_token, make_users):
    event, seats = await published_event(client, organizer_token)
    users = await make_users(5)
    orders = [await pending_order(client, event, seats, u, start=i * 2) for i, u in enumerate(users)]
    gateway = get_gateway()
    bodies = []
    for o in orders:
        p = gateway.simulate_payment(o["gorder"], o["amount"])
        bodies.append(webhook_body("payment.captured", o["gorder"], p.id, o["amount"]))

    results = await asyncio.gather(
        *[deliver(client, b, f"evt_race_{i}") for i, b in enumerate(bodies)],
        reconcile_pending_orders(min_age_seconds=0),   # two reconcilers at once...
        reconcile_pending_orders(min_age_seconds=0),
        *[deliver(client, b, f"evt_race_{i}") for i, b in enumerate(bodies)],  # ...plus Razorpay retrying everything
        return_exceptions=True,
    )
    for r in results:
        assert not isinstance(r, Exception), repr(r)  # a deadlock or crash would show up here
        if isinstance(r, httpx.Response):
            assert r.status_code == 200, r.text

    for o in orders:
        assert (await order_row(o["order_id"])).status == "paid"
        assert await count(Ticket, Ticket.order_id == o["order_id"]) == 2
    assert await count(Ticket) == 10 and await count(Payment) == 5


# ---------------------------------------------------------------- 7
async def test_late_payment_with_seats_still_free_succeeds(client, organizer_token, make_users):
    event, seats = await published_event(client, organizer_token)
    u, = await make_users(1)
    o = await pending_order(client, event, seats, u)

    await age_hold(o["hold"]["id"])  # the customer took too long...
    stats = await reconcile_pending_orders(min_age_seconds=0)
    assert stats["expired"] == 1
    assert (await order_row(o["order_id"])).status == "expired"
    assert all(s == "available" for sid, s in (await seat_statuses(client, event["id"])).items() if sid in o["seat_ids"])
    assert await redis_client.keys("seat_hold:*") == []
    async with SessionLocal() as s:
        assert (await s.get(Hold, uuid.UUID(o["hold"]["id"]))).status == "expired"

    # ...but the money arrives anyway, and nobody else took the seats
    r = await deliver(client, webhook_body("payment.captured", o["gorder"], "pay_late", o["amount"]), "evt_late")
    assert r.status_code == 200
    assert (await order_row(o["order_id"])).status == "paid"
    assert await count(Ticket, Ticket.order_id == o["order_id"]) == 2
    statuses = await seat_statuses(client, event["id"])
    assert all(statuses[sid] == "sold" for sid in o["seat_ids"])
    async with SessionLocal() as s:
        assert (await s.get(Hold, uuid.UUID(o["hold"]["id"]))).status == "converted"


# ---------------------------------------------------------------- 8
async def test_late_payment_with_seats_taken_is_refunded(client, organizer_token, make_users):
    event, seats = await published_event(client, organizer_token)
    a, b = await make_users(2)
    o = await pending_order(client, event, seats, a)

    await age_hold(o["hold"]["id"])
    assert await release_expired_holds() == 1  # the sweeper frees A's seats...
    await place_hold(client, event["id"], b, o["seat_ids"])  # ...and B grabs them

    r = await deliver(client, webhook_body("payment.captured", o["gorder"], "pay_toolate", o["amount"]), "evt_toolate")
    assert r.status_code == 200

    assert (await order_row(o["order_id"])).status == "failed_seats_lost"
    assert await count(Ticket, Ticket.order_id == o["order_id"]) == 0
    refunds = await refund_rows(o["order_id"])
    assert len(refunds) == 1
    assert refunds[0].amount_paise == o["amount"] and refunds[0].status == "processed"
    assert refunds[0].gateway_refund_id and refunds[0].reason == "seats_unavailable"
    gateway_refunds = get_gateway().refunds
    assert len(gateway_refunds) == 1 and gateway_refunds[0].payment_id == "pay_toolate"
    statuses = await seat_statuses(client, event["id"])
    assert all(statuses[sid] == "held" for sid in o["seat_ids"])  # B's seats were not touched

    r = await deliver(client, webhook_body("payment.captured", o["gorder"], "pay_toolate", o["amount"]), "evt_again")
    assert r.status_code == 200 and len(get_gateway().refunds) == 1  # one order, one refund, ever


# ---------------------------------------------------------------- 9
async def test_amount_mismatch_is_ignored(client, organizer_token, make_users):
    event, seats = await published_event(client, organizer_token)
    u, = await make_users(1)
    o = await pending_order(client, event, seats, u)
    short = o["amount"] - 100

    r = await deliver(client, webhook_body("payment.captured", o["gorder"], "pay_short", short), "evt_short")
    assert r.status_code == 200  # acknowledged, so no retry storm...
    assert (await order_row(o["order_id"])).status == "pending"  # ...but NOT fulfilled
    assert await count(Ticket) == 0
    assert await payment_map(o["order_id"]) == {"pay_short": "captured"}  # we still keep a record of what we were sent
    note = (await webhook_rows())[0].error
    assert note and "amount mismatch" in note

    get_gateway().simulate_payment(o["gorder"], short)  # the reconciler must not be fooled either
    stats = await reconcile_pending_orders(min_age_seconds=0)
    assert stats["fulfilled"] == 0 and (await order_row(o["order_id"])).status == "pending"

    r = await deliver(client, webhook_body("payment.captured", o["gorder"], "pay_full", o["amount"]), "evt_full")
    assert r.status_code == 200 and (await order_row(o["order_id"])).status == "paid"


# ---------------------------------------------------------------- 10
async def test_handler_exception_returns_500_and_the_retry_succeeds(client, organizer_token, make_users, monkeypatch):
    event, seats = await published_event(client, organizer_token)
    u, = await make_users(1)
    o = await pending_order(client, event, seats, u)

    real = orders_svc.fulfil_order
    calls = {"n": 0}

    async def flaky(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("boom")
        return await real(*args, **kwargs)

    monkeypatch.setattr(orders_svc, "fulfil_order", flaky)
    body = webhook_body("payment.captured", o["gorder"], "pay_flaky", o["amount"])

    r = await deliver(client, body, "evt_flaky")
    assert r.status_code == 500 and r.json()["error"]["code"] == "WEBHOOK_PROCESSING_FAILED"
    rows = await webhook_rows()
    assert len(rows) == 1 and rows[0].status == "failed" and "boom" in rows[0].error
    assert (await order_row(o["order_id"])).status == "pending" and await count(Ticket) == 0

    r = await deliver(client, body, "evt_flaky")  # the gateway retries the same event
    assert r.status_code == 200
    rows = await webhook_rows()
    assert len(rows) == 1 and rows[0].status == "processed" and rows[0].error is None
    assert (await order_row(o["order_id"])).status == "paid"
    assert await count(Ticket, Ticket.order_id == o["order_id"]) == 2