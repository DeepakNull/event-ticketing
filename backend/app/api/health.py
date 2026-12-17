from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

import logging 
from app.core.redis import redis_client
from app.db.session import get_db

router = APIRouter()

logger = logging.getLogger("app.health")
@router.get("/health")
async def health(db: AsyncSession = Depends(get_db)):
    checks = {} 
    try:
        await db.execute(text("SELECT 1"))
        checks["postgres"] = "ok"
    except Exception:
        checks["postgres"] = "down"
    try:
        await redis_client.ping()
        checks["redis"] = "ok"
    except Exception:
        logger.exception("Redis health check failed")
        checks["redis"] = "down"
    ok = all(v=="ok" for v in checks.values())
    return JSONResponse({"status": "ok" if ok else "degraded", **checks}, status_code=200 if ok else 503)
