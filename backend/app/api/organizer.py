from fastapi import APIRouter, Depends

from app.api.deps import require_organizer
from app.models import User

router = APIRouter(prefix="/api/v1/organizer", tags=["organizer"])


@router.get("/ping")
async def ping(user: User = Depends(require_organizer)):
    return {"ok": True, "organizer": user.name}