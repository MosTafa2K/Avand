"""Build the before/after-cache comparison (Markdown tables + PNG charts).

Reads tests/load/results/analytics-<scenario>-<users>u_stats.csv (+ _cache.json)
and writes COMPARISON.md and chart-*.png into the same folder.

Needs matplotlib for the charts:  uv add --dev matplotlib
"""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "tests" / "load" / "results"
SCENARIOS = [
    ("no-cache", "No cache"),
    ("ttl-60s", "Cache (TTL 60s)"),
    ("invalidate", "Cache (invalidate on order)"),
]
ENDPOINTS = [
    "GET /analytics/platform",
    "GET /analytics/top-products",
    "GET /analytics/sales-by-category",
    "GET /booths/{id}/analytics/sales",
]


def read_stats(label: str, users: int) -> dict | None:
    path = RESULTS / f"analytics-{label}-{users}u_stats.csv"
    if not path.exists():
        return None
    with open(path, newline="", encoding="utf-8") as f:
        return {row["Name"]: row for row in csv.DictReader(f)}


def read_cache(label: str, users: int) -> dict:
    path = RESULTS / f"analytics-{label}-{users}u_cache.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def num(row: dict, key: str) -> float:
    return float(row[key])


def levels_for(label: str) -> list[int]:
    found = []
    for path in RESULTS.glob(f"analytics-{label}-*u_stats.csv"):
        match = re.fullmatch(rf"analytics-{re.escape(label)}-(\d+)u_stats\.csv", path.name)
        if match:
            found.append(int(match.group(1)))
    return sorted(found)


def pct_down(before: float, after: float) -> str:
    return f"{(after / before - 1) * 100:+.0f}%" if before else "n/a"


def main() -> None:
    available = [(label, title) for label, title in SCENARIOS if levels_for(label)]
    if not available:
        print(f"No result files found in {RESULTS}")
        return
    levels = sorted({u for label, _ in available for u in levels_for(label)})
    data = {(label, u): read_stats(label, u) for label, _ in available for u in levels}

    md = ["# Analytics endpoints: load test comparison (before vs after cache)\n"]
    md.append(
        "Each run: fixed number of users, cache cleared before the run, "
        "background order every few seconds, single uvicorn worker.\n"
    )

    md.append("## Overall results\n")
    md.append(
        "| Users | Scenario | RPS | Avg (ms) | Median (ms) | p95 (ms) | p99 (ms) "
        "| Requests | Failures | Cache hit ratio |"
    )
    md.append("|---|---|---|---|---|---|---|---|---|---|")
    for u in levels:
        for label, title in available:
            rows = data.get((label, u))
            if not rows or "Aggregated" not in rows:
                continue
            a = rows["Aggregated"]
            hit = read_cache(label, u).get("hit_ratio")
            md.append(
                f"| {u} | {title} | {num(a, 'Requests/s'):.1f} | "
                f"{num(a, 'Average Response Time'):.0f} | {num(a, '50%'):.0f} | "
                f"{num(a, '95%'):.0f} | {num(a, '99%'):.0f} | "
                f"{int(num(a, 'Request Count'))} | {int(num(a, 'Failure Count'))} | "
                f"{'-' if hit is None or label == 'no-cache' else f'{hit * 100:.1f}%'} |"
            )

    baseline = "no-cache"
    if any(label == baseline for label, _ in available):
        md.append("\n## Improvement vs. no cache\n")
        md.append("| Users | Scenario | RPS | Avg response time | p95 response time |")
        md.append("|---|---|---|---|---|")
        for u in levels:
            base_rows = data.get((baseline, u))
            if not base_rows or "Aggregated" not in base_rows:
                continue
            b = base_rows["Aggregated"]
            for label, title in available:
                if label == baseline:
                    continue
                rows = data.get((label, u))
                if not rows or "Aggregated" not in rows:
                    continue
                a = rows["Aggregated"]
                md.append(
                    f"| {u} | {title} | x{num(a, 'Requests/s') / num(b, 'Requests/s'):.1f} | "
                    f"{pct_down(num(b, 'Average Response Time'), num(a, 'Average Response Time'))} | "  # noqa: E501
                    f"{pct_down(num(b, '95%'), num(a, '95%'))} |"
                )

    top = max(levels)
    md.append(f"\n## Per endpoint at {top} users (avg / p95, ms)\n")
    md.append("| Endpoint | " + " | ".join(t for _, t in available) + " |")
    md.append("|---|" + "---|" * len(available))
    for ep in ENDPOINTS:
        cells = []
        for label, _ in available:
            rows = data.get((label, top))
            r = rows.get(ep) if rows else None
            cells.append(
                f"{num(r, 'Average Response Time'):.0f} / {num(r, '95%'):.0f}" if r else "-"
            )
        md.append(f"| `{ep}` | " + " | ".join(cells) + " |")

    (RESULTS / "COMPARISON.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"Wrote {RESULTS / 'COMPARISON.md'}")

    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("matplotlib is not installed; skipped charts. Run: uv add --dev matplotlib")
        return

    def line_chart(metric: str, ylabel: str, filename: str, log: bool = False) -> None:
        fig, ax = plt.subplots(figsize=(7, 4.2))
        for label, title in available:
            xs, ys = [], []
            for u in levels:
                rows = data.get((label, u))
                if rows and "Aggregated" in rows:
                    xs.append(u)
                    ys.append(num(rows["Aggregated"], metric))
            ax.plot(xs, ys, marker="o", label=title)
        ax.set_xlabel("Concurrent users")
        ax.set_ylabel(ylabel)
        ax.set_xticks(levels)
        if log:
            ax.set_yscale("log")
        ax.grid(True, alpha=0.3)
        ax.legend()
        fig.tight_layout()
        fig.savefig(RESULTS / filename, dpi=150)
        plt.close(fig)

    line_chart("Requests/s", "Requests per second (higher is better)", "chart-rps.png")
    line_chart(
        "Average Response Time",
        "Average response time, ms (log scale)",
        "chart-avg-response.png",
        log=True,
    )
    line_chart("95%", "p95 response time, ms (log scale)", "chart-p95-response.png", log=True)

    # Per-endpoint average response time at the highest level.
    fig, ax = plt.subplots(figsize=(8, 4.5))
    width = 0.8 / len(available)
    for i, (label, title) in enumerate(available):
        rows = data.get((label, top)) or {}
        values = [num(rows[ep], "Average Response Time") if ep in rows else 0 for ep in ENDPOINTS]
        ax.bar([x + i * width for x in range(len(ENDPOINTS))], values, width, label=title)
    ax.set_xticks([x + width * (len(available) - 1) / 2 for x in range(len(ENDPOINTS))])
    ax.set_xticklabels(["platform", "top-products", "sales-by-\ncategory", "booth sales"])
    ax.set_ylabel(f"Average response time, ms (log) @ {top} users")
    ax.set_yscale("log")
    ax.legend()
    ax.grid(True, axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(RESULTS / "chart-per-endpoint.png", dpi=150)
    plt.close(fig)

    # Hit ratio for the cached scenarios.
    cached = [(label, title) for label, title in available if label != "no-cache"]
    if cached:
        fig, ax = plt.subplots(figsize=(6, 4))
        width = 0.8 / len(cached)
        for i, (label, title) in enumerate(cached):
            values = [read_cache(label, u).get("hit_ratio", 0) * 100 for u in levels]
            ax.bar([x + i * width for x in range(len(levels))], values, width, label=title)
        ax.set_xticks([x + width * (len(cached) - 1) / 2 for x in range(len(levels))])
        ax.set_xticklabels([f"{u} users" for u in levels])
        ax.set_ylabel("Cache hit ratio (%)")
        ax.set_ylim(0, 100)
        ax.legend()
        ax.grid(True, axis="y", alpha=0.3)
        fig.tight_layout()
        fig.savefig(RESULTS / "chart-hit-ratio.png", dpi=150)
        plt.close(fig)

    print(
        "Charts saved: chart-rps.png, chart-avg-response.png, chart-p95-response.png, "
        "chart-per-endpoint.png, chart-hit-ratio.png"
    )


if __name__ == "__main__":
    main()
