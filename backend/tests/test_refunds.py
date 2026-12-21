import asyncio
import uuid
from collections import Counter
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.db.session import SessionLocal
from app.models import Order, Payment, Refund, Ticket
from app.services.holds import release_expired_holds
from app.services.payment_gateway import GatewayError, GatewayRefund, build_razorpay_refund_event, get_gateway
from app.services.refunds import retry_pending_refunds
from tests.helpers import (
    EVENTS, FREE_CATEGORIES, ME_TICKETS, ORDERS, age_hold, auth, buy_free_tickets, buy_paid_tickets, count,
    deliver, open_paid_order, place_hold, published_event, scan, set_event_start, webhook_body,
)


# ---------------------------------------------------------------- helpers
async def ask_refund(client, order_id, headers, **body):
    return await client.post(f"{ORDERS}/{order_id}/refund", json=body or None, headers=headers)


async def order_status(order_id) -> str:
    async with SessionLocal() as s:
        return (await s.get(Order, uuid.UUID(str(order_id)))).status


async def ticket_statuses(order_id) -> list[str]:
    async with SessionLocal() as s:
        return sorted((await s.scalars(select(Ticket.status).where(Ticket.order_id == uuid.UUID(str(order_id))))).all())


async def payment_statuses(order_id) -> list[str]:
    async with SessionLocal() as s:
        return sorted((await s.scalars(select(Payment.status).where(Payment.order_id == uuid.UUID(str(order_id))))).all())


async def refund_rows(order_id) -> list[Refund]:
    async with SessionLocal() as s:
        return list((await s.scalars(select(Refund).where(Refund.order_id == uuid.UUID(str(order_id))))).all())


async def seat_statuses(client, event_id) -> dict:
    return {s["id"]: s["status"] for s in (await client.get(f"{EVENTS}/{event_id}/seats")).json()}


def make_refunds_pending(monkeypatch) -> None:
    """The gateway accepts refunds but only confirms them later (by webhook), like the real one can."""
    gateway = get_gateway()

    async def pending(payment_id, amount_paise, notes=None):
        r = GatewayRefund(id=f"rfnd_fake_{uuid.uuid4().hex[:10]}", payment_id=payment_id,
                          amount_paise=amount_paise, status="pending")
        gateway.refunds.append(r)
        return r

    monkeypatch.setattr(gateway, "refund", pending)


# ---------------------------------------------------------------- 1
async def test_refund_too_late_or_with_a_used_ticket_is_rejected(client, organizer_token, other_organizer_token, make_users):
    org = auth(organizer_token)
    a, b, c, d = await make_users(4)

    # ---- too late: the event starts in 2 hours, the attendee cutoff is 24 ----
    soon, soon_seats = await published_event(client, organizer_token, title="Starting soon")
    oa = await buy_paid_tickets(client, soon, soon_seats, a, start=0)
    ob = await buy_paid_tickets(client, soon, soon_seats, b, start=1)
    await set_event_start(soon["id"], datetime.now(timezone.utc) + timedelta(hours=2))

    r = await ask_refund(client, oa["order_id"], a["headers"])
    assert r.status_code == 409 and r.json()["error"]["code"] == "REFUND_WINDOW_CLOSED"
    assert await order_status(oa["order_id"]) == "paid" and await ticket_statuses(oa["order_id"]) == ["valid"]
    assert get_gateway().refunds == []

    r = await ask_refund(client, ob["order_id"], org)  # the organizer isn't bound by the cutoff
    assert r.status_code == 200 and r.json()["order_status"] == "refunded"
    assert len(get_gateway().refunds) == 1

    # ---- a ticket that has been used ----
    far, far_seats = await published_event(client, organizer_token, title="Far away")
    oc = await buy_paid_tickets(client, far, far_seats, c, start=0)
    assert (await scan(client, far["id"], org, token=oc["tickets"][0]["qr_token"])).json()["result"] == "VALID"
    for headers in (c["headers"], org):
        r = await ask_refund(client, oc["order_id"], headers)
        assert r.status_code == 409 and r.json()["error"]["code"] == "TICKET_ALREADY_USED"
    assert await order_status(oc["order_id"]) == "paid" and await ticket_statuses(oc["order_id"]) == ["used"]

    # ---- who may ask, and what may be refunded ----
    od = await buy_paid_tickets(client, far, far_seats, d, start=1)
    assert (await ask_refund(client, od["order_id"], a["headers"])).status_code == 403            # someone else's order
    assert (await ask_refund(client, od["order_id"], auth(other_organizer_token))).status_code == 403  # another organizer
    assert (await client.post(f"{ORDERS}/{od['order_id']}/refund")).status_code == 401
    assert (await ask_refund(client, uuid.uuid4(), d["headers"])).status_code == 404

    unpaid = await open_paid_order(client, far, far_seats, a, start=2)  # a hold + checkout that nobody paid
    r = await ask_refund(client, unpaid["order_id"], a["headers"])
    assert r.status_code == 409 and r.json()["error"]["code"] == "ORDER_NOT_REFUNDABLE"

    assert len(get_gateway().refunds) == 1 and await count(Refund) == 1  # only the organizer's refund ever happened


# ---------------------------------------------------------------- 2
async def test_refund_frees_the_seat_so_it_can_be_held_again(client, organizer_token, make_users):
    event, seats = await published_event(client, organizer_token)
    a, b = await make_users(2)
    o = await buy_paid_tickets(client, event, seats, a, n=2)
    assert all(s == "sold" for sid, s in (await seat_statuses(client, event["id"])).items() if sid in o["seat_ids"])

    r = await ask_refund(client, o["order_id"], a["headers"], reason="can't make it")
    body = r.json()
    assert r.status_code == 200
    assert body["refund_status"] == "processed" and body["order_status"] == "refunded"
    assert body["amount_paise"] == o["amount"] and body["processed_at"] and body["reason"] == "can't make it"

    after = await seat_statuses(client, event["id"])
    assert all(after[sid] == "available" for sid in o["seat_ids"])  # visible on the seat map again
    assert await ticket_statuses(o["order_id"]) == ["refunded", "refunded"]
    assert await payment_statuses(o["order_id"]) == ["refunded"]
    assert len(get_gateway().refunds) == 1 and get_gateway().refunds[0].amount_paise == o["amount"]
    mine = (await client.get(ME_TICKETS, headers=a["headers"])).json()
    assert {t["status"] for g in mine for t in g["tickets"]} == {"refunded"}

    scanned = await scan(client, event["id"], auth(organizer_token), token=o["tickets"][0]["qr_token"])
    assert scanned.status_code == 409 and scanned.json()["result"] == "REFUNDED"  # the old QR is dead at the gate
    assert len((await place_hold(client, event["id"], b, o["seat_ids"]))["seats"]) == 2  # someone else can buy them

    # a FREE ticket can be cancelled too: no money, no gateway call
    free_ev, free_seats = await published_event(client, organizer_token, title="Free one", categories=FREE_CATEGORIES)
    [ft] = await buy_free_tickets(client, free_ev, free_seats, a)
    r = await ask_refund(client, ft["order_id"], a["headers"])
    assert r.status_code == 200 and r.json()["order_status"] == "refunded" and r.json()["amount_paise"] == 0
    assert (await seat_statuses(client, free_ev["id"]))[ft["seat_id"]] == "available"
    assert len(get_gateway().refunds) == 1  # still only the paid one


# ---------------------------------------------------------------- 3
async def test_double_refund_request_produces_one_refund(client, organizer_token, make_users, monkeypatch):
    event, seats = await published_event(client, organizer_token)
    a, b = await make_users(2)
    ox = await buy_paid_tickets(client, event, seats, a, n=2, start=0)
    oy = await buy_paid_tickets(client, event, seats, b, n=1, start=5)
    make_refunds_pending(monkeypatch)
    gateway = get_gateway()

    # ---- order X: five simultaneous requests ----
    results = await asyncio.gather(*[ask_refund(client, ox["order_id"], a["headers"]) for _ in range(5)])
    assert {r.status_code for r in results} == {200}
    assert len({r.json()["refund_id"] for r in results}) == 1
    assert {r.json()["refund_status"] for r in results} == {"pending"}
    assert len(await refund_rows(ox["order_id"])) == 1 and len(gateway.refunds) == 1
    assert await order_status(ox["order_id"]) == "refund_pending"
    assert await ticket_statuses(ox["order_id"]) == ["refunded", "refunded"]
    assert all(s == "sold" for sid, s in (await seat_statuses(client, event["id"])).items() if sid in ox["seat_ids"])
    # the money isn't back yet, so the seats aren't either

    # the gateway confirms by webhook (twice: it delivers at least once)
    gr = gateway.refunds[0]
    processed = build_razorpay_refund_event("refund.processed", gr.id, gr.payment_id, gr.amount_paise)
    assert (await deliver(client, processed, "evt_refund_x")).json()["status"] == "ok"
    assert (await deliver(client, processed, "evt_refund_x")).json()["status"] == "duplicate"
    assert await order_status(ox["order_id"]) == "refunded"
    assert (await refund_rows(ox["order_id"]))[0].status == "processed"
    assert await payment_statuses(ox["order_id"]) == ["refunded"]
    assert all(s == "available" for sid, s in (await seat_statuses(client, event["id"])).items() if sid in ox["seat_ids"])
    again = await ask_refund(client, ox["order_id"], a["headers"])
    assert again.status_code == 200 and again.json()["refund_status"] == "processed"
    assert again.json()["refund_id"] == results[0].json()["refund_id"] and len(gateway.refunds) == 1

    # ---- order Y: the gateway reports the refund FAILED ----
    r = await ask_refund(client, oy["order_id"], b["headers"])
    assert r.status_code == 200 and r.json()["refund_status"] == "pending"
    gr2 = gateway.refunds[1]
    failed = build_razorpay_refund_event("refund.failed", gr2.id, gr2.payment_id, gr2.amount_paise)
    assert (await deliver(client, failed, "evt_refund_y")).status_code == 200
    assert await order_status(oy["order_id"]) == "paid" and await ticket_statuses(oy["order_id"]) == ["valid"]
    assert (await refund_rows(oy["order_id"]))[0].status == "failed"
    assert (await seat_statuses(client, event["id"]))[oy["seat_ids"][0]] == "sold"

    monkeypatch.undo()  # the gateway works again, so the customer simply asks again
    r = await ask_refund(client, oy["order_id"], b["headers"])
    assert r.status_code == 200 and r.json()["refund_status"] == "processed" and r.json()["order_status"] == "refunded"
    assert len(await refund_rows(oy["order_id"])) == 1  # the same row was reused


# ---------------------------------------------------------------- 4
async def test_refund_racing_a_check_in_has_exactly_one_winner(client, organizer_token, make_users):
    cats = [{"name": "Open", "price_paise": 0, "rows": 2, "seats_per_row": 5}]
    event, seats = await published_event(client, organizer_token, categories=cats)
    users = await make_users(10)
    org = auth(organizer_token)
    outcomes = Counter()

    for i, u in enumerate(users):
        [ticket] = await buy_free_tickets(client, event, seats, u, start=i)
        refund_r, scan_r = await asyncio.gather(
            ask_refund(client, ticket["order_id"], u["headers"]),
            scan(client, event["id"], org, token=ticket["qr_token"]),
        )
        seat_now = (await seat_statuses(client, event["id"]))[ticket["seat_id"]]
        if refund_r.status_code == 200:  # the refund won
            assert scan_r.status_code == 409 and scan_r.json()["result"] == "REFUNDED"
            assert await ticket_statuses(ticket["order_id"]) == ["refunded"]
            assert await order_status(ticket["order_id"]) == "refunded" and seat_now == "available"
            outcomes["refund"] += 1
        else:  # the check-in won
            assert refund_r.status_code == 409 and refund_r.json()["error"]["code"] == "TICKET_ALREADY_USED"
            assert scan_r.status_code == 200 and scan_r.json()["result"] == "VALID"
            assert await ticket_statuses(ticket["order_id"]) == ["used"]
            assert await order_status(ticket["order_id"]) == "paid" and seat_now == "sold"
            outcomes["checkin"] += 1
    assert sum(outcomes.values()) == 10  # never both, never neither


# ---------------------------------------------------------------- 8
async def test_failed_seats_lost_order_is_refunded(client, organizer_token, make_users, monkeypatch):
    event, seats = await published_event(client, organizer_token)
    a, b = await make_users(2)
    o = await open_paid_order(client, event, seats, a, n=2)
    await age_hold(o["hold"]["id"])
    assert await release_expired_holds() == 1
    await place_hold(client, event["id"], b, o["seat_ids"])  # B grabs A's seats

    gateway = get_gateway()
    real_refund = gateway.refund

    async def gateway_down(*args, **kwargs):
        raise GatewayError("refund API unavailable")

    monkeypatch.setattr(gateway, "refund", gateway_down)
    r = await deliver(client, webhook_body("payment.captured", o["gorder"], "pay_lost", o["amount"]), "evt_lost")
    assert r.status_code == 200  # the webhook is fine, even though the refund call failed
    assert await order_status(o["order_id"]) == "failed_seats_lost"
    [row] = await refund_rows(o["order_id"])
    assert row.status == "pending" and row.gateway_refund_id is None
    assert row.amount_paise == o["amount"] and row.reason == "seats_unavailable"

    r = await ask_refund(client, o["order_id"], a["headers"])  # the customer asking doesn't create a second refund
    assert r.status_code == 200 and r.json()["refund_id"] == str(row.id) and r.json()["refund_status"] == "pending"
    assert len(await refund_rows(o["order_id"])) == 1

    assert await retry_pending_refunds(min_age_seconds=3600) == 0  # too young: left alone
    monkeypatch.setattr(gateway, "refund", real_refund)            # the gateway is back
    assert await retry_pending_refunds(min_age_seconds=0) == 1     # the background job finishes it
    [done] = await refund_rows(o["order_id"])
    assert done.status == "processed" and done.gateway_refund_id and done.processed_at
    assert len(gateway.refunds) == 1 and gateway.refunds[0].payment_id == "pay_lost"
    assert await payment_statuses(o["order_id"]) == ["refunded"]
    assert await order_status(o["order_id"]) == "failed_seats_lost"
    assert await count(Ticket, Ticket.order_id == uuid.UUID(o["order_id"])) == 0
    held = await seat_statuses(client, event["id"])
    assert all(held[sid] == "held" for sid in o["seat_ids"])  # B's seats were never touched

    ev = build_razorpay_refund_event("refund.processed", done.gateway_refund_id, "pay_lost", o["amount"])
    assert (await deliver(client, ev, "evt_refund_lost")).status_code == 200  # a late confirmation is a no-op
    assert await order_status(o["order_id"]) == "failed_seats_lost"
    held = await seat_statuses(client, event["id"])
    assert all(held[sid] == "held" for sid in o["seat_ids"])
    assert await retry_pending_refunds(min_age_seconds=0) == 0