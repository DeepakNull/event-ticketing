import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_optional_user, require_organizer
from app.db.session import get_db
from app.models import User
from app.schemas.event import EventCreate, EventDetail, EventPage, EventSummary, EventUpdate, SeatOut
from app.services import events as svc

router = APIRouter(prefix="/api/v1", tags=["events"])


# ---------- organizer ----------
@router.post("/events", response_model=EventDetail, status_code=201)
async def create_event(
    body: EventCreate,
    organizer: User = Depends(require_organizer),
    db: AsyncSession = Depends(get_db),
):
    event = await svc.create_event(db, organizer, body)
    return await svc.event_detail(db, event)


@router.patch("/events/{event_id}", response_model=EventDetail)
async def update_event(
    event_id: uuid.UUID,
    body: EventUpdate,
    organizer: User = Depends(require_organizer),
    db: AsyncSession = Depends(get_db),
):
    event = await svc.get_owned_event(db, event_id, organizer)
    await svc.update_event(db, event, body)
    return await svc.event_detail(db, event)


@router.post("/events/{event_id}/publish", response_model=EventDetail)
async def publish_event(
    event_id: uuid.UUID,
    organizer: User = Depends(require_organizer),
    db: AsyncSession = Depends(get_db),
):
    event = await svc.get_owned_event(db, event_id, organizer)
    await svc.publish_event(db, event)
    return await svc.event_detail(db, event)


@router.post("/events/{event_id}/unpublish", response_model=EventDetail)
async def unpublish_event(
    event_id: uuid.UUID,
    organizer: User = Depends(require_organizer),
    db: AsyncSession = Depends(get_db),
):
    event = await svc.get_owned_event(db, event_id, organizer)
    await svc.unpublish_event(db, event)
    return await svc.event_detail(db, event)


@router.get("/me/events", response_model=list[EventSummary])
async def my_events(organizer: User = Depends(require_organizer), db: AsyncSession = Depends(get_db)):
    return await svc.list_my_events(db, organizer)


# ---------- public ----------
@router.get("/events", response_model=EventPage)
async def list_events(
    q: str | None = Query(None, max_length=100),
    page: int = Query(1, ge=1),
    page_size: int = Query(12, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
):
    items, total = await svc.list_public_events(db, q, page, page_size)
    return EventPage(items=items, page=page, page_size=page_size, total=total)


@router.get("/events/{event_id}", response_model=EventDetail)
async def get_event(
    event_id: uuid.UUID,
    viewer: User | None = Depends(get_optional_user),
    db: AsyncSession = Depends(get_db),
):
    event = await svc.get_visible_event(db, event_id, viewer)
    return await svc.event_detail(db, event)


@router.get("/events/{event_id}/seats", response_model=list[SeatOut])
async def get_seats(
    event_id: uuid.UUID,
    viewer: User | None = Depends(get_optional_user),
    db: AsyncSession = Depends(get_db),
):
    event = await svc.get_visible_event(db, event_id, viewer)
    return await svc.list_seats(db, event.id)