import uuid

from fastapi import APIRouter, Depends, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, rate_limit_user
from app.db.session import get_db
from app.models import User
from app.schemas.hold import HoldCreate, HoldOut
from app.services import holds as svc

router = APIRouter(prefix="/api/v1", tags=["holds"])


@router.post(
    "/events/{event_id}/holds",
    response_model=HoldOut,
    status_code=201,
    dependencies=[Depends(rate_limit_user("holds", 10))],
)
async def create_hold(
    event_id: uuid.UUID,
    body: HoldCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await svc.create_hold(db, user, event_id, body.seat_ids)


@router.get("/holds/{hold_id}", response_model=HoldOut)
async def get_hold(
    hold_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    hold = await svc.get_owned_hold(db, hold_id, user)
    return await svc.build_hold_view(db, hold)



@router.delete("/holds/{hold_id}", status_code=204)
async def release_hold(
    hold_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await svc.release_hold(db, hold_id, user)
    return Response(status_code=204)



@router.get("/me/holds", response_model=list[HoldOut])
async def get_my_holds(
    user: User = Depends(get_current_user), 
    db: AsyncSession = Depends(get_db),
):
    return await svc.get_user_holds(db, user)