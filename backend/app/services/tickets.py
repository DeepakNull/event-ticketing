import logging
import uuid

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import qr
from app.core.errors import AppError
from app.models import Category, Event, Seat, Ticket, TicketStatus, User
from app.schemas.order import EventBrief
from app.schemas.ticket import (
    CheckInIn, CheckInOut, CheckInStats, CheckInTicket, EventTickets, TicketDetail, TicketWithEvent,
)
from app.services import events as events_svc
from app.services.holds import db_now

log = logging.getLogger("app.tickets")

SEAT_SORT = (func.length(Seat.row_label), Seat.row_label, Seat.seat_number)  # A..Z before AA..AZ
RESULT_STATUS = {"VALID": 200, "ALREADY_USED": 409, "REFUNDED": 409, "WRONG_EVENT": 409, "INVALID_TOKEN": 400}


# ============================================================ my tickets
def _ticket_select():
    return (
        select(Ticket, Event, Category.name.label("category_name"), Seat.row_label, Seat.seat_number)
        .join(Event, Event.id == Ticket.event_id)
        .join(Seat, Seat.id == Ticket.seat_id)
        .join(Category, Category.id == Seat.category_id)
    )


def _brief(e: Event) -> EventBrief:
    return EventBrief(id=e.id, title=e.title, venue=e.venue, starts_at=e.starts_at)


def _detail(t: Ticket, category_name: str, row_label: str, seat_number: int) -> TicketDetail:
    return TicketDetail(
        id=t.id, order_id=t.order_id, event_id=t.event_id, code=t.code, status=t.status,
        seat_id=t.seat_id, seat_label=f"{row_label}{seat_number}", row_label=row_label,
        seat_number=seat_number, category_name=category_name,
        qr_token=qr.make_qr_token(t.id, t.event_id), 
        issued_at=t.created_at, used_at=t.used_at,
    )


async def list_my_tickets(db: AsyncSession, user: User) -> list[EventTickets]:
    rows = (
        await db.execute(
            _ticket_select().where(Ticket.user_id == user.id)
            .order_by(Event.starts_at, Event.id, Category.sort_order, *SEAT_SORT)
        )
    ).all()
    groups: dict[uuid.UUID, EventTickets] = {}
    for ticket, event, category_name, row_label, seat_number in rows:
        group = groups.get(event.id)
        if group is None:
            group = groups[event.id] = EventTickets(event=_brief(event), tickets=[])
        group.tickets.append(_detail(ticket, category_name, row_label, seat_number))

    now = await db_now(db)
    ordered = list(groups.values()) 
    upcoming = [g for g in ordered if g.event.starts_at >= now]
    past = [g for g in ordered if g.event.starts_at < now][::-1]  # most recent first
    return upcoming + past


async def get_my_ticket(db: AsyncSession, user: User, ticket_id: uuid.UUID) -> TicketWithEvent:
    row = (await db.execute(_ticket_select().where(Ticket.id == ticket_id))).first()
    if row is None:
        raise AppError(404, "TICKET_NOT_FOUND", "Ticket not found")
    ticket, event, category_name, row_label, seat_number = row
    if ticket.user_id != user.id:
        raise AppError(403, "FORBIDDEN", "This ticket isn't yours")
    return TicketWithEvent(**_detail(ticket, category_name, row_label, seat_number).model_dump(), event=_brief(event))


# ============================================================ check-in
def _result(result: str, message: str, card: CheckInTicket | None = None, used_at=None) -> tuple[CheckInOut, int]:
    return CheckInOut(result=result, message=message, ticket=card, used_at=used_at), RESULT_STATUS[result]


async def _load_ticket(db: AsyncSession, *, ticket_id: uuid.UUID | None = None, code: str | None = None) -> Ticket | None:
    stmt = select(Ticket).execution_options(populate_existing=True)  # always the freshest committed row
    stmt = stmt.where(Ticket.id == ticket_id) if ticket_id is not None else stmt.where(Ticket.code == code)
    return await db.scalar(stmt)


async def _card(db: AsyncSession, ticket_id: uuid.UUID) -> CheckInTicket:
    r = (
        await db.execute(
            select(
                Ticket.id, Ticket.code, Seat.row_label, Seat.seat_number,
                Category.name.label("category_name"), User.name.label("attendee_name"),
            )
            .join(Seat, Seat.id == Ticket.seat_id)
            .join(Category, Category.id == Seat.category_id)
            .join(User, User.id == Ticket.user_id)
            .where(Ticket.id == ticket_id)
        )
    ).one()
    return CheckInTicket(
        id=r.id, code=r.code, seat_label=f"{r.row_label}{r.seat_number}",
        category_name=r.category_name, attendee_name=r.attendee_name,
    )


async def check_in(db: AsyncSession, organizer: User, event_id: uuid.UUID, body: CheckInIn) -> tuple[CheckInOut, int]:
    event = await events_svc.get_owned_event(db, event_id, organizer)  # 404 unknown event, 403 not yours
    event_pk, organizer_id = event.id, organizer.id

    # ---- 1. which ticket is this? ----
    if body.token:
        parsed = qr.split_qr_token(body.token)
        if parsed is None:
            return _result("INVALID_TOKEN", "That QR code isn't a valid ticket")
        ticket_id, signature = parsed
        ticket = await _load_ticket(db, ticket_id=ticket_id)
        
        if ticket is None or not qr.signature_matches(ticket.id, ticket.event_id, signature):
            return _result("INVALID_TOKEN", "That QR code isn't a valid ticket")
    else:
        code = qr.normalize_ticket_code(body.ticket_code)
        ticket = await _load_ticket(db, code=code) if code else None
        if ticket is None:
            return _result("INVALID_TOKEN", "Ticket code not recognised")

    # ---- 2. is it for THIS event? (no ticket details: it's another event's attendee) ----
    if ticket.event_id != event_pk:
        return _result("WRONG_EVENT", "This ticket is for a different event")

    # ---- 3. cheap early answers (the UPDATE below is still the real arbiter) ----
    if ticket.status == TicketStatus.refunded.value:
        return _result("REFUNDED", "This ticket was refunded", await _card(db, ticket.id))
    if ticket.status == TicketStatus.used.value:
        return _result("ALREADY_USED", "This ticket was already used", await _card(db, ticket.id), ticket.used_at)

    # ---- 4. THE atomic claim: only one caller can ever flip valid -> used ----
    claimed = (
        await db.execute(
            update(Ticket)
            .where(Ticket.id == ticket.id, Ticket.event_id == event_pk, Ticket.status == TicketStatus.valid.value)
            .values(status=TicketStatus.used.value, used_at=func.now(), checked_in_by=organizer_id)
            .returning(Ticket.used_at)
            .execution_options(synchronize_session=False)
        )
    ).first()
    await db.commit()  # commit at once: this is what releases the row lock for the scans queued behind us

    if claimed is not None:
        return _result("VALID", "Welcome in", await _card(db, ticket.id), claimed.used_at)

    # ---- 5. we lost the race (or the ticket changed between our read and our write): re-read and explain ----
    fresh = await _load_ticket(db, ticket_id=ticket.id)
    if fresh is not None and fresh.status == TicketStatus.used.value:
        return _result("ALREADY_USED", "This ticket was already used", await _card(db, fresh.id), fresh.used_at)
    if fresh is not None and fresh.status == TicketStatus.refunded.value:
        return _result("REFUNDED", "This ticket was refunded", await _card(db, fresh.id))
    return _result("INVALID_TOKEN", "Couldn't check this ticket in. Please scan again")


async def check_in_stats(db: AsyncSession, organizer: User, event_id: uuid.UUID) -> CheckInStats:
    event = await events_svc.get_owned_event(db, event_id, organizer)
    row = (
        await db.execute(
            select(
                func.count().filter(Ticket.status.in_((TicketStatus.valid.value, TicketStatus.used.value))).label("sold"),
                func.count().filter(Ticket.status == TicketStatus.used.value).label("checked_in"),
                func.count().filter(Ticket.status == TicketStatus.valid.value).label("remaining"),
                func.count().filter(Ticket.status == TicketStatus.refunded.value).label("refunded"),
            ).where(Ticket.event_id == event.id)
        )
    ).one()
    return CheckInStats(
        event_id=event.id, sold=row.sold, checked_in=row.checked_in, remaining=row.remaining, refunded=row.refunded
    )