# app/core/rate_limit.py
from fastapi import Request
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.redis import redis_client


def rate_limit(name: str, limit: int, window_s: int = 60):
    async def dependency(request: Request):
        if not get_settings().rate_limit_enabled:
            return
        key = f"rl:{name}:{request.client.host}"
        pipe = redis_client.pipeline()          # runs atomically
        pipe.set(key, 0, ex=window_s, nx=True)  # create with expiry only if missing
        pipe.incr(key)
        _, count = await pipe.execute()
        if count > limit:
            raise AppError(429, "RATE_LIMITED", "Too many attempts. Try again in a minute.")
    return dependency