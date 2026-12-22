import uuid
from datetime import datetime, timezone

from sqlalchemy import String, and_, case, delete, exists, func, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models import Category, Event, EventStatus, Order, Seat, SeatStatus, User
from app.schemas.event import (
    CategoryIn, CategoryOut, EventBase, EventCreate, EventDetail,
    EventSummary, EventUpdate, SeatOut,
)

EXPIRED_HOLD = and_(Seat.status == SeatStatus.held.value, Seat.held_until < func.now())
IS_AVAILABLE = or_(Seat.status == SeatStatus.available.value, EXPIRED_HOLD)
IS_HELD = and_(
    Seat.status == SeatStatus.held.value,
    or_(Seat.held_until.is_(None), Seat.held_until >= func.now()),
)
IS_SOLD = Seat.status == SeatStatus.sold.value


# ---------------------------------------------------------------- creating
def row_label(index: int) -> str:
    """0 -> A, 25 -> Z, 26 -> AA, 27 -> AB ... (spreadsheet style)"""
    label, n = "", index + 1
    while n > 0:
        n, rem = divmod(n - 1, 26)
        label = chr(65 + rem) + label
    return label


async def add_categories_and_seats(db: AsyncSession, event_id: uuid.UUID, categories: list[CategoryIn]) -> int:
    """Insert categories, then one Seat row per seat. Doesn't commit: the caller owns the transaction."""
    created: list[tuple[Category, CategoryIn, int]] = []
    next_row = 0  # row letters keep counting across categories: VIP A-E, General F-O...
    for position, cat in enumerate(categories):
        category = Category(
            event_id=event_id, name=cat.name, price_paise=cat.price_paise,
            rows=cat.rows, seats_per_row=cat.seats_per_row, sort_order=position,
        )
        db.add(category)
        created.append((category, cat, next_row))
        next_row += cat.rows
    await db.flush()  # INSERT the categories now so category.id exists

    seats = [
        Seat(event_id=event_id, category_id=category.id, row_label=row_label(first_row + r), seat_number=n)
        for category, cat, first_row in created
        for r in range(cat.rows)
        for n in range(1, cat.seats_per_row + 1)
    ]
    db.add_all(seats)
    await db.flush()
    return len(seats)


async def create_event(db: AsyncSession, organizer: User, data: EventCreate) -> Event:
    event = Event(
        organizer_id=organizer.id, title=data.title, description=data.description,
        venue=data.venue, banner_url=data.banner_url, starts_at=data.starts_at,
    ) 
    db.add(event)
    await db.flush()  # INSERT now so event.id exists (still uncommitted)
    await add_categories_and_seats(db, event.id, data.categories)
    await db.commit()  # event + categories + seats become permanent together, or not at all
    await db.refresh(event) 
    return event



# ---------------------------------------------------------------- loading
async def get_owned_event(db: AsyncSession, event_id: uuid.UUID, user: User) -> Event:
    event = await db.get(Event, event_id)
    if event is None:
        raise AppError(404, "EVENT_NOT_FOUND", "Event not found")
    if event.organizer_id != user.id:
        raise AppError(403, "FORBIDDEN", "You don't own this event")
    return event


async def get_visible_event(db: AsyncSession, event_id: uuid.UUID, viewer: User | None) -> Event:
    """Published events are public. Drafts are visible only to their owner (everyone else gets a 404)."""
    event = await db.get(Event, event_id)
    is_owner = event is not None and viewer is not None and viewer.id == event.organizer_id
    if event is None or (event.status != EventStatus.published.value and not is_owner):
        raise AppError(404, "EVENT_NOT_FOUND", "Event not found")
    return event


# ---------------------------------------------------------------- updating
async def ensure_layout_unlocked(db: AsyncSession, event_id: uuid.UUID) -> None:
    # FOR UPDATE locks the seat rows until we commit, so nobody can grab a seat
    statuses = (
        await db.execute(select(Seat.status).where(Seat.event_id == event_id).with_for_update())
    ).scalars().all()
    has_orders = await db.scalar(select(exists().where(Order.event_id == event_id)))
    if has_orders or any(s != SeatStatus.available.value for s in statuses):
        raise AppError(409, "LAYOUT_LOCKED", "Seating layout can't change once seats are held or sold")


async def update_event(db: AsyncSession, event: Event, data: EventUpdate) -> Event:
    sent = data.model_fields_set
    for field in ("title", "description", "venue", "starts_at", "banner_url"):
        if field in sent:
            setattr(event, field, getattr(data, field))

    if "categories" in sent and data.categories is not None:
        await ensure_layout_unlocked(db, event.id)
        await db.execute(delete(Seat).where(Seat.event_id == event.id))      # seats first: they point at categories
        await db.execute(delete(Category).where(Category.event_id == event.id))
        await add_categories_and_seats(db, event.id, data.categories)

    await db.commit()
    await db.refresh(event)
    return event


async def publish_event(db: AsyncSession, event: Event) -> Event:
    if event.status == EventStatus.published.value:
        return event  # publishing twice is harmless
    if event.starts_at <= datetime.now(timezone.utc):
        raise AppError(409, "EVENT_IN_PAST", "Can't publish an event that has already started")
    event.status = EventStatus.published.value
    await db.commit()
    return event


async def unpublish_event(db: AsyncSession, event: Event) -> Event:
    sold = await db.scalar(
        select(func.count()).select_from(Seat).where(Seat.event_id == event.id, IS_SOLD)
    )
    if sold:
        raise AppError(409, "SEATS_SOLD", "Can't unpublish: tickets have already been sold")
    event.status = EventStatus.draft.value
    await db.commit()
    return event


# ---------------------------------------------------------------- reading
async def event_detail(db: AsyncSession, event: Event) -> EventDetail:
    # ONE query: join categories to seats, group by category, count each state with FILTER
    rows = (
        await db.execute(
            select(
                Category.id, Category.name, Category.price_paise, Category.rows, Category.seats_per_row,
                func.count(Seat.id).label("total"),
                func.count(Seat.id).filter(IS_AVAILABLE).label("available"),
                func.count(Seat.id).filter(IS_HELD).label("held"),
                func.count(Seat.id).filter(IS_SOLD).label("sold"),
            )
            .select_from(Category)
            .outerjoin(Seat, Seat.category_id == Category.id)
            .where(Category.event_id == event.id)
            .group_by(Category.id)
            .order_by(Category.sort_order)
        )
    ).mappings().all()
    categories = [CategoryOut(**r) for r in rows]
    return EventDetail(
        **EventBase.model_validate(event).model_dump(),
        categories=categories,
        total_seats=sum(c.total for c in categories),
        available_seats=sum(c.available for c in categories),
    )


async def with_stats(db: AsyncSession, events: list[Event]) -> list[EventSummary]:
    """Attach 'price from' and seat counts to a page of events using 2 queries total (not 1 per event)."""
    if not events:
        return []
    ids = [e.id for e in events]
    seat_rows = await db.execute(
        select(
            Seat.event_id,
            func.count(Seat.id).label("total"),
            func.count(Seat.id).filter(IS_AVAILABLE).label("available"),
        ).where(Seat.event_id.in_(ids)).group_by(Seat.event_id)
    )
    seat_map = {r.event_id: (r.total, r.available) for r in seat_rows}
    price_rows = await db.execute(
        select(Category.event_id, func.min(Category.price_paise).label("price_from"))
        .where(Category.event_id.in_(ids)).group_by(Category.event_id)
    )
    price_map = {r.event_id: r.price_from for r in price_rows}
    return [
        EventSummary(
            **EventBase.model_validate(e).model_dump(),
            price_from_paise=price_map.get(e.id),
            total_seats=seat_map.get(e.id, (0, 0))[0],
            available_seats=seat_map.get(e.id, (0, 0))[1],
        )
        for e in events
    ]


def _like_pattern(q: str) -> str:
    # escape % and _ so a search for "100%" isn't treated as a wildcard
    escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


async def list_public_events(db: AsyncSession, q: str | None, page: int, page_size: int):
    conditions = [Event.status == EventStatus.published.value, Event.starts_at > func.now()]
    if q and q.strip():
        pattern = _like_pattern(q.strip())
        conditions.append(or_(Event.title.ilike(pattern, escape="\\"), Event.venue.ilike(pattern, escape="\\")))
    total = await db.scalar(select(func.count()).select_from(Event).where(*conditions))
    events = (
        await db.scalars(
            select(Event).where(*conditions)
            .order_by(Event.starts_at, Event.id)  # id breaks ties so pages never overlap
            .limit(page_size).offset((page - 1) * page_size)
        )
    ).all()
    return await with_stats(db, list(events)), total


async def list_my_events(db: AsyncSession, organizer: User) -> list[EventSummary]:
    events = (
        await db.scalars(
            select(Event).where(Event.organizer_id == organizer.id).order_by(Event.created_at.desc(), Event.id)
        )
    ).all()
    return await with_stats(db, list(events))


async def list_seats(db: AsyncSession, event_id: uuid.UUID) -> list[SeatOut]:
    effective_status = case(
        (EXPIRED_HOLD, literal(SeatStatus.available.value, String)),
        else_=Seat.status,
    ).label("status")
    stmt = (
        select(Seat.id, Seat.category_id, Seat.row_label, Seat.seat_number, effective_status)
        .join(Category, Category.id == Seat.category_id)
        .where(Seat.event_id == event_id)
        # length first so A..Z sort before AA..AZ
        .order_by(Category.sort_order, func.length(Seat.row_label), Seat.row_label, Seat.seat_number)
    )
    return [SeatOut(**row) for row in (await db.execute(stmt)).mappings()]