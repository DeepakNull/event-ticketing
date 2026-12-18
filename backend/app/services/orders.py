import logging
import secrets
import uuid
from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import AppError
from app.models import (
    Category, Event, Hold, HoldStatus, Order, OrderItem, OrderStatus,
    Payment, Seat, SeatStatus, Ticket, User,
)
from app.schemas.order import (
    CheckoutOut, EventBrief, OrderItemOut, OrderOut, OrderSummary, TicketOut, VerifyPaymentIn,
)
from app.services import seat_gate
from app.services.holds import db_now, get_owned_hold
from app.services.payment_gateway import GatewayError, GatewayPayment, get_gateway

log = logging.getLogger("app.orders")

LIVE_ORDER_STATUSES = (OrderStatus.pending.value, OrderStatus.paid.value)
FULFILLABLE = (OrderStatus.pending.value, OrderStatus.expired.value)  # 'expired' = late payment (Day 7)
SEAT_ORDER = (Category.sort_order, func.length(Seat.row_label), Seat.row_label, Seat.seat_number)
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O/1/I/L: easy to read out loud at the gate


def new_ticket_code() -> str:
    raw = "".join(secrets.choice(CODE_ALPHABET) for _ in range(12))
    return "-".join(raw[i : i + 4] for i in range(0, 12, 4))  # e.g. K7QD-2MXA-9PTR


# ============================================================ checkout
async def _find_existing_order(db: AsyncSession, user_id, hold_id, key: str) -> Order | None:
    """The idempotency check. Same key + same hold = replay. Same key + other hold = client bug.
    A different key for a hold that already has a live order also returns that order (one live order per hold)."""
    by_key = await db.scalar(
        select(Order)
        .where(Order.user_id == user_id, Order.idempotency_key == key)
        .execution_options(populate_existing=True)
    )
    if by_key is not None:
        if by_key.hold_id != hold_id:
            raise AppError(409, "IDEMPOTENCY_KEY_REUSED", "This Idempotency-Key was already used for another hold")
        return by_key
    return await db.scalar(
        select(Order)
        .where(Order.user_id == user_id, Order.hold_id == hold_id, Order.status.in_(LIVE_ORDER_STATUSES))
        .order_by(Order.created_at)
        .limit(1)
        .execution_options(populate_existing=True)
    )


def _ensure_hold_payable(hold: Hold, now) -> None:
    if hold.status == HoldStatus.converted.value:
        raise AppError(409, "HOLD_NOT_ACTIVE", "This hold has already been checked out")
    if hold.status != HoldStatus.active.value or hold.expires_at <= now:
        raise AppError(409, "HOLD_EXPIRED", "Your hold expired. Please pick your seats again")


async def _price_items(db: AsyncSession, hold_id) -> list[tuple[uuid.UUID, int]]:
    """(seat_id, price_paise) for the seats this hold owns, with prices read from the DATABASE."""
    rows = (
        await db.execute(
            select(Seat.id, Category.price_paise)
            .join(Category, Category.id == Seat.category_id)
            .where(Seat.hold_id == hold_id, Seat.status == SeatStatus.held.value)
            .order_by(Seat.id)
        )
    ).all()
    if not rows:
        raise AppError(409, "HOLD_EXPIRED", "Your hold expired. Please pick your seats again")
    return [(r.id, r.price_paise) for r in rows]


async def _checkout_response(db: AsyncSession, order: Order) -> CheckoutOut:
    requires_payment = order.status == OrderStatus.pending.value and order.gateway_order_id is not None
    hold = await db.get(Hold, order.hold_id, populate_existing=True)
    expires = hold.expires_at if hold is not None and hold.status == HoldStatus.active.value else None
    return CheckoutOut(
        order_id=order.id, status=order.status, requires_payment=requires_payment,
        gateway_order_id=order.gateway_order_id, amount_paise=order.amount_paise, currency=order.currency,
        key_id=get_gateway().key_id if requires_payment else None, hold_expires_at=expires,
    )


async def _persist_order(
    db: AsyncSession, user_id, hold_id, key: str, order_id: uuid.UUID,
    gateway_order_id: str | None, expected_amount: int,
) -> Order:
    """Transaction 2: lock the hold, re-validate, insert order + items, extend the hold."""
    settings = get_settings()
    hold = await db.scalar(
        select(Hold).where(Hold.id == hold_id).with_for_update().execution_options(populate_existing=True)
    )
    if hold is None:
        raise AppError(404, "HOLD_NOT_FOUND", "Hold not found")
    now = await db_now(db)

    # Another request with the same key may have won the race while we were talking to the gateway.
    # We hold the hold-row lock now, so if an order exists it's committed and visible here.
    if await _find_existing_order(db, user_id, hold_id, key) is not None:
        await db.rollback()  # release the lock
        return await _find_existing_order(db, user_id, hold_id, key)

    _ensure_hold_payable(hold, now)
    items = await _price_items(db, hold_id)
    amount = sum(price for _, price in items)
    if amount != expected_amount:
        raise AppError(409, "PRICE_CHANGED", "Prices changed. Please pick your seats again")

    new_expiry = None
    try:
        order = Order(
            id=order_id, user_id=user_id, event_id=hold.event_id, hold_id=hold_id,
            status=OrderStatus.pending.value, amount_paise=amount, currency="INR",
            idempotency_key=key, gateway_order_id=gateway_order_id,
        )
        db.add(order)
        await db.flush()
        db.add_all([OrderItem(order_id=order_id, seat_id=sid, price_paise=price) for sid, price in items])

        if gateway_order_id is not None:  # a paid checkout: never let the hold run out mid-payment
            candidate = now + timedelta(minutes=settings.payment_grace_minutes)
            if candidate > hold.expires_at:
                hold.expires_at = candidate
                await db.execute(
                    update(Seat)
                    .where(Seat.hold_id == hold_id, Seat.status == SeatStatus.held.value)
                    .values(held_until=candidate)
                    .execution_options(synchronize_session=False)
                )
                new_expiry = candidate
        await db.commit()
    except IntegrityError:  # e.g. same key used concurrently for two different holds
        await db.rollback()
        existing = await _find_existing_order(db, user_id, hold_id, key)
        if existing is None:
            raise
        return existing

    if new_expiry is not None and settings.redis_gate_enabled:
        remaining = max(1, int((new_expiry - now).total_seconds()))
        await seat_gate.extend(hold.event_id, [sid for sid, _ in items], hold_id, remaining)
    return order


async def create_checkout(db: AsyncSession, user: User, hold_id: uuid.UUID, idempotency_key: str | None) -> CheckoutOut:
    key = (idempotency_key or "").strip()
    if not key:
        raise AppError(400, "IDEMPOTENCY_KEY_REQUIRED", "Send an Idempotency-Key header")
    if not 8 <= len(key) <= 100:
        raise AppError(400, "IDEMPOTENCY_KEY_INVALID", "Idempotency-Key must be 8 to 100 characters")

    # 1. replay of an earlier request? Return the same order.
    replay = await _find_existing_order(db, user.id, hold_id, key)
    if replay is not None:
        return await _checkout_response(db, replay)

    # 2. read-only validation: 404/403 for the hold, 409 if it's expired, price from the DB
    hold = await get_owned_hold(db, hold_id, user)
    _ensure_hold_payable(hold, await db_now(db))
    items = await _price_items(db, hold.id)
    total = sum(price for _, price in items)
    user_id = user.id
    order_id = uuid.uuid4()

    # 3a. free event: no gateway at all
    if total == 0:
        order = await _persist_order(db, user_id, hold_id, key, order_id, None, 0)
        order = await fulfil_order(db, order.id, source="free")
        return await _checkout_response(db, order)

    # 3b. paid: talk to the gateway FIRST, outside any lock and outside any open transaction.
    # rollback() just ends our read-only transaction (it frees the DB connection while we wait on the network).
    gateway = get_gateway()
    await db.rollback()
    try:
        gorder = await gateway.create_order(
            total, receipt=str(order_id), notes={"hold_id": str(hold_id), "user_id": str(user_id)}
        )
    except GatewayError:
        # Nothing was written to our database, so the hold is exactly as it was.
        raise AppError(
            502, "PAYMENT_GATEWAY_ERROR",
            "The payment provider is unavailable. Your seats are still held, please try again.",
        )

    order = await _persist_order(db, user_id, hold_id, key, order_id, gorder.id, total)
    return await _checkout_response(db, order)


# ============================================================ fulfilment
async def record_payment(db: AsyncSession, order_id: uuid.UUID, p: GatewayPayment) -> None:
    """Insert the payment, or update it, but never overwrite a final status (captured/refunded/failed).
    Two paths (verify-payment and, from Day 7, the webhook) can record the same payment id at the same time."""
    stmt = pg_insert(Payment).values(
        id=uuid.uuid4(), order_id=order_id, gateway_payment_id=p.id, status=p.status,
        amount_paise=p.amount_paise, method=p.method, raw=p.raw,
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=[Payment.gateway_payment_id],
        set_={"status": p.status, "method": p.method, "raw": p.raw},
        where=Payment.status.in_(("created", "authorized")),
    )
    await db.execute(stmt)


def _claimable(seat: Seat, hold_id: uuid.UUID, now) -> bool:
    """Can this paid order still take this seat?"""
    if seat.status == SeatStatus.held.value:
        if seat.hold_id == hold_id:
            return True  # still ours, even if the hold's clock ran out: nobody took it
        return seat.held_until is not None and seat.held_until < now  # another hold that already expired
    return seat.status == SeatStatus.available.value  # swept, and nobody grabbed it since


async def fulfil_order(db: AsyncSession, order_id: uuid.UUID, source: str, payment: GatewayPayment | None = None) -> Order:
    """Turn a paid order into tickets. Safe to call any number of times, from any number of places at once."""
    # lock order: ORDER -> HOLD -> SEATS (hold -> seats matches Day 4's code)
    order = await db.scalar(
        select(Order).where(Order.id == order_id).with_for_update().execution_options(populate_existing=True)
    )
    if order is None:
        raise AppError(404, "ORDER_NOT_FOUND", "Order not found")

    if payment is not None:
        await record_payment(db, order.id, payment)

    if order.status not in FULFILLABLE:  # already paid / refunded / failed: nothing more to do
        await db.commit()
        log.info("order %s: fulfil via %s ignored (already %s)", order.id, source, order.status)
        return order

    hold = await db.scalar(
        select(Hold).where(Hold.id == order.hold_id).with_for_update().execution_options(populate_existing=True)
    )
    seat_ids = (
        await db.execute(select(OrderItem.seat_id).where(OrderItem.order_id == order.id).order_by(OrderItem.seat_id))
    ).scalars().all()
    seats = (
        await db.execute(
            select(Seat).where(Seat.id.in_(seat_ids)).order_by(Seat.id).with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalars().all()
    now = await db_now(db)

    if len(seats) != len(seat_ids) or not all(_claimable(s, order.hold_id, now) for s in seats):
        # Money arrived but the seats went to someone else. Day 7 adds the automatic refund here.
        order.status = OrderStatus.failed_seats_lost.value
        await db.commit()
        log.warning("order %s (via %s): paid but seats are gone, needs a refund", order.id, source)
        return order

    for seat in seats:
        seat.status = SeatStatus.sold.value
        seat.hold_id = None
        seat.held_until = None
    db.add_all(
        [
            Ticket(order_id=order.id, event_id=order.event_id, seat_id=sid, user_id=order.user_id, code=new_ticket_code())
            for sid in seat_ids
        ]
    )
    order.status = OrderStatus.paid.value
    order.paid_at = now
    if hold is not None:
        hold.status = HoldStatus.converted.value
    await db.commit()
    log.info("order %s paid via %s: %s ticket(s)", order.id, source, len(seat_ids))

    await seat_gate.release(order.event_id, list(seat_ids), order.hold_id)  # best-effort cleanup
    return order


async def verify_payment(db: AsyncSession, user: User, order_id: uuid.UUID, data: VerifyPaymentIn) -> OrderOut:
    """Fast path: the browser reports a successful payment and proves it with Razorpay's signature."""
    order = await get_owned_order(db, order_id, user)
    if order.gateway_order_id is None:
        raise AppError(400, "NO_PAYMENT_REQUIRED", "This order doesn't need a payment")
    if data.razorpay_order_id != order.gateway_order_id:
        raise AppError(400, "ORDER_MISMATCH", "This payment belongs to a different order")
    gateway = get_gateway()
    if not gateway.verify_checkout_signature(order.gateway_order_id, data.razorpay_payment_id, data.razorpay_signature):
        raise AppError(400, "INVALID_SIGNATURE", "Payment signature is invalid")

    # The signature only exists after a successful payment, but capture may still be in flight, so we
    # record 'authorized'. The webhook (Day 7) upgrades it to 'captured'.
    payment = GatewayPayment(
        id=data.razorpay_payment_id, order_id=order.gateway_order_id, status="authorized",
        amount_paise=order.amount_paise,
    )
    order = await fulfil_order(db, order.id, source="verify_payment", payment=payment)
    return await build_order_view(db, order)


# ============================================================ reading
async def get_owned_order(db: AsyncSession, order_id: uuid.UUID, user: User) -> Order:
    order = await db.get(Order, order_id, populate_existing=True)
    if order is None:
        raise AppError(404, "ORDER_NOT_FOUND", "Order not found")
    if order.user_id != user.id:
        raise AppError(403, "FORBIDDEN", "This order isn't yours")
    return order


async def build_order_view(db: AsyncSession, order: Order) -> OrderOut:
    event = await db.get(Event, order.event_id)
    item_rows = (
        await db.execute(
            select(
                OrderItem.seat_id, OrderItem.price_paise, Category.name.label("category_name"),
                Seat.row_label, Seat.seat_number,
            )
            .join(Seat, Seat.id == OrderItem.seat_id)
            .join(Category, Category.id == Seat.category_id)
            .where(OrderItem.order_id == order.id)
            .order_by(*SEAT_ORDER)
        )
    ).mappings().all()
    ticket_rows = (
        await db.execute(
            select(
                Ticket.id, Ticket.code, Ticket.status, Ticket.seat_id,
                Category.name.label("category_name"), Seat.row_label, Seat.seat_number,
            )
            .join(Seat, Seat.id == Ticket.seat_id)
            .join(Category, Category.id == Seat.category_id)
            .where(Ticket.order_id == order.id)
            .order_by(*SEAT_ORDER)
        )
    ).mappings().all()
    return OrderOut(
        id=order.id, status=order.status, amount_paise=order.amount_paise, currency=order.currency,
        gateway_order_id=order.gateway_order_id, created_at=order.created_at, paid_at=order.paid_at,
        event=EventBrief(id=event.id, title=event.title, venue=event.venue, starts_at=event.starts_at),
        items=[OrderItemOut(**r) for r in item_rows],
        tickets=[TicketOut(**r) for r in ticket_rows],
    )


async def list_my_orders(db: AsyncSession, user: User) -> list[OrderSummary]:
    counts = select(Ticket.order_id, func.count().label("n")).group_by(Ticket.order_id).subquery()
    rows = (
        await db.execute(
            select(Order, Event.title, func.coalesce(counts.c.n, 0))
            .join(Event, Event.id == Order.event_id)
            .outerjoin(counts, counts.c.order_id == Order.id)
            .where(Order.user_id == user.id)
            .order_by(Order.created_at.desc())
        )
    ).all()
    return [
        OrderSummary(
            id=o.id, status=o.status, amount_paise=o.amount_paise, currency=o.currency, event_id=o.event_id,
            event_title=title, created_at=o.created_at, paid_at=o.paid_at, ticket_count=n,
        )
        for o, title, n in rows
    ]