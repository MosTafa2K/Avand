"""Run the analytics load test at several user counts and save CSV + HTML.

Usage:
    uv run python scripts/run_load_tests.py before-cache
    uv run python scripts/run_load_tests.py cache-ttl
    uv run python scripts/run_load_tests.py cache-invalidate

Output: tests/load/results/analytics-<label>-<users>u_stats.csv (+ history, html)
"""

import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "tests" / "load" / "results"
LOCUSTFILE = ROOT / "tests" / "load" / "locustfile_analytics.py"
HOST = "http://127.0.0.1:8000"
LEVELS = (10, 50, 100)
RUN_TIME = "90s"
SPAWN_RATE = "10"
PAUSE = 15


def run(args: list[str]) -> None:
    subprocess.run(
        [
            sys.executable,
            "-m",
            "locust",
            "-f",
            str(LOCUSTFILE),
            "--headless",
            "--host",
            HOST,
            *args,
        ],
        cwd=ROOT,
        check=False,
    )


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit("usage: run_load_tests.py <label>")
    label = sys.argv[1]
    RESULTS.mkdir(parents=True, exist_ok=True)

    print("== warm-up (not recorded) ==")
    run(["-u", "10", "-r", SPAWN_RATE, "-t", "20s", "--only-summary"])
    time.sleep(PAUSE)

    for users in LEVELS:
        prefix = RESULTS / f"analytics-{label}-{users}u"
        print(f"\n== {label}: {users} users, {RUN_TIME} ==")
        run(
            [
                "-u",
                str(users),
                "-r",
                SPAWN_RATE,
                "-t",
                RUN_TIME,
                "--reset-stats",
                "--csv",
                str(prefix),
                "--html",
                f"{prefix}.html",
            ]
        )
        time.sleep(PAUSE)

    print(f"\nDone. Files are in {RESULTS}")


if __name__ == "__main__":
    main()
