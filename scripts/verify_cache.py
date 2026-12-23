"""Automatically verify the analytics cache in all three modes.

It starts its own uvicorn server for each mode (off / ttl / invalidate), runs the
checks, stops the server, and prints a PASS/FAIL summary. The report is saved to
tests/load/results/cache-verify-report.txt.

Before running:
  * stop any uvicorn already running on the port (default 8000)
  * Redis must be up (docker compose up -d redis)
  * seed data must exist (scripts/seed_load_data.py)

Usage:
    uv run python scripts/verify_cache.py
    uv run python scripts/verify_cache.py --redis-container avand-redis
    uv run python scripts/verify_cache.py --skip-fault     # don't stop/start Redis via docker
"""

from __future__ import annotations

import argparse
import asyncio
import os
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

import httpx
import redis

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "tests" / "load" / "results"
PORT = int(os.getenv("VERIFY_PORT", "8000"))
BASE = f"http://127.0.0.1:{PORT}"
API = f"{BASE}/api/v1"
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
TTL = 5  # short TTL used only by this script, so expiry can be tested quickly
PLATFORM_KEY = "analytics:platform:all:all"

ADMIN = ("admin@example.com", "AdminPassword123!")
VENDOR = ("seed-vendor-1@example.com", "SeedPassword123!")
CUSTOMER = ("seed-customer-1@example.com", "SeedPassword123!")

lines: list[str] = []
results: list[tuple[str, bool]] = []


def out(message: str = "") -> None:
    print(message, flush=True)
    lines.append(message)


def check(name: str, ok: bool, detail: str = "") -> bool:
    results.append((name, ok))
    out(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    return ok


# ---------------------------------------------------------------- server control
class Server:
    def __init__(self, mode: str):
        self.mode = mode
        self.log_path = RESULTS / f"verify-server-{mode}.log"
        self.proc: subprocess.Popen | None = None

    def __enter__(self):
        RESULTS.mkdir(parents=True, exist_ok=True)
        self.log = open(self.log_path, "w", encoding="utf-8")
        env = {
            **os.environ,
            "CACHE_MODE": self.mode,
            "CACHE_TTL_SECONDS": str(TTL),
            "CACHE_INVALIDATE_TTL_SECONDS": "0",
            "CACHE_SINGLE_FLIGHT": "true",
            "LOG_LEVEL": "WARNING",
            "DEBUG": "false",
            "PYTHONUNBUFFERED": "1",
            "PYTHONIOENCODING": "utf-8",
        }
        self.proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(PORT),
                "--no-access-log",
            ],
            cwd=ROOT,
            env=env,
            stdout=self.log,
            stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.time() + 45
            while time.time() < deadline:
                if self.proc.poll() is not None:
                    raise RuntimeError(f"server exited early, see {self.log_path}")
                try:
                    if httpx.get(f"{API}/ready", timeout=2).status_code == 200:
                        return self
                except httpx.HTTPError:
                    pass
                time.sleep(0.5)
            raise RuntimeError("server did not become ready in 45s")
        except Exception:
            self._stop()
            raise

    def _stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.log.close()

    def __exit__(self, *exc):
        self._stop()


def log_excerpt(mode: str, max_lines: int = 45) -> None:
    path = RESULTS / f"verify-server-{mode}.log"
    text = path.read_text(encoding="utf-8", errors="replace").splitlines()
    idx = max((i for i, line in enumerate(text) if "Traceback" in line), default=None)
    out("\n--- server log excerpt (last traceback) ---")
    if idx is None:
        out("(no traceback found; see " + str(path) + ")")
        for line in text[-15:]:
            out(line)
    else:
        for line in text[max(0, idx - 3) : idx + max_lines]:
            out(line)
    out("--- end excerpt ---")


# ---------------------------------------------------------------- http helpers
def login(c: httpx.Client, creds: tuple[str, str]) -> dict:
    r = c.post(f"{API}/auth/login", json={"email": creds[0], "password": creds[1]})
    if r.status_code != 200:
        raise RuntimeError(f"login failed for {creds[0]}: {r.status_code} {r.text[:200]}")
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def get(c: httpx.Client, path: str, headers: dict, **params):
    start = time.perf_counter()
    r = c.get(API + path, headers=headers, params=params)
    return r, (time.perf_counter() - start) * 1000


def tag(r: httpx.Response) -> str | None:
    return r.headers.get("X-Cache")


def setup(c: httpx.Client) -> dict:
    admin, vendor, customer = login(c, ADMIN), login(c, VENDOR), login(c, CUSTOMER)
    r = c.get(f"{API}/booths/me", headers=vendor)
    r.raise_for_status()
    booth_id = r.json()["items"][0]["id"]
    r = c.get(f"{API}/booths/{booth_id}/products", params={"size": 100})
    r.raise_for_status()
    product = max(r.json()["items"], key=lambda p: p["stock"])
    if product["stock"] < 20:
        raise RuntimeError("seed products are almost out of stock; rerun seed_load_data.py")
    return {
        "admin": admin,
        "vendor": vendor,
        "customer": customer,
        "booth_id": booth_id,
        "product_id": product["id"],
    }


def reset_cache(c, ctx) -> None:
    r = c.post(f"{API}/analytics/cache/reset", headers=ctx["admin"])
    assert r.status_code == 204, f"cache reset failed: {r.status_code}"


def cache_stats(c, ctx) -> dict:
    return c.get(f"{API}/analytics/cache-stats", headers=ctx["admin"]).json()


def place_order(c, ctx) -> bool:
    r = c.post(
        f"{API}/orders",
        headers=ctx["customer"],
        json={"items": [{"product_id": ctx["product_id"], "quantity": 1}]},
    )
    if r.status_code != 201:
        return False
    p = c.post(f"{API}/orders/{r.json()['id']}/pay", headers=ctx["customer"])
    if p.status_code != 200:
        return False
    done = c.post(f"{API}/payments/fake/{p.json()['reference']}/complete")
    return done.status_code == 200


def admin_get(c, ctx, name: str):
    paths = {
        "platform": ("/analytics/platform", {}),
        "top": ("/analytics/top-products", {"limit": 10}),
        "category": ("/analytics/sales-by-category", {}),
    }
    path, params = paths[name]
    return get(c, path, ctx["admin"], **params)


def booth_get(c, ctx):
    return get(c, f"/booths/{ctx['booth_id']}/analytics/sales", ctx["vendor"])


# ---------------------------------------------------------------- concurrent probe
async def probe(admin: dict, n: int) -> Counter:
    paths = [
        ("/analytics/platform", {}),
        ("/analytics/top-products", {"limit": 10}),
        ("/analytics/sales-by-category", {}),
    ]
    async with httpx.AsyncClient(
        base_url=API, headers=admin, timeout=180, limits=httpx.Limits(max_connections=n)
    ) as client:

        async def one(i: int):
            path, params = paths[i % 3]
            try:
                return (await client.get(path, params=params)).status_code
            except Exception as exc:  # noqa: BLE001
                return f"ERR:{type(exc).__name__}"

        return Counter(await asyncio.gather(*(one(i) for i in range(n))))


# ---------------------------------------------------------------- modes
def mode_off(c, ctx) -> bool:
    out("\n== mode: off ==")
    for name in ("platform", "top", "category"):
        r, ms = admin_get(c, ctx, name)
        check(
            f"off: {name} -> 200 + BYPASS",
            r.status_code == 200 and tag(r) == "BYPASS",
            f"{r.status_code} {tag(r)} {ms:.0f}ms",
        )
    r, ms = booth_get(c, ctx)
    check(
        "off: booth sales -> 200 + BYPASS",
        r.status_code == 200 and tag(r) == "BYPASS",
        f"{r.status_code} {tag(r)} {ms:.0f}ms",
    )

    out("  ... firing 200 concurrent requests to hunt for the 500 error (takes ~20s)")
    counts = asyncio.run(probe(ctx["admin"], 200))
    has_500 = counts.get(500, 0) > 0
    check("off: 200 concurrent requests, no 500s", not has_500, str(dict(counts)))
    return has_500


def mode_ttl(c, ctx, rds, container: str | None, skip_fault: bool) -> None:
    out(f"\n== mode: ttl (TTL={TTL}s) ==")
    reset_cache(c, ctx)
    r1, t1 = admin_get(c, ctx, "platform")
    r2, t2 = admin_get(c, ctx, "platform")
    check("ttl: 1st call is MISS", tag(r1) == "MISS", f"{t1:.0f}ms")
    check(
        "ttl: 2nd call is HIT and faster", tag(r2) == "HIT" and t2 < t1, f"{t2:.0f}ms vs {t1:.0f}ms"
    )
    s = cache_stats(c, ctx)
    check(
        "ttl: stats = 1 hit / 1 miss",
        s["hits"] == 1 and s["misses"] == 1,
        f"hits={s['hits']} misses={s['misses']} ratio={s['hit_ratio']}",
    )
    ttl = rds.ttl(PLATFORM_KEY)
    check("ttl: Redis key has an expiry", 0 < ttl <= TTL, f"redis TTL={ttl}s")

    reset_cache(c, ctx)
    before = admin_get(c, ctx, "platform")[0].json()["total_orders"]
    ordered = place_order(c, ctx)
    after = admin_get(c, ctx, "platform")
    check("ttl: order placed (201)", ordered)
    check(
        "ttl: stale value is served inside TTL (expected)",
        tag(after[0]) == "HIT" and after[0].json()["total_orders"] == before,
        f"before={before} after={after[0].json()['total_orders']}",
    )
    time.sleep(TTL + 1.5)
    fresh = admin_get(c, ctx, "platform")[0]
    check(
        "ttl: fresh value after expiry",
        tag(fresh) == "MISS" and fresh.json()["total_orders"] == before + 1,
        f"total_orders={fresh.json()['total_orders']}",
    )

    if skip_fault or not container:
        out("  (fault-tolerance test skipped)")
        return
    out(f"  stopping Redis container '{container}' ...")
    stop = subprocess.run(["docker", "stop", container], capture_output=True, text=True)
    if stop.returncode != 0:
        out(f"  could not stop container: {stop.stderr.strip()} (skipping)")
        return
    try:
        r, ms = admin_get(c, ctx, "platform")
        s = cache_stats(c, ctx)
        check(
            "redis down: request still succeeds",
            r.status_code == 200,
            f"{r.status_code} {tag(r)} {ms:.0f}ms",
        )
        check("redis down: errors are counted", s["errors"] > 0, f"errors={s['errors']}")
    finally:
        subprocess.run(["docker", "start", container], capture_output=True, text=True)
        for _ in range(40):
            try:
                if rds.ping():
                    break
            except redis.RedisError:
                time.sleep(0.5)
    admin_get(c, ctx, "platform")
    r, _ = admin_get(c, ctx, "platform")
    check("redis back: caching works again", tag(r) == "HIT", str(tag(r)))


def mode_invalidate(c, ctx, rds) -> None:
    out("\n== mode: invalidate (no TTL) ==")
    reset_cache(c, ctx)
    names = ("platform", "top", "category")
    first = {n: admin_get(c, ctx, n)[0] for n in names}
    booth_first, _ = booth_get(c, ctx)
    second = {n: admin_get(c, ctx, n)[0] for n in names}
    booth_second, _ = booth_get(c, ctx)
    check(
        "invalidate: all first calls are MISS",
        all(tag(r) == "MISS" for r in [*first.values(), booth_first]),
    )
    check(
        "invalidate: all second calls are HIT",
        all(tag(r) == "HIT" for r in [*second.values(), booth_second]),
    )
    ttl = rds.ttl(PLATFORM_KEY)
    check("invalidate: Redis key has NO expiry", ttl == -1, f"redis TTL={ttl}")

    total_before = second["platform"].json()["total_orders"]
    booth_before = booth_second.json()["total_orders"]
    check("invalidate: order placed (201)", place_order(c, ctx))

    after = {n: admin_get(c, ctx, n)[0] for n in names}
    booth_after, _ = booth_get(c, ctx)
    check(
        "invalidate: platform is fresh immediately",
        tag(after["platform"]) == "MISS"
        and after["platform"].json()["total_orders"] == total_before + 1,
        f"{total_before} -> {after['platform'].json()['total_orders']}",
    )
    check("invalidate: top-products cache was cleared", tag(after["top"]) == "MISS")
    check("invalidate: sales-by-category cache was cleared", tag(after["category"]) == "MISS")
    check(
        "invalidate: booth sales fresh immediately",
        tag(booth_after) == "MISS" and booth_after.json()["total_orders"] == booth_before + 1,
        f"{booth_before} -> {booth_after.json()['total_orders']}",
    )
    again = admin_get(c, ctx, "platform")[0]
    check("invalidate: cache repopulated after recompute", tag(again) == "HIT")


# ---------------------------------------------------------------- main
def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--redis-container", default="avand-redis")
    parser.add_argument("--skip-fault", action="store_true")
    args = parser.parse_args()

    try:
        if httpx.get(f"{API}/health", timeout=2).status_code == 200:
            out(f"A server is already running on port {PORT}. Stop it and run this again.")
            return 2
    except httpx.HTTPError:
        pass

    rds = redis.Redis.from_url(REDIS_URL, socket_connect_timeout=2)
    try:
        rds.ping()
    except redis.RedisError as exc:
        out(f"Cannot reach Redis at {REDIS_URL}: {exc}\nRun: docker compose up -d redis")
        return 2

    has_500 = False
    try:
        for mode in ("off", "ttl", "invalidate"):
            with Server(mode), httpx.Client(timeout=180) as c:
                ctx = setup(c)
                if mode == "off":
                    has_500 = mode_off(c, ctx)
                elif mode == "ttl":
                    mode_ttl(c, ctx, rds, args.redis_container, args.skip_fault)
                else:
                    mode_invalidate(c, ctx, rds)
            if mode == "off" and has_500:
                log_excerpt("off")
    except Exception as exc:  # noqa: BLE001
        out(f"\nABORTED: {type(exc).__name__}: {exc}")
        results.append(("script completed without errors", False))

    failed = [name for name, ok in results if not ok]
    out("\n================ SUMMARY ================")
    out(f"{len(results) - len(failed)}/{len(results)} checks passed")
    for name in failed:
        out(f"  FAILED: {name}")
    report = RESULTS / "cache-verify-report.txt"
    report.write_text("\n".join(lines), encoding="utf-8")
    out(f"\nReport saved to {report}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
