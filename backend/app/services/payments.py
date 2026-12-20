import logging
import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Payment
from app.services.payment_gateway import GatewayPayment

log = logging.getLogger("app.payments")

RANK = {"created": 0, "authorized": 1, "captured": 2, "refunded": 3}
TERMINAL = {"failed", "refunded"}


def next_payment_status(current: str | None, incoming: str) -> str | None:
    """The new status, or None if the event must be ignored. States only move forward."""
    if incoming not in RANK and incoming != "failed":
        return None  # unknown status string
    if current is None:
        return incoming  # first time we hear about this payment (in any state: events can arrive out of order)
    if current == incoming or current in TERMINAL:
        return None  # duplicate, or the payment is already finished
    if incoming == "failed":
        return None if current == "captured" else "failed"  # failed NEVER overrides captured
    return incoming if RANK[incoming] > RANK[current] else None  # never go backwards


@dataclass
class PaymentOutcome:
    action: str  # "created" | "advanced" | "ignored"
    status: str  # the payment's status afterwards
    detail: str = ""


async def apply_payment_event(db: AsyncSession, order_id: uuid.UUID, p: GatewayPayment) -> PaymentOutcome:
    """Insert or advance a payment. Caller must already hold the ORDER row lock. Does not commit."""
    inserted = await db.scalar(
        pg_insert(Payment)
        .values(
            id=uuid.uuid4(), order_id=order_id, gateway_payment_id=p.id, status=p.status,
            amount_paise=p.amount_paise, method=p.method, raw=p.raw,
        )
        .on_conflict_do_nothing(index_elements=[Payment.gateway_payment_id])
        .returning(Payment.id)
    )
    if inserted is not None:
        return PaymentOutcome("created", p.status)

    payment = await db.scalar(
        select(Payment).where(Payment.gateway_payment_id == p.id)
        .with_for_update().execution_options(populate_existing=True)
    )
    new_status = next_payment_status(payment.status, p.status)
    if new_status is None:
        log.info("payment %s: ignored %s event (already %s)", p.id, p.status, payment.status)
        return PaymentOutcome("ignored", payment.status, f"{p.status} after {payment.status}")
    payment.status = new_status
    payment.method = p.method or payment.method
    payment.raw = p.raw
    return PaymentOutcome("advanced", new_status)