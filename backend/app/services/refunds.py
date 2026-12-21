import logging
import uuid
from datetime import timedelta

from sqlalchemy import case, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import AppError
from app.db.session import SessionLocal
from app.models import (
    Event, Order, OrderItem, OrderStatus, Payment, Refund, Seat, SeatStatus, Ticket, TicketStatus, User,
)
from app.schemas.refund import RefundOut
from app.services.holds import db_now
from app.services.payment_gateway import GatewayError, GatewayRefund, get_gateway

log = logging.getLogger("app.refunds")

# Lock order everywhere: ORDER -> (refund / tickets / payments) -> HOLD -> SEATS


async def _lock_order(db: AsyncSession, order_id) -> Order | None:
    return await db.scalar(
        select(Order).where(Order.id == order_id).with_for_update().execution_options(populate_existing=True)
    )


async def _lock_refund(db: AsyncSession, order_id) -> Refund | None:
    return await db.scalar(
        select(Refund).where(Refund.order_id == order_id).with_for_update().execution_options(populate_existing=True)
    )


async def _pick_payment(db: AsyncSession, order_id) -> Payment | None:
    return await db.scalar(
        select(Payment)
        .where(Payment.order_id == order_id, Payment.status.in_(("captured", "authorized")))
        .order_by(case((Payment.status == "captured", 0), else_=1), Payment.created_at)
        .limit(1)
    )


def _view(order: Order, refund: Refund | None) -> RefundOut:
    return RefundOut(
        order_id=order.id, order_status=order.status,
        refund_id=refund.id if refund else None,
        refund_status=refund.status if refund else "processed",  # a free order is cancelled without any money moving
        amount_paise=refund.amount_paise if refund else 0,
        reason=refund.reason if refund else "cancelled",
        processed_at=refund.processed_at if refund else None,
    )


async def _view_for_order(db: AsyncSession, order_id) -> RefundOut:
    order = await db.get(Order, order_id, populate_existing=True)
    refund = await db.scalar(
        select(Refund).where(Refund.order_id == order_id).execution_options(populate_existing=True)
    )
    return _view(order, refund)


async def _finish(db: AsyncSession, order: Order, refund: Refund | None) -> RefundOut:
    await db.commit()  # release the row locks right away
    return _view(order, refund)


# ------------------------------------------------------------------ effects of the gateway's answer
async def _free_order_seats(db: AsyncSession, order_id) -> None:
    """Give this order's seats back to sale. Only seats still 'sold' are touched."""
    seat_ids = select(OrderItem.seat_id).where(OrderItem.order_id == order_id)
    locked = (
        await db.execute(
            select(Seat.id).where(Seat.id.in_(seat_ids), Seat.status == SeatStatus.sold.value)
            .order_by(Seat.id).with_for_update()
        )
    ).scalars().all()
    if locked:
        await db.execute(
            update(Seat).where(Seat.id.in_(locked))
            .values(status=SeatStatus.available.value, hold_id=None, held_until=None)
            .execution_options(synchronize_session=False)
        )


async def _finalize_processed(db: AsyncSession, order: Order, refund: Refund) -> None:
    """The money is back with the customer. Caller holds the order + refund locks and commits."""
    refund.status = "processed"
    refund.processed_at = await db_now(db)
    await db.execute(
        update(Payment).where(Payment.id == refund.payment_id, Payment.status.in_(("authorized", "captured")))
        .values(status="refunded").execution_options(synchronize_session=False)
    )
    if order.status in (OrderStatus.refund_pending.value, OrderStatus.paid.value):
        await db.execute(
            update(Ticket).where(Ticket.order_id == order.id, Ticket.status == TicketStatus.valid.value)
            .values(status=TicketStatus.refunded.value).execution_options(synchronize_session=False)
        )
        order.status = OrderStatus.refunded.value
        await _free_order_seats(db, order.id)
    # failed_seats_lost: those seats belong to somebody else now, so only the money moves
    log.info("refund %s processed for order %s (%s paise)", refund.id, order.id, refund.amount_paise)


async def _handle_failed(db: AsyncSession, order: Order, refund: Refund) -> None:
    """The gateway could not refund. Undo our side so the customer's ticket works again."""
    refund.status = "failed"
    if order.status == OrderStatus.refund_pending.value:
        await db.execute(
            update(Ticket)
            .where(Ticket.order_id == order.id, Ticket.status == TicketStatus.refunded.value, Ticket.used_at.is_(None))
            .values(status=TicketStatus.valid.value).execution_options(synchronize_session=False)
        )
        order.status = OrderStatus.paid.value
        log.error("refund %s FAILED at the gateway: order %s restored to paid", refund.id, order.id)
    else:
        log.error("refund %s FAILED at the gateway for order %s (%s): needs manual attention",
                  refund.id, order.id, order.status)


# ------------------------------------------------------------------ talking to the gateway
async def _record_result(db: AsyncSession, order_id, result: GatewayRefund) -> None:
    order = await _lock_order(db, order_id)
    refund = await _lock_refund(db, order_id)
    refund.gateway_refund_id = refund.gateway_refund_id or result.id  # the webhook may have set it first
    if refund.status == "pending":  # if the webhook already finished the job, don't touch anything
        if result.status == "processed":
            await _finalize_processed(db, order, refund)
        elif result.status == "failed":
            await _handle_failed(db, order, refund)
    await db.commit()


async def _send(db: AsyncSession, refund_id) -> tuple[uuid.UUID, bool]:
    """Ask the gateway to refund. Returns (order_id, accepted). Never holds a lock during the network call."""
    refund = await db.get(Refund, refund_id, populate_existing=True)
    payment = await db.get(Payment, refund.payment_id)
    order_id, amount, reason = refund.order_id, refund.amount_paise, refund.reason
    gateway_payment_id = payment.gateway_payment_id
    await db.commit()  # ends the read transaction; commit (not rollback) so loaded objects stay readable
    try:
        result = await get_gateway().refund(
            gateway_payment_id, amount, notes={"order_id": str(order_id), "reason": reason}
        )
    except GatewayError:
        # We can't tell whether the gateway received it, so we do NOT revert. It stays pending and is retried.
        log.error("refund call for order %s failed: stays pending, will be retried", order_id)
        return order_id, False
    await _record_result(db, order_id, result)
    return order_id, True


async def send_refund(db: AsyncSession, refund_id) -> RefundOut:
    order_id, _ = await _send(db, refund_id)
    return await _view_for_order(db, order_id)


# ------------------------------------------------------------------ entry points
async def request_refund(db: AsyncSession, user: User, order_id: uuid.UUID, reason: str | None) -> RefundOut:
    """Attendee (own order, before the cutoff) or the event's organizer (any time before check-in)."""
    settings = get_settings()
    user_id = user.id
    order = await _lock_order(db, order_id)
    if order is None:
        raise AppError(404, "ORDER_NOT_FOUND", "Order not found")
    event = await db.get(Event, order.event_id)
    is_owner, is_organizer = order.user_id == user_id, event.organizer_id == user_id
    if not (is_owner or is_organizer):
        raise AppError(403, "FORBIDDEN", "You can't refund this order")

    refund = await _lock_refund(db, order.id)
    if refund is not None and refund.status != "failed":
        return await _finish(db, order, refund)          # a repeat request: same refund, nothing new happens
    if order.status in (OrderStatus.refund_pending.value, OrderStatus.refunded.value):
        return await _finish(db, order, refund)          # a free order that was already cancelled
    if order.status != OrderStatus.paid.value:
        raise AppError(409, "ORDER_NOT_REFUNDABLE", f"An order that is {order.status} can't be refunded")

    now = await db_now(db)
    if not is_organizer and event.starts_at - now < timedelta(hours=settings.refund_cutoff_hours):
        raise AppError(409, "REFUND_WINDOW_CLOSED",
                       f"Refunds close {settings.refund_cutoff_hours} hours before the event")

    tickets = (
        await db.execute(
            select(Ticket).where(Ticket.order_id == order.id).order_by(Ticket.id)
            .with_for_update().execution_options(populate_existing=True)
        )
    ).scalars().all()
    if any(t.status == TicketStatus.used.value for t in tickets):
        raise AppError(409, "TICKET_ALREADY_USED", "A ticket from this order has already been used")
    live = [t for t in tickets if t.status == TicketStatus.valid.value]
    if not live:
        raise AppError(409, "ORDER_NOT_REFUNDABLE", "This order has no valid tickets left")

    why = (reason or "").strip() or ("organizer_refund" if is_organizer else "customer_request")

    if order.amount_paise == 0:  # free ticket: cancel it, no money and no gateway involved
        for t in live:
            t.status = TicketStatus.refunded.value
        order.status = OrderStatus.refunded.value
        await _free_order_seats(db, order.id)
        await db.commit()
        log.info("free order %s cancelled by %s", order.id, "organizer" if is_organizer else "owner")
        return _view(order, None)

    payment = await _pick_payment(db, order.id)
    if payment is None:
        raise AppError(409, "NO_PAYMENT_ON_RECORD", "No payment is recorded for this order yet")

    for t in live:
        t.status = TicketStatus.refunded.value           # unusable from this moment on
    order.status = OrderStatus.refund_pending.value
    if refund is None:
        refund = Refund(order_id=order.id, payment_id=payment.id, amount_paise=order.amount_paise,
                        status="pending", reason=why)
        db.add(refund)
    else:                                                # retry of a refund that failed earlier: reuse the row
        refund.status, refund.gateway_refund_id, refund.processed_at = "pending", None, None
        refund.payment_id, refund.reason = payment.id, why
    await db.commit()                                    # recorded in OUR books before we ask the gateway
    return await send_refund(db, refund.id)


async def refund_order(db: AsyncSession, order_id, reason: str) -> Refund | None:
    """System-initiated full refund (used when a late payment lost its seats). No policy checks."""
    order = await _lock_order(db, order_id)
    if order is None:
        return None
    existing = await _lock_refund(db, order_id)
    if existing is not None:
        await db.commit()
        return existing
    payment = await _pick_payment(db, order_id)
    if payment is None:
        log.error("order %s needs a refund but no paid payment is recorded for it", order_id)
        await db.commit()
        return None
    refund = Refund(order_id=order_id, payment_id=payment.id, amount_paise=payment.amount_paise,
                    status="pending", reason=reason)
    db.add(refund)
    await db.commit()
    refund_id = refund.id
    await _send(db, refund_id)
    return await db.get(Refund, refund_id, populate_existing=True)


async def apply_refund_event(db: AsyncSession, order_id, event_type: str, gateway_refund_id: str) -> str | None:
    """Called by the webhook handler. Returns None if something changed, else a note saying why not."""
    order = await _lock_order(db, order_id)
    refund = await _lock_refund(db, order_id)
    if order is None or refund is None:
        return "ignored: unknown refund"
    refund.gateway_refund_id = refund.gateway_refund_id or gateway_refund_id
    if event_type == "refund.processed":
        if refund.status == "processed":
            return "noop: refund already processed"
        await _finalize_processed(db, order, refund)
        return None
    if refund.status != "pending":
        return f"ignored: refund already {refund.status}"
    await _handle_failed(db, order, refund)
    return None


async def retry_pending_refunds(min_age_seconds: int = 120, batch_size: int = 20) -> int:
    """Refunds we recorded but never managed to send. Returns how many the gateway accepted."""
    async with SessionLocal() as db:
        ids = list(
            (
                await db.scalars(
                    select(Refund.id)
                    .where(Refund.status == "pending", Refund.gateway_refund_id.is_(None),
                           Refund.created_at <= func.now() - timedelta(seconds=min_age_seconds))
                    .order_by(Refund.created_at).limit(batch_size)
                )
            ).all()
        )
    accepted = 0
    for refund_id in ids:
        async with SessionLocal() as db:
            try:
                _, ok = await _send(db, refund_id)
            except Exception:
                log.exception("retrying refund %s crashed", refund_id)
                continue
            accepted += 1 if ok else 0
    return accepted