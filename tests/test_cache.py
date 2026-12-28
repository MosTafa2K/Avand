"""Uses a tiny in-memory stand-in for Redis to test the invalidation race."""

from pydantic import TypeAdapter

from app.core import cache
from app.core.config import get_settings


class FakeRedis:
    def __init__(self):
        self.data = {}

    async def get(self, key):
        return self.data.get(key)

    async def incr(self, key):
        self.data[key] = str(int(self.data.get(key, 0)) + 1).encode()

    async def eval(self, script, numkeys, key, gen_key, raw, generation, ttl):
        if self.data.get(gen_key, b"0") == generation:
            self.data[key] = raw

    async def scan_iter(self, match, count):
        for key in [k for k in self.data if k.startswith(match.rstrip("*"))]:
            yield key

    async def unlink(self, *keys):
        for key in keys:
            self.data.pop(key, None)


async def test_result_computed_before_an_invalidation_is_not_stored(monkeypatch):
    fake = FakeRedis()
    monkeypatch.setattr(cache, "_redis", fake)
    monkeypatch.setattr(get_settings(), "cache_mode", "invalidate")

    async def stale_loader():
        await cache.invalidate_sales([])  # a sale lands while the query runs
        return 1

    key = "analytics:platform:test"
    await cache.cached_response(key=key, loader=stale_loader, adapter=TypeAdapter(int))
    assert key not in fake.data

    async def loader():
        return 2

    await cache.cached_response(key=key, loader=loader, adapter=TypeAdapter(int))
    assert fake.data[key] == b"2"
