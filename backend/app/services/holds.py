import logging
import uuid
from collections import defaultdict
from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import AppError
from app.db.session import SessionLocal
from app.models import Category, Event, EventStatus, Hold, HoldStatus, Seat, SeatStatus, User
from app.schemas.hold import HoldOut, HoldSeatOut
from app.services import seat_gate  # call as seat_gate.acquire(...) so tests can monkeypatch it

log = logging.getLogger("app.holds")


async def db_now(db: AsyncSession):
    """The DATABASE clock (not the app server's). clock_timestamp() is the real current time."""
    return await db.scalar(select(func.clock_timestamp()))


# ------------------------------------------------------------------ create
async def create_hold(db: AsyncSession, user: User, event_id: uuid.UUID, seat_ids: list[uuid.UUID]) -> HoldOut:
    settings = get_settings()

    # ---- A. validate (read-only, no locks) ----
    event = await db.get(Event, event_id)
    if event is None:
        raise AppError(404, "EVENT_NOT_FOUND", "Event not found")
    now = await db_now(db)
    if event.status != EventStatus.published.value or event.starts_at <= now:
        raise AppError(400, "EVENT_NOT_ON_SALE", "This event is not on sale")

    found = await db.scalar(
        select(func.count()).select_from(Seat).where(Seat.id.in_(seat_ids), Seat.event_id == event_id)
    )
    if found != len(seat_ids):
        raise AppError(422, "INVALID_SEATS", "One or more seats don't belong to this event")

    existing = await db.scalar(
        select(Hold.id).where(
            Hold.user_id == user.id,
            Hold.event_id == event_id,
            Hold.status == HoldStatus.active.value,
            Hold.expires_at > now,  # a stale, expired hold must not block the user
        )
    )
    if existing:
        raise AppError(
            409, "ACTIVE_HOLD_EXISTS", "You already have an active hold for this event",
            details={"hold_id": str(existing)},
        )

    # ---- B. one id, used in Redis AND Postgres; sorted so every code path uses the same order ----
    hold_id = uuid.uuid4()
    ids = sorted(seat_ids)

    # ---- C. Redis gate (fast reject, never the final word) ----
    gate_acquired = False
    if settings.redis_gate_enabled:
        try:
            taken = await seat_gate.acquire(event_id, ids, hold_id, settings.hold_ttl_seconds)
        except seat_gate.REDIS_DOWN:
            log.warning("redis unavailable, skipping seat gate (postgres still guarantees correctness)")
        else:
            if taken:
                raise AppError(
                    409, "SEATS_UNAVAILABLE", "Some seats were just taken",
                    details={"seat_ids": [str(s) for s in taken]},
                )
            gate_acquired = True

    # ---- D. Postgres decides ----
    try:
        # Lock the rows in id order (prevents deadlocks). populate_existing = never trust cached objects.
        seats = (
            await db.execute(
                select(Seat)
                .where(Seat.id.in_(ids), Seat.event_id == event_id)
                .order_by(Seat.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalars().all()
        if len(seats) != len(ids):
            raise AppError(422, "INVALID_SEATS", "One or more seats don't belong to this event")

        # Check AFTER the locks are held. The DB clock is read once and used everywhere below.
        locked_at = await db_now(db)
        unusable = [
            s.id
            for s in seats
            if not (
                s.status == SeatStatus.available.value
                or (s.status == SeatStatus.held.value and s.held_until is not None and s.held_until < locked_at)
            )
        ]
        if unusable:
            raise AppError(
                409, "SEATS_UNAVAILABLE", "Some seats were just taken",
                details={"seat_ids": [str(s) for s in unusable]},
            )

        expires_at = locked_at + timedelta(seconds=settings.hold_ttl_seconds)
        hold = Hold(
            id=hold_id, event_id=event_id, user_id=user.id,
            status=HoldStatus.active.value, expires_at=expires_at,
        )
        db.add(hold)
        await db.flush()  # the hold row must exist before seats.hold_id (a foreign key) points at it
        for seat in seats:  # this also takes over seats from an expired, unswept hold
            seat.status = SeatStatus.held.value
            seat.hold_id = hold_id
            seat.held_until = expires_at
        await db.commit()
    except Exception:
        await db.rollback()  # free the row locks first
        if gate_acquired:
            await seat_gate.release(event_id, ids, hold_id)
        raise

    return await build_hold_view(db, hold)


# ------------------------------------------------------------------ read
async def build_hold_view(db: AsyncSession, hold: Hold) -> HoldOut:
    now = await db_now(db)
    status = hold.status
    if status == HoldStatus.active.value and hold.expires_at <= now:
        status = HoldStatus.expired.value  # expired but not yet swept

    seats: list[HoldSeatOut] = []
    seconds_left = 0
    if status == HoldStatus.active.value:
        seconds_left = max(0, int((hold.expires_at - now).total_seconds()))
        rows = (
            await db.execute(
                select(
                    Seat.id, Seat.category_id, Category.name.label("category_name"),
                    Seat.row_label, Seat.seat_number, Category.price_paise,
                )
                .join(Category, Category.id == Seat.category_id)
                .where(Seat.hold_id == hold.id)
                .order_by(Category.sort_order, func.length(Seat.row_label), Seat.row_label, Seat.seat_number)
            )
        ).mappings().all()
        seats = [HoldSeatOut(**r) for r in rows]

    return HoldOut(
        id=hold.id, event_id=hold.event_id, status=status, expires_at=hold.expires_at,
        seconds_left=seconds_left, total_paise=sum(s.price_paise for s in seats), seats=seats,
    )


async def get_owned_hold(db: AsyncSession, hold_id: uuid.UUID, user: User, for_update: bool = False) -> Hold:
    stmt = select(Hold).where(Hold.id == hold_id)
    if for_update:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    hold = await db.scalar(stmt)
    if hold is None:
        raise AppError(404, "HOLD_NOT_FOUND", "Hold not found")
    if hold.user_id != user.id:
        raise AppError(403, "FORBIDDEN", "This hold isn't yours")
    return hold


async def get_user_holds(db: AsyncSession, user: User) -> list[HoldOut]:
    holds = (
        await db.execute(
            select(Hold)
            .where(Hold.user_id == user.id)
            .order_by(Hold.expires_at.desc())
        )
    ).scalars().all()

    return [
        await build_hold_view(db, hold)
        for hold in holds
    ]


# ------------------------------------------------------------------ release
async def _free_seats_of_holds(db: AsyncSession, hold_ids: list[uuid.UUID]) -> list[tuple]:
    """Free every seat still owned by these holds. Returns (seat_id, event_id, old_hold_id) tuples.
    Seats are locked in id order (same as create_hold), and the hold_id filter means a seat that was
    already taken over by someone else is left alone."""
    rows = (
        await db.execute(
            select(Seat.id, Seat.event_id, Seat.hold_id)
            .where(Seat.hold_id.in_(hold_ids), Seat.status == SeatStatus.held.value)
            .order_by(Seat.id)
            .with_for_update()
        )
    ).all()
    if rows:
        await db.execute(
            update(Seat)
            .where(Seat.id.in_([r.id for r in rows]))
            .values(status=SeatStatus.available.value, hold_id=None, held_until=None)
            .execution_options(synchronize_session=False)
        )
    return [(r.id, r.event_id, r.hold_id) for r in rows]


async def release_hold(db: AsyncSession, hold_id: uuid.UUID, user: User) -> None:
    hold = await get_owned_hold(db, hold_id, user, for_update=True)
    if hold.status == HoldStatus.converted.value:
        raise AppError(409, "HOLD_NOT_ACTIVE", "This hold has already been turned into an order")
    if hold.status != HoldStatus.active.value:
        return  # already released/expired: nothing to do

    event_id = hold.event_id
    freed = await _free_seats_of_holds(db, [hold.id])
    hold.status = HoldStatus.released.value
    await db.commit()
    await seat_gate.release(event_id, [seat_id for seat_id, _, _ in freed], hold_id)


# ------------------------------------------------------------------ sweeper
async def release_expired_holds(batch_size: int = 100) -> int:
    """Expire overdue holds in batches. SKIP LOCKED lets several sweepers run side by side safely.
    Returns how many holds were expired."""
    total = 0
    while True:
        async with SessionLocal() as db:
            ids = (
                await db.execute(
                    select(Hold.id)
                    .where(Hold.status == HoldStatus.active.value, Hold.expires_at < func.now())
                    .order_by(Hold.expires_at)
                    .limit(batch_size)
                    .with_for_update(skip_locked=True)
                )
            ).scalars().all()
            if not ids:
                return total
            freed = await _free_seats_of_holds(db, list(ids))
            await db.execute(
                update(Hold).where(Hold.id.in_(ids)).values(status=HoldStatus.expired.value)
                .execution_options(synchronize_session=False)
            )
            await db.commit()

        total += len(ids)
        # Redis cleanup AFTER the commit: a Redis failure must never undo the database work.
        by_hold: dict[tuple, list] = defaultdict(list)
        for seat_id, event_id, hold_id in freed:
            by_hold[(event_id, hold_id)].append(seat_id)
        for (event_id, hold_id), seat_ids in by_hold.items():
            await seat_gate.release(event_id, seat_ids, hold_id)
            
free_seats_of_holds = _free_seats_of_holds  # public alias for the reconciler