import hashlib
import json
import logging
import uuid

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models import Order, Payment, Refund, WebhookEvent
from app.services import orders as orders_svc 
from app.services import payments as payments_svc
from app.services.holds import db_now
from app.services.payment_gateway import EVENT_PAYMENT_STATUS, GatewayPayment, get_gateway

log = logging.getLogger("app.webhooks")
PROVIDER = "razorpay"


async def process_incoming(db: AsyncSession, raw_body: bytes, signature: str | None, event_id_header: str | None) -> dict:
    """The whole webhook pipeline. The route and the fake-pay dev endpoint both call this."""
    
    if not signature or not get_gateway().verify_webhook_signature(raw_body, signature):
        log.warning("webhook rejected: bad or missing signature")
        raise AppError(400, "INVALID_SIGNATURE", "Invalid webhook signature")
    try:
        payload = json.loads(raw_body)
        event_type = str(payload["event"])
    except (ValueError, KeyError, TypeError):
        raise AppError(400, "INVALID_PAYLOAD", "Webhook body is not a valid event")

    event_id = event_id_header or "body-" + hashlib.sha256(raw_body).hexdigest()

    # durable receipt. The unique (provider, event_id) pair is the dedupe key.
    inserted = await db.scalar(
        pg_insert(WebhookEvent)
        .values(id=uuid.uuid4(), provider=PROVIDER, event_id=event_id, event_type=event_type,
                payload=payload, status="received")
        .on_conflict_do_nothing(index_elements=[WebhookEvent.provider, WebhookEvent.event_id])
        .returning(WebhookEvent.id)
    )
    await db.commit()
    row = await db.scalar(
        select(WebhookEvent)
        .where(WebhookEvent.provider == PROVIDER, WebhookEvent.event_id == event_id)
        .execution_options(populate_existing=True)
    )
    if inserted is None and row.status == "processed":
        log.info("webhook %s (%s): duplicate, already processed", event_id, event_type)
        return {"status": "duplicate"}
    # status 'failed' (or a crash that left it 'received') -> process again

    #  process; reply 2xx only once the work is committed
    row_id = row.id
    try:
        note = await _dispatch(db, event_type, payload)
        await db.execute(
            update(WebhookEvent).where(WebhookEvent.id == row_id)
            .values(status="processed", processed_at=func.now(), error=note)
        )
        await db.commit()
    except Exception as exc:
        await db.rollback()
        log.exception("webhook %s (%s) failed", event_id, event_type)
        await db.execute(
            update(WebhookEvent).where(WebhookEvent.id == row_id)
            .values(status="failed", error=f"{type(exc).__name__}: {exc}"[:1000])
        )
        await db.commit()
        raise AppError(500, "WEBHOOK_PROCESSING_FAILED", "Processing failed, please retry")  # 5xx = "send it again"
    return {"status": "ok"}


async def _dispatch(db: AsyncSession, event_type: str, payload: dict) -> str | None:
    """Returns None when the event changed something, or a note explaining why it was a no-op."""
    if event_type in EVENT_PAYMENT_STATUS:
        return await _on_payment_event(db, event_type, payload)
    if event_type in ("refund.processed", "refund.failed"):
        return await _on_refund_event(db, event_type, payload)
    return f"ignored: unhandled event type {event_type}"


async def _lock_order(db: AsyncSession, gateway_order_id: str) -> Order | None:
    return await db.scalar(
        select(Order).where(Order.gateway_order_id == gateway_order_id)
        .with_for_update().execution_options(populate_existing=True)
    )


async def _on_payment_event(db: AsyncSession, event_type: str, payload: dict) -> str | None:
    try:
        entity = payload["payload"]["payment"]["entity"]
        gp = GatewayPayment(
            id=entity["id"], order_id=entity.get("order_id") or "", status=EVENT_PAYMENT_STATUS[event_type],
            amount_paise=int(entity["amount"]), method=entity.get("method"), raw=entity,
        )
    except (KeyError, TypeError, ValueError):
        return "ignored: malformed payment payload"
    if not gp.order_id:
        return "ignored: payment has no order id"

    order = await _lock_order(db, gp.order_id)  # FIRST the order lock, then anything else
    if order is None:
        return "ignored: unknown order"  # 200 on purpose: retrying would never help

    if gp.amount_paise != order.amount_paise:
        log.error("order %s: payment %s amount %s != order amount %s, NOT fulfilling",
                  order.id, gp.id, gp.amount_paise, order.amount_paise)
        await payments_svc.apply_payment_event(db, order.id, gp)  # keep a record of what we were sent
        return f"ignored: amount mismatch (got {gp.amount_paise}, expected {order.amount_paise})"

    if gp.status == "captured":  # payment.captured and order.paid both mean "money received"
        already_done = order.status not in orders_svc.FULFILLABLE
        await orders_svc.fulfil_order(db, order.id, source="webhook", payment=gp)
        return "noop: order was already paid or closed" if already_done else None

    # authorized / failed: only update the payment. A failed attempt never fails the ORDER:
    # the customer can simply try again on the same order.
    outcome = await payments_svc.apply_payment_event(db, order.id, gp)
    return f"ignored: {outcome.detail}" if outcome.action == "ignored" else None


async def _on_refund_event(db: AsyncSession, event_type: str, payload: dict) -> str | None:
    try:
        entity = payload["payload"]["refund"]["entity"]
        gateway_refund_id, gateway_payment_id = entity["id"], entity["payment_id"]
    except (KeyError, TypeError):
        return "ignored: malformed refund payload"

    refund = await db.scalar(
        select(Refund).where(Refund.gateway_refund_id == gateway_refund_id)
        .with_for_update().execution_options(populate_existing=True)
    )
    if refund is None:  # the webhook can outrun our own bookkeeping: find it through the payment
        refund = await db.scalar(
            select(Refund).join(Payment, Payment.id == Refund.payment_id)
            .where(Payment.gateway_payment_id == gateway_payment_id)
            .with_for_update(of=Refund).execution_options(populate_existing=True)
        )
    if refund is None:
        return "ignored: unknown refund"
    if refund.status == "processed":
        return "noop: refund already processed"
    refund.gateway_refund_id = refund.gateway_refund_id or gateway_refund_id
    if event_type == "refund.processed":
        refund.status = "processed"
        refund.processed_at = await db_now(db)
    else:
        refund.status = "failed"
        log.error("refund %s failed at the gateway", refund.id)
    return None  # Day 9 also updates the order, tickets and seats here