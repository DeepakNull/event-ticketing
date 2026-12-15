from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.security import decode_access_token
from app.db.session import get_db
from app.models import User, UserRole

from app.core.config import get_settings
from app.core.rate_limit import check_rate

bearer = HTTPBearer(auto_error=False)


async def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: AsyncSession = Depends(get_db),
) -> User:
    if creds is None:
        raise AppError(401, "NOT_AUTHENTICATED", "Missing token")
    user_id = decode_access_token(creds.credentials)
    user = await db.get(User, user_id)
    if user is None:
        raise AppError(401, "NOT_AUTHENTICATED", "User no longer exists")
    return user


def require_organizer(user: User = Depends(get_current_user)) -> User:
    if user.role != UserRole.organizer:
        raise AppError(403, "FORBIDDEN", "Organizer account required")
    return user

async def get_optional_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: AsyncSession = Depends(get_db),
) -> User | None:
    """Like get_current_user, but anonymous visitors get None instead of a 401."""
    if creds is None:
        return None
    return await get_current_user(creds, db)

def rate_limit_user(name: str, limit: int, window_s: int = 60):
    """Per-user limiter. FastAPI caches get_current_user per request, so there's no extra DB hit."""

    async def dependency(user: User = Depends(get_current_user)):
        if get_settings().rate_limit_enabled:
            await check_rate(f"rl:{name}:{user.id}", limit, window_s)

    return dependency