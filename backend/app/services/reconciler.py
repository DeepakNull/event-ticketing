import logging
from datetime import timedelta

from sqlalchemy import func, select

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.models import Hold, HoldStatus, Order, OrderStatus
from app.services import orders as orders_svc
from app.services import payments as payments_svc
from app.services import seat_gate
from app.services.holds import db_now, free_seats_of_holds
from app.services.payment_gateway import get_gateway

log = logging.getLogger("app.reconciler")


async def _candidates(min_age_seconds: int, batch_size: int):
    async with SessionLocal() as db:
        return (
            await db.execute(
                select(Order.id, Order.gateway_order_id)
                .where(
                    Order.status == OrderStatus.pending.value,
                    Order.gateway_order_id.is_not(None),
                    Order.created_at <= func.now() - timedelta(seconds=min_age_seconds),
                    Order.created_at > func.now() - timedelta(hours=24),
                )
                .order_by(Order.created_at)
                .limit(batch_size)
            )
        ).all()


async def _reconcile_one(order_id, gateway_order_id: str) -> str:
    # 1. ask the gateway FIRST: no locks held, no transaction open during the network call
    payments = await get_gateway().fetch_order_payments(gateway_order_id)

    async with SessionLocal() as db:
        # 2. now lock. SKIP LOCKED: if a webhook or another reconciler has it, they're already on it.
        order = await db.scalar(
            select(Order).where(Order.id == order_id)
            .with_for_update(skip_locked=True).execution_options(populate_existing=True)
        )
        if order is None or order.status != OrderStatus.pending.value:
            return "skipped"

        captured = [p for p in payments if p.status == "captured"]
        usable = [p for p in captured if p.amount_paise == order.amount_paise]
        usable_ids = {p.id for p in usable}
        for p in payments:  # record failed/authorized attempts (and wrong-amount payments) for visibility
            if p.id not in usable_ids:
                await payments_svc.apply_payment_event(db, order.id, p)

        if usable:
            done = await orders_svc.fulfil_order(db, order.id, source="reconciler", payment=usable[0])
            return "fulfilled" if done.status == OrderStatus.paid.value else "lost"
        if captured:
            log.error("order %s: captured payment with the wrong amount, left for manual review", order.id)

        # 3. nothing paid. Is the customer still inside hold + payment grace? (checkout extended expires_at)
        hold = await db.scalar(
            select(Hold).where(Hold.id == order.hold_id).with_for_update().execution_options(populate_existing=True)
        )
        now = await db_now(db)
        if hold is not None and hold.status == HoldStatus.active.value and hold.expires_at >= now:
            await db.commit()  # keeps the payment rows we recorded above
            return "waiting"

        freed = []
        if hold is not None and hold.status == HoldStatus.active.value:  # the sweeper hasn't reached it yet
            freed = await free_seats_of_holds(db, [hold.id])
            hold.status = HoldStatus.expired.value
        order.status = OrderStatus.expired.value
        event_id, hold_id = order.event_id, order.hold_id
        await db.commit()
        if freed:
            await seat_gate.release(event_id, [seat_id for seat_id, _, _ in freed], hold_id)
        log.info("order %s expired unpaid", order_id)
        return "expired"


async def reconcile_pending_orders(min_age_seconds: int | None = None, batch_size: int = 50) -> dict:
    """Check pending orders against the gateway. Safe to run in several processes at once."""
    min_age = get_settings().reconcile_after_seconds if min_age_seconds is None else min_age_seconds
    stats = {"checked": 0, "fulfilled": 0, "lost": 0, "expired": 0, "waiting": 0, "skipped": 0, "errors": 0}
    while True:
        batch = await _candidates(min_age, batch_size)
        progressed = 0
        for order_id, gateway_order_id in batch:
            stats["checked"] += 1
            try:
                outcome = await _reconcile_one(order_id, gateway_order_id)
            except Exception:  # one bad order must never stop the others
                log.exception("reconcile failed for order %s", order_id)
                stats["errors"] += 1
                continue
            stats[outcome] += 1
            if outcome in ("fulfilled", "lost", "expired"):
                progressed += 1  # these left the 'pending' set, so the next batch is a different set
        if len(batch) < batch_size or progressed == 0:
            return stats