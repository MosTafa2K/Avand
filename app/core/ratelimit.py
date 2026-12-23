"""Fixed-window rate limiting in Redis, with an in-process fallback if Redis is down."""

import hashlib
import logging
import time

from fastapi import HTTPException, status
from redis.exceptions import RedisError

from app.core.cache import get_redis
from app.core.config import get_settings

logger = logging.getLogger(__name__)

_memory: dict[str, tuple[int, float]] = {}
_MEMORY_MAX_KEYS = 10_000

# INCR and set the expiry atomically.
_HIT = """
local n = redis.call('INCR', KEYS[1])
if n == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
return n
"""


def rate_key(scope: str, *parts: str) -> str:
    digest = hashlib.sha256("|".join(parts).encode()).hexdigest()[:32]
    return f"ratelimit:{scope}:{digest}"


def _memory_hit(key: str, window: int) -> int:
    now = time.monotonic()
    if len(_memory) >= _MEMORY_MAX_KEYS:
        for stale in [k for k, (_, end) in _memory.items() if end <= now]:
            del _memory[stale]
    count, end = _memory.get(key, (0, now + window))
    if end <= now:
        count, end = 0, now + window
    _memory[key] = (count + 1, end)
    return count + 1


async def hit(key: str, limit: int, window: int) -> None:
    """Count one attempt and raise 429 once the limit is exceeded."""
    settings = get_settings()
    if not settings.rate_limit_enabled:
        return
    count = None
    if settings.rate_limit_backend == "redis":
        try:
            count = int(await get_redis().eval(_HIT, 1, key, window))
        except (RedisError, OSError) as exc:
            logger.warning("rate limit falling back to memory: %s", exc)
    if count is None:
        count = _memory_hit(key, window)
    if count > limit:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many attempts, try again later",
            headers={"Retry-After": str(window)},
        )


async def reset(*keys: str) -> None:
    for key in keys:
        _memory.pop(key, None)
    if get_settings().rate_limit_backend == "redis":
        try:
            await get_redis().delete(*keys)
        except (RedisError, OSError) as exc:
            logger.warning("rate limit reset failed: %s", exc)


async def refund(key: str) -> None:
    """Undo one hit (a successful login must not count against a shared IP)."""
    if key in _memory:
        count, end = _memory[key]
        _memory[key] = (max(count - 1, 0), end)
    if get_settings().rate_limit_backend == "redis":
        try:
            if await get_redis().exists(key):
                await get_redis().decr(key)
        except (RedisError, OSError) as exc:
            logger.warning("rate limit refund failed: %s", exc)


def clear_memory() -> None:
    _memory.clear()
