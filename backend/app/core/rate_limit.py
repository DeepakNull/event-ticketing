import logging

from fastapi import Request

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.redis import redis_client
from app.services.seat_gate import REDIS_DOWN

log = logging.getLogger("app.rate_limit")


async def check_rate(key: str, limit: int, window_s: int) -> None:
    """Fixed-window counter in Redis. Fails open if Redis is down."""
    try:
        pipe = redis_client.pipeline()  # MULTI/EXEC: both commands run atomically
        pipe.set(key, 0, ex=window_s, nx=True)
        pipe.incr(key)
        _, count = await pipe.execute()
    except REDIS_DOWN:
        log.warning("redis unavailable, skipping rate limit for %s", key)
        return
    if count > limit:
        raise AppError(429, "RATE_LIMITED", "Too many requests. Try again in a minute.")


def rate_limit(name: str, limit: int, window_s: int = 60):
    """Per-IP limiter (login, register)."""

    async def dependency(request: Request):
        if not get_settings().rate_limit_enabled:
            return
        await check_rate(f"rl:{name}:{request.client.host}", limit, window_s)

    return dependency