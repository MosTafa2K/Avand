"""Redis cache for the analytics endpoints (Cache-Aside).

Modes (CACHE_MODE): off | ttl | invalidate. See cached_response().
Cache errors never break a request: on any Redis failure we fall back to the DB.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from typing import Any
from weakref import WeakValueDictionary

from fastapi import Response
from pydantic import TypeAdapter
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)

_redis: Redis | None = None
# One lock per key: only one request recomputes a missing key, the rest wait
# (prevents a cache stampede inside one worker; across workers you'd need a Redis lock).
# Weak references: a lock disappears once nobody is using it, so keys do not pile up.
_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()

# Bumped on every invalidation. A result computed before the bump must not be stored.
GENERATION_KEY = "cachegen:analytics"
_SET_IF_UNCHANGED = """
if (redis.call('GET', KEYS[2]) or '0') ~= ARGV[2] then return 0 end
if tonumber(ARGV[3]) > 0 then
  redis.call('SET', KEYS[1], ARGV[1], 'EX', ARGV[3])
else
  redis.call('SET', KEYS[1], ARGV[1])
end
return 1
"""


def _lock_for(key: str) -> asyncio.Lock:
    lock = _locks.get(key)
    if lock is None:
        lock = _locks[key] = asyncio.Lock()
    return lock


@dataclass
class _Stats:
    hits: int = 0
    coalesced: int = 0  # waited for another request's recomputation, then read from cache
    misses: int = 0
    errors: int = 0


_stats = _Stats()


def get_redis() -> Redis:
    global _redis
    if _redis is None:
        _redis = Redis.from_url(
            get_settings().redis_url,
            socket_connect_timeout=0.3,
            socket_timeout=1.0,
            max_connections=200,
        )
    return _redis


async def close_redis() -> None:
    global _redis
    if _redis is not None:
        await _redis.aclose()
        _redis = None


def analytics_key(kind: str, *parts: object) -> str:
    return ":".join(["analytics", kind, *("all" if p is None else str(p) for p in parts)])


def _respond(raw: bytes, tag: str) -> Response:
    return Response(content=raw, media_type="application/json", headers={"X-Cache": tag})


async def _safe_get(key: str) -> bytes | None:
    try:
        return await get_redis().get(key)
    except (RedisError, OSError) as exc:
        _stats.errors += 1
        logger.warning("cache get failed: %s", exc)
        return None


async def _compute(loader: Callable[[], Awaitable[Any]], adapter: TypeAdapter) -> bytes:
    return adapter.dump_json(adapter.validate_python(await loader()))


async def _miss(
    key: str, loader: Callable[[], Awaitable[Any]], adapter: TypeAdapter, settings: Settings
) -> Response:
    generation = await _safe_get(GENERATION_KEY) or b"0"
    raw = await _compute(loader, adapter)
    _stats.misses += 1
    ttl = (
        settings.cache_ttl_seconds
        if settings.cache_mode == "ttl"
        else settings.cache_invalidate_ttl_seconds
    )
    try:
        if settings.cache_mode == "ttl":
            await get_redis().set(key, raw, ex=ttl)
        else:
            await get_redis().eval(
                _SET_IF_UNCHANGED, 2, key, GENERATION_KEY, raw, generation, ttl
            )
    except (RedisError, OSError) as exc:
        _stats.errors += 1
        logger.warning("cache set failed: %s", exc)
    return _respond(raw, "MISS")


async def cached_response(
    *, key: str, loader: Callable[[], Awaitable[Any]], adapter: TypeAdapter
) -> Response:
    """Cache-Aside: try Redis, on a miss run `loader` (the DB query) and store the JSON."""
    settings = get_settings()
    if settings.cache_mode == "off":
        return _respond(await _compute(loader, adapter), "BYPASS")

    raw = await _safe_get(key)
    if raw is not None:
        _stats.hits += 1
        return _respond(raw, "HIT")

    if not settings.cache_single_flight:
        return await _miss(key, loader, adapter, settings)

    async with _lock_for(key):
        raw = await _safe_get(key)  # another request may have filled it while we waited
        if raw is not None:
            _stats.coalesced += 1
            return _respond(raw, "HIT")
        return await _miss(key, loader, adapter, settings)


async def _delete_by_patterns(patterns: Iterable[str]) -> None:
    try:
        redis = get_redis()
        for pattern in patterns:
            batch: list[bytes] = []
            async for key in redis.scan_iter(match=pattern, count=500):
                batch.append(key)
                if len(batch) >= 500:
                    await redis.unlink(*batch)
                    batch = []
            if batch:
                await redis.unlink(*batch)
    except (RedisError, OSError) as exc:
        _stats.errors += 1
        logger.warning("cache invalidation failed: %s", exc)


async def _bump_generation() -> None:
    try:
        await get_redis().incr(GENERATION_KEY)
    except (RedisError, OSError) as exc:
        _stats.errors += 1
        logger.warning("cache invalidation failed: %s", exc)


async def invalidate_sales(booth_ids: Iterable[object]) -> None:
    """Call after a sale is committed or reverted. Only acts in 'invalidate' mode."""
    if get_settings().cache_mode != "invalidate":
        return
    await _bump_generation()
    await _delete_by_patterns(
        [
            "analytics:platform:*",
            "analytics:top:*",
            "analytics:category:*",
            *(f"analytics:booth:{booth_id}:*" for booth_id in booth_ids),
        ]
    )


async def invalidate_catalog_changes() -> None:
    """Product name/category changes alter top-products and sales-by-category."""
    if get_settings().cache_mode != "invalidate":
        return
    await _bump_generation()
    await _delete_by_patterns(["analytics:top:*", "analytics:category:*"])


async def flush_analytics_cache() -> None:
    """Used between load-test runs to start from a cold cache (any mode)."""
    await _delete_by_patterns(["analytics:*"])


def reset_cache_stats() -> None:
    global _stats
    _stats = _Stats()


def cache_snapshot() -> dict:
    settings = get_settings()
    served = _stats.hits + _stats.coalesced
    total = served + _stats.misses
    return {
        "mode": settings.cache_mode,
        "ttl_seconds": (
            settings.cache_ttl_seconds
            if settings.cache_mode == "ttl"
            else (settings.cache_invalidate_ttl_seconds or None)
        ),
        "single_flight": settings.cache_single_flight,
        "hits": _stats.hits,
        "coalesced": _stats.coalesced,
        "misses": _stats.misses,
        "errors": _stats.errors,
        "requests": total,
        "hit_ratio": round(served / total, 4) if total else 0.0,
    }
