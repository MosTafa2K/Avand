"""Run the whole before/after-cache benchmark with one command.

For each scenario it: starts its own uvicorn server with the right CACHE_MODE,
warms up, then for each user level clears the cache, runs Locust, and saves the
Locust CSV/HTML plus the server's cache-stats (hit ratio). At the end it builds the
comparison report (scripts/make_report.py).

Before running:
  * stop any uvicorn already running on the port
  * Redis must be up (docker compose up -d redis)
  * seed data must exist (scripts/seed_load_data.py)

Usage:
    uv run python scripts/run_benchmark.py
    uv run python scripts/run_benchmark.py --scenarios no-cache ttl-60s
    uv run python scripts/run_benchmark.py --levels 10,50 --time 60s --order-interval 0
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "tests" / "load" / "results"
LOCUSTFILE = ROOT / "tests" / "load" / "locustfile_analytics_benchmark.py"
PORT = int(os.getenv("BENCH_PORT", "8000"))
BASE = f"http://127.0.0.1:{PORT}"
API = f"{BASE}/api/v1"
ADMIN = ("admin@example.com", "AdminPassword123!")
PAUSE = 10  # seconds of rest between runs

SCENARIOS: dict[str, dict[str, str]] = {
    "no-cache": {"CACHE_MODE": "off"},
    "ttl-60s": {"CACHE_MODE": "ttl", "CACHE_TTL_SECONDS": "60"},
    "invalidate": {"CACHE_MODE": "invalidate", "CACHE_INVALIDATE_TTL_SECONDS": "0"},
}


class Server:
    def __init__(self, name: str, extra_env: dict[str, str]):
        self.name = name
        self.extra_env = extra_env
        self.log_path = RESULTS / f"server-{name}.log"
        self.proc: subprocess.Popen | None = None

    def __enter__(self):
        RESULTS.mkdir(parents=True, exist_ok=True)
        self.log = open(self.log_path, "w", encoding="utf-8")
        env = {
            **os.environ,
            "CACHE_SINGLE_FLIGHT": "true",
            "LOG_LEVEL": "WARNING",
            "DEBUG": "false",
            "PYTHONUNBUFFERED": "1",
            "PYTHONIOENCODING": "utf-8",
            **self.extra_env,
        }
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
             "--port", str(PORT), "--no-access-log"],
            cwd=ROOT, env=env, stdout=self.log, stderr=subprocess.STDOUT,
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


def admin_headers() -> dict:
    r = httpx.post(f"{API}/auth/login", json={"email": ADMIN[0], "password": ADMIN[1]}, timeout=30)
    r.raise_for_status()
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def run_locust(args: list[str], order_interval: float) -> None:
    env = {**os.environ, "LOCUST_ORDER_INTERVAL": str(order_interval)}
    subprocess.run(
        [sys.executable, "-m", "locust", "-f", str(LOCUSTFILE), "--headless",
         "--host", BASE, *args],
        cwd=ROOT, env=env, check=False,
    )


def aggregated(prefix: Path) -> dict | None:
    path = Path(f"{prefix}_stats.csv")
    if not path.exists():
        return None
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row["Name"] == "Aggregated":
                return row
    return None


def scan_log_for_errors(name: str) -> str | None:
    lines = Server(name, {}).log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    starts = [i for i, line in enumerate(lines) if "Traceback" in line]
    if not starts:
        return None
    first = starts[0]
    excerpt = "\n".join(lines[max(0, first - 3): first + 45])
    text = f"{len(starts)} traceback(s) in server log for '{name}'. First one:\n{excerpt}\n"
    (RESULTS / f"errors-{name}.txt").write_text(text, encoding="utf-8")
    return text


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenarios", nargs="+", default=list(SCENARIOS), choices=list(SCENARIOS))
    parser.add_argument("--levels", default="10,50,100", help="comma-separated user counts")
    parser.add_argument("--time", default="90s", help="duration of each level, e.g. 90s")
    parser.add_argument("--order-interval", type=float, default=5.0,
                        help="seconds between background orders (0 = none)")
    args = parser.parse_args()
    levels = [int(x) for x in args.levels.split(",")]

    try:
        if httpx.get(f"{API}/health", timeout=2).status_code == 200:
            print(f"A server is already running on port {PORT}. Stop it and run this again.")
            return 2
    except httpx.HTTPError:
        pass

    error_reports: list[str] = []
    for name in args.scenarios:
        print(f"\n################ scenario: {name} ################", flush=True)
        with Server(name, SCENARIOS[name]):
            print("-- warm-up (not recorded) --", flush=True)
            run_locust(["-u", "10", "-r", "10", "-t", "20s", "--only-summary"], 0)
            time.sleep(PAUSE)

            for users in levels:
                httpx.post(f"{API}/analytics/cache/reset", headers=admin_headers(), timeout=30)
                prefix = RESULTS / f"analytics-{name}-{users}u"
                print(f"\n-- {name}: {users} users, {args.time} "
                      f"(background order every {args.order_interval}s) --", flush=True)
                run_locust(
                    ["-u", str(users), "-r", "10", "-t", args.time, "--reset-stats",
                     "--csv", str(prefix), "--html", f"{prefix}.html"],
                    args.order_interval,
                )
                stats = httpx.get(f"{API}/analytics/cache-stats",
                                  headers=admin_headers(), timeout=30).json()
                Path(f"{prefix}_cache.json").write_text(json.dumps(stats), encoding="utf-8")
                row = aggregated(prefix)
                if row:
                    total = int(row["Request Count"])
                    failed = int(row["Failure Count"])
                    print(f">> {name} @ {users}u: rps={float(row['Requests/s']):.1f} "
                          f"avg={float(row['Average Response Time']):.0f}ms "
                          f"p95={row['95%']}ms failures={failed}/{total} "
                          f"hit_ratio={stats['hit_ratio']}", flush=True)
                    print(f"   cache-stats: {json.dumps(stats)}", flush=True)
                    if total and failed / total > 0.01:
                        print(f"   !! WARNING: {failed}/{total} requests failed, "
                              f"this run is NOT valid. See {prefix}_failures.csv", flush=True)
                time.sleep(PAUSE)

        report = scan_log_for_errors(name)
        if report:
            error_reports.append(report)

    print("\n================ building report ================")
    report = ROOT / "scripts" / "make_report.py"
    subprocess.run([sys.executable, str(report)], cwd=ROOT, check=False)

    if error_reports:
        print("\n!!!!!!!! SERVER ERRORS FOUND - send this to Claude !!!!!!!!")
        for text in error_reports:
            print(text)
    else:
        print("\nNo tracebacks in any server log.")
    return 0


if __name__ == "__main__":
    sys.exit(main())