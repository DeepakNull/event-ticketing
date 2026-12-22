import uuid

from fastapi import APIRouter, Depends, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, rate_limit_user, require_organizer
from app.db.session import get_db
from app.models import User
from app.schemas.ticket import CheckInIn, CheckInOut, CheckInStats, EventTickets, TicketWithEvent
from app.services import tickets as svc

router = APIRouter(prefix="/api/v1", tags=["tickets"])

CHECKIN_PER_MINUTE = 60  


@router.get("/me/tickets", response_model=list[EventTickets])
async def my_tickets(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await svc.list_my_tickets(db, user)


@router.get("/tickets/{ticket_id}", response_model=TicketWithEvent)
async def get_ticket(
    ticket_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await svc.get_my_ticket(db, user, ticket_id)


@router.post(
    "/events/{event_id}/check-in",
    response_model=CheckInOut,
    dependencies=[Depends(rate_limit_user("checkin", CHECKIN_PER_MINUTE))],
)
async def check_in(
    event_id: uuid.UUID,
    body: CheckInIn,
    response: Response,
    organizer: User = Depends(require_organizer),
    db: AsyncSession = Depends(get_db),
):
    result, status_code = await svc.check_in(db, organizer, event_id, body)
    response.status_code = status_code  # same body shape for every outcome, status code says how it went
    return result


@router.get("/events/{event_id}/check-in/stats", response_model=CheckInStats)
async def check_in_stats(
    event_id: uuid.UUID,
    organizer: User = Depends(require_organizer),
    db: AsyncSession = Depends(get_db),
):
    return await svc.check_in_stats(db, organizer, event_id)