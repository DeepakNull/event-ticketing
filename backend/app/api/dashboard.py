import uuid

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_organizer
from app.db.session import get_db
from app.models import User
from app.schemas.dashboard import AttendeePage, RevenueByCategoryOut, SalesByHourOut, SummaryOut
from app.services import analytics
from app.services import events as events_svc

router = APIRouter(prefix="/api/v1/organizer", tags=["dashboard"])


@router.get("/events/{event_id}/stats/summary", response_model=SummaryOut)
async def stats_summary(event_id: uuid.UUID, organizer: User = Depends(require_organizer), db: AsyncSession = Depends(get_db)):
    event = await events_svc.get_owned_event(db, event_id, organizer)  # 404 unknown event, 403 not yours
    return await analytics.summary(db, event.id)


@router.get("/events/{event_id}/stats/sales-by-hour", response_model=SalesByHourOut)
async def stats_sales_by_hour(
    event_id: uuid.UUID,
    tz: str = Query("Asia/Kolkata", max_length=64, description="hour buckets follow this timezone"),
    organizer: User = Depends(require_organizer),
    db: AsyncSession = Depends(get_db),
):
    event = await events_svc.get_owned_event(db, event_id, organizer)
    return await analytics.sales_by_hour(db, event.id, tz)


@router.get("/events/{event_id}/stats/revenue-by-category", response_model=RevenueByCategoryOut)
async def stats_revenue_by_category(event_id: uuid.UUID, organizer: User = Depends(require_organizer), db: AsyncSession = Depends(get_db)):
    event = await events_svc.get_owned_event(db, event_id, organizer)
    return await analytics.revenue_by_category(db, event.id)


@router.get("/events/{event_id}/attendees", response_model=AttendeePage)
async def attendees(
    event_id: uuid.UUID,
    q: str | None = Query(None, max_length=100),
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    organizer: User = Depends(require_organizer),
    db: AsyncSession = Depends(get_db),
):
    event = await events_svc.get_owned_event(db, event_id, organizer)
    return await analytics.attendees_page(db, event.id, q, page, page_size)


@router.get("/events/{event_id}/attendees.csv")
async def attendees_csv(
    event_id: uuid.UUID,
    q: str | None = Query(None, max_length=100),
    organizer: User = Depends(require_organizer),
    db: AsyncSession = Depends(get_db),
):
    event = await events_svc.get_owned_event(db, event_id, organizer)  # authorise BEFORE streaming starts
    eid = event.id
    return StreamingResponse(
        analytics.stream_attendees_csv(eid, q),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="attendees-{eid}.csv"'},
    )