"""Diagnose the Redis errors and the booth-analytics 403s seen in the benchmark.

Needs Postgres and Redis running. It does NOT need uvicorn (the app is called
in-process).

Usage:
    uv run python scripts/diagnose.py
"""

from __future__ import annotations

import asyncio
import socket
import sys
import time
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402
from httpx import ASGITransport  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.core.cache import close_redis, get_redis  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.db import session_factory  # noqa: E402
from app.main import app  # noqa: E402
from app.models.booth import Booth  # noqa: E402
from app.models.user import User  # noqa: E402
from app.models.vendor import Vendor  # noqa: E402

VENDOR_PASSWORD = "SeedPassword123!"


def tcp_time(host: str, port: int) -> str:
    start = time.perf_counter()
    try:
        socket.create_connection((host, port), timeout=3).close()
        return f"{(time.perf_counter() - start) * 1000:.0f} ms"
    except OSError as exc:
        return f"FAILED ({exc})"


async def redis_probe() -> None:
    settings = get_settings()
    parsed = urlparse(settings.redis_url)
    print("=== Redis ===")
    print(f"REDIS_URL used by the app: {settings.redis_url}")
    print(f"cache mode: {settings.cache_mode}")
    port = parsed.port or 6379
    print(f"raw TCP connect to localhost:{port}   -> {tcp_time('localhost', port)}")
    print(f"raw TCP connect to 127.0.0.1:{port}   -> {tcp_time('127.0.0.1', port)}")

    redis = get_redis()
    start = time.perf_counter()
    try:
        await redis.ping()
        print(
            f"ping through the app's client      -> OK in "
            f"{(time.perf_counter() - start) * 1000:.0f} ms"
        )
    except Exception as exc:  # noqa: BLE001
        print(f"ping through the app's client      -> FAILED: {type(exc).__name__}: {exc}")

    async def one(i: int) -> str:
        try:
            await redis.set(f"diag:{i}", b"x", ex=30)
            await redis.get(f"diag:{i}")
            return "ok"
        except Exception as exc:  # noqa: BLE001
            return f"{type(exc).__name__}: {str(exc)[:90]}"

    results = Counter(await asyncio.gather(*(one(i) for i in range(100))))
    print("100 concurrent set+get with the app's client settings:")
    for message, count in results.most_common():
        print(f"   {count:>3} x {message}")
    try:
        await redis.delete(*[f"diag:{i}" for i in range(100)])
    except Exception:  # noqa: BLE001
        pass


async def booth_probe() -> None:
    print("\n=== Booth analytics 403 ===")
    mismatches = 0
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", timeout=60
    ) as client:
        for i in range(1, 6):
            email = f"seed-vendor-{i}@example.com"
            login = await client.post(
                "/api/v1/auth/login", json={"email": email, "password": VENDOR_PASSWORD}
            )
            if login.status_code != 200:
                print(f"{email}: login failed {login.status_code} {login.text[:100]}")
                continue
            headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
            me = (await client.get("/api/v1/users/me", headers=headers)).json()
            booths = (await client.get("/api/v1/booths/me", headers=headers)).json()["items"]
            print(f"\n{email}  user_id={me['id']}  booths_from_/booths/me={len(booths)}")
            for booth in booths[:1]:
                async with session_factory() as db:
                    row = (
                        await db.execute(
                            select(User.id, User.email)
                            .join(Vendor, Vendor.user_id == User.id)
                            .join(Booth, Booth.vendor_id == Vendor.id)
                            .where(Booth.id == booth["id"])
                        )
                    ).first()
                owner = f"{row.email} ({row.id})" if row else "NOT FOUND IN DB"
                response = await client.get(
                    f"/api/v1/booths/{booth['id']}/analytics/sales", headers=headers
                )
                same = bool(row) and str(row.id) == me["id"]
                if response.status_code != 200:
                    mismatches += 1
                print(f"  booth {booth['id']}")
                print(f"    owner in DB : {owner}  (same as logged-in user: {same})")
                print(f"    analytics   : HTTP {response.status_code} {response.text[:140]}")
    print(f"\nbooth endpoint failures: {mismatches} of 5 vendors")


async def main() -> None:
    try:
        await redis_probe()
        await booth_probe()
    finally:
        await close_redis()


if __name__ == "__main__":
    asyncio.run(main())
