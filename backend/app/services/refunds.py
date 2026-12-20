import logging
import uuid

from sqlalchemy import case, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Order, Payment, Refund
from app.services.holds import db_now
from app.services.payment_gateway import GatewayError, get_gateway

log = logging.getLogger("app.refunds")


async def refund_order(db: AsyncSession, order_id: uuid.UUID, reason: str) -> Refund | None:
    """Full refund of the order's payment. Idempotent: an order can only ever have one refund."""
    await db.scalar(  # serialize concurrent callers on the order row
        select(Order.id).where(Order.id == order_id).with_for_update()
    )
    existing = await db.scalar(select(Refund).where(Refund.order_id == order_id))
    if existing is not None:
        await db.commit()
        return existing

    payment = await db.scalar(
        select(Payment)
        .where(Payment.order_id == order_id, Payment.status.in_(("captured", "authorized")))
        .order_by(case((Payment.status == "captured", 0), else_=1))
        .limit(1)
    )
    if payment is None:
        log.error("order %s needs a refund but no paid payment is recorded for it", order_id)
        await db.commit()
        return None

    refund = Refund(
        order_id=order_id, payment_id=payment.id, amount_paise=payment.amount_paise,
        status="pending", reason=reason,
    )
    db.add(refund)
    await db.commit()  # the refund is in OUR books before we ask the gateway for anything
    refund_id, gateway_payment_id, amount = refund.id, payment.gateway_payment_id, payment.amount_paise

    try:
        result = await get_gateway().refund(
            gateway_payment_id, amount, notes={"order_id": str(order_id), "reason": reason}
        )
    except GatewayError:
        log.error("refund call failed for order %s: the row stays 'pending' (Day 9 adds retries)", order_id)
        return refund

    refund = await db.get(Refund, refund_id, populate_existing=True)
    refund.gateway_refund_id = result.id
    refund.status = result.status if result.status in ("pending", "processed", "failed") else "pending"
    if refund.status == "processed":
        refund.processed_at = await db_now(db)
    await db.commit()
    log.info("order %s refunded (%s): %s paise, status %s", order_id, reason, amount, refund.status)
    return refund 