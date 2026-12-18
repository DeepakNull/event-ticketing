import logging
import uuid

from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError

from app.core.redis import redis_client

log = logging.getLogger("app.seat_gate")

# Errors that mean "Redis is unreachable" (anything else is a bug, so we let it raise)
REDIS_DOWN = (RedisConnectionError, RedisTimeoutError)

# Atomic all-or-nothing: SET NX EX every seat key; if any fails, undo only what THIS call set.
ACQUIRE_LUA = """
local failed = {}
local acquired = {}
for _, key in ipairs(KEYS) do
    local ok = redis.call('SET', key, ARGV[1], 'NX', 'EX', ARGV[2])
    if ok then
        table.insert(acquired, key)
    else
        table.insert(failed, key)
    end
end
if #failed > 0 then
    for _, key in ipairs(acquired) do
        redis.call('DEL', key)
    end
end
return failed
"""

# Compare-and-delete: only remove a key if it still belongs to THIS hold.
RELEASE_LUA = """
for _, key in ipairs(KEYS) do
    if redis.call('GET', key) == ARGV[1] then
        redis.call('DEL', key)
    end
end
return 1
"""

# Extend: push the TTL out, but only for keys that still belong to this hold.
EXTEND_LUA = """
for _, key in ipairs(KEYS) do
    if redis.call('GET', key) == ARGV[1] then
        redis.call('EXPIRE', key, ARGV[2])
    end
end
return 1
"""

_extend = redis_client.register_script(EXTEND_LUA)


async def extend(event_id, seat_ids: list[uuid.UUID], hold_id: uuid.UUID, ttl_seconds: int) -> None:
    """Best-effort TTL extension (mirrors the extension done in Postgres). Redis is never the final word."""
    if not seat_ids:
        return
    keys = [seat_key(event_id, s) for s in seat_ids]
    try:
        await _extend(keys=keys, args=[str(hold_id), ttl_seconds])
    except REDIS_DOWN:
        log.warning("redis unavailable while extending keys for hold %s", hold_id)

_acquire = redis_client.register_script(ACQUIRE_LUA)
_release = redis_client.register_script(RELEASE_LUA)


def seat_key(event_id: uuid.UUID | str, seat_id: uuid.UUID | str) -> str:
    return f"seat_hold:{event_id}:{seat_id}"


async def acquire(event_id, seat_ids: list[uuid.UUID], hold_id: uuid.UUID, ttl_seconds: int) -> list[uuid.UUID]:
    """Try to claim every seat. Returns the seats that were already taken ([] = we got them all)."""
    keys = [seat_key(event_id, s) for s in seat_ids]
    failed = set(await _acquire(keys=keys, args=[str(hold_id), ttl_seconds]))
    return [s for s, k in zip(seat_ids, keys) if k in failed]


async def release(event_id, seat_ids: list[uuid.UUID], hold_id: uuid.UUID) -> None:
    """Best-effort cleanup. If Redis is down the TTL will remove the keys anyway."""
    if not seat_ids:
        return
    keys = [seat_key(event_id, s) for s in seat_ids]
    try:
        await _release(keys=keys, args=[str(hold_id)])
    except REDIS_DOWN:
        log.warning("redis unavailable while releasing keys for hold %s (TTL will clean up)", hold_id)