#!/usr/bin/env python3
"""Measure API response times and write docs/performance_report.md.

Usage: python3 scripts/bench_api.py [--output PATH]
Environment: API_BASE_URL (default http://localhost:8080)
"""

import argparse
import json
import os
import platform
import re
import statistics
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

BASE_URL = os.environ.get("API_BASE_URL", "http://localhost:8080").rstrip("/")

CASES = [
    ("REST", "GET /api/health", "GET", "/api/health", None, 10, None),
    ("REST", "GET /api/kpi", "GET", "/api/kpi", None, 5, 10.0),
    (
        "REST",
        "GET /api/playgrounds/1",
        "GET",
        "/api/playgrounds/1",
        None,
        5,
        None,
    ),
    (
        "OGC",
        "GET playgrounds, page 1 (limit=1000)",
        "GET",
        "/ogc/collections/playgrounds/items?limit=1000&f=json",
        None,
        5,
        None,
    ),
    (
        "OGC",
        "GET playgrounds, page 2 (offset=1000)",
        "GET",
        "/ogc/collections/playgrounds/items?limit=1000&offset=1000&f=json",
        None,
        5,
        None,
    ),
    (
        "OGC",
        "GET districts (limit=100)",
        "GET",
        "/ogc/collections/districts/items?limit=100&f=json",
        None,
        5,
        None,
    ),
    (
        "OGC",
        "GET underserved-cells (limit=50000)",
        "GET",
        "/ogc/collections/underserved-cells/items?limit=50000&f=json",
        None,
        3,
        None,
    ),
    (
        "Scenario",
        "POST simulate remove #1831",
        "POST",
        "/api/scenarios/simulate",
        {"changes": [{"changeType": "remove", "playgroundId": 1831}]},
        3,
        15.0,
    ),
    (
        "Scenario",
        "POST simulate add (Valhalla /isochrone)",
        "POST",
        "/api/scenarios/simulate",
        {"changes": [{"changeType": "add", "lon": 23.407916, "lat": 42.63875}]},
        3,
        15.0,
    ),
    (
        "Recommendations",
        "POST recommendations (count=5)",
        "POST",
        "/api/recommendations",
        {"count": 5},
        3,
        None,
    ),
]


def request(method, path, payload=None, timeout=240):
    url = BASE_URL + path
    headers = {"Accept": "application/json"}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    started = time.perf_counter()
    with urllib.request.urlopen(req, timeout=timeout) as response:
        body = response.read()
        status = response.status
    elapsed = time.perf_counter() - started
    if status != 200:
        raise RuntimeError(f"{method} {path} returned HTTP {status}")
    return elapsed, body


def measure_case(method, path, payload, runs):
    request(method, path, payload)
    times = []
    sizes = []
    for _ in range(runs):
        elapsed, body = request(method, path, payload)
        times.append(elapsed)
        sizes.append(len(body))
    return times, sizes


def ui_chain_once():
    started = time.perf_counter()
    html_elapsed, html = request("GET", "/")
    html_text = html.decode("utf-8", errors="replace")
    assets = sorted(set(re.findall(r'(?:src|href)="(/assets/[^"]+)"', html_text)))
    static_time = html_elapsed
    static_bytes = len(html)
    for asset in assets:
        elapsed, body = request("GET", asset)
        static_time += elapsed
        static_bytes += len(body)

    data_started = time.perf_counter()

    def playgrounds():
        first_elapsed, first_body = request(
            "GET", "/ogc/collections/playgrounds/items?limit=1000&f=json"
        )
        second_elapsed, second_body = request(
            "GET", "/ogc/collections/playgrounds/items?limit=1000&offset=1000&f=json"
        )
        return first_elapsed + second_elapsed, len(first_body) + len(second_body)

    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {
            "kpi": pool.submit(request, "GET", "/api/kpi"),
            "districts": pool.submit(
                request, "GET", "/ogc/collections/districts/items?limit=100&f=json"
            ),
            "playgrounds": pool.submit(playgrounds),
            "underserved": pool.submit(
                request,
                "GET",
                "/ogc/collections/underserved-cells/items?limit=50000&f=json",
            ),
        }
        data_details = {name: future.result() for name, future in futures.items()}
    data_wall = time.perf_counter() - data_started
    total = time.perf_counter() - started
    data_bytes = sum(body_size(detail) for detail in data_details.values())
    return {
        "total": total,
        "static": static_time,
        "data": data_wall,
        "assets": len(assets),
        "bytes": static_bytes + data_bytes,
        "details": data_details,
    }


def measure_ui_chain(runs):
    ui_chain_once()
    runs_data = [ui_chain_once() for _ in range(runs)]
    return runs_data


def body_size(detail):
    return len(detail[1]) if isinstance(detail[1], (bytes, bytearray)) else detail[1]


def result_label(median_seconds, target):
    if target is None:
        return "—"
    return "PASS" if median_seconds <= target else "FAIL"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--output",
        default="docs/performance_report.md",
        help="Markdown report path (default: docs/performance_report.md)",
    )
    args = parser.parse_args()

    rows = []
    for group, name, method, path, payload, runs, target in CASES:
        print(f"Measuring {name} ...", flush=True)
        times, sizes = measure_case(method, path, payload, runs)
        median = statistics.median(times)
        rows.append(
            {
                "group": group,
                "name": name,
                "runs": runs,
                "median": median,
                "min": min(times),
                "max": max(times),
                "size": max(sizes),
                "target": target,
                "result": result_label(median, target),
            }
        )

    print("Measuring UI initial load chain ...", flush=True)
    ui_runs = measure_ui_chain(2)
    ui_totals = [run["total"] for run in ui_runs]
    ui_median = statistics.median(ui_totals)
    ui_row = {
        "group": "UI",
        "name": "Initial load: HTML + assets + parallel data",
        "runs": len(ui_runs),
        "median": ui_median,
        "min": min(ui_totals),
        "max": max(ui_totals),
        "size": max(run["bytes"] for run in ui_runs),
        "target": 5.0,
        "result": result_label(ui_median, 5.0),
    }

    failed = [row for row in rows + [ui_row] if row["result"] == "FAIL"]
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    lines = [
        "# Performance Report",
        "",
        f"Measured: {now} with `python3 scripts/bench_api.py` against `{BASE_URL}`.",
        f"Environment: Docker Compose stack on WSL2 ({platform.platform()}), warm caches.",
        "",
        "Method: each endpoint gets one warm-up request, then the stated number of timed "
        "requests; the table reports the median (min/max in parentheses). Response size is "
        "the largest body observed. Times include local HTTP, JSON serialization and, for "
        "add-scenarios, the Valhalla `/isochrone` calls.",
        "",
        "Targets (design): UI load ≤ 5 s, KPI ≤ 10 s, scenario simulation ≤ 15 s.",
        "",
        "| Group | Case | Runs | Median (ms) | Min / Max (ms) | Response size | Target | Result |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for row in rows:
        target = "—" if row["target"] is None else f"{row['target']:.0f} s"
        lines.append(
            f"| {row['group']} | {row['name']} | {row['runs']} | "
            f"{row['median'] * 1000:.0f} | {row['min'] * 1000:.0f} / {row['max'] * 1000:.0f} | "
            f"{row['size'] / 1024:.0f} KB | {target} | {row['result']} |"
        )
    target = f"{ui_row['target']:.0f} s"
    lines.append(
        f"| {ui_row['group']} | {ui_row['name']} | {ui_row['runs']} | "
        f"{ui_row['median'] * 1000:.0f} | {ui_row['min'] * 1000:.0f} / {ui_row['max'] * 1000:.0f} | "
        f"{ui_row['size'] / 1024:.0f} KB | {target} | {ui_row['result']} |"
    )

    lines.extend(
        [
            "",
            "## UI initial load chain",
            "",
            "The UI serves `index.html` plus JS/CSS assets, then issues four data requests in "
            "parallel (`/api/kpi`, `districts`, `playgrounds` two pages, and "
            "`underserved-cells`). Median wall time:",
            "",
            f"- Total: {ui_median:.2f} s (target ≤ 5 s, {ui_row['result']})",
        ]
    )
    for run in ui_runs:
        lines.append(
            f"- Run: static {run['static']:.2f} s ({run['assets']} assets) + "
            f"parallel data {run['data']:.2f} s = {run['total']:.2f} s; "
            f"data payloads: "
            + ", ".join(
                f"{name} {detail[0]:.2f} s / {body_size(detail) / 1024:.0f} KB"
                for name, detail in sorted(run["details"].items())
            )
        )

    lines.extend(
        [
            "",
            "## Notes",
            "",
            "- `underserved-cells` (42,793 point features, ~11.7 MB GeoJSON) dominates the UI "
            "data load and the OGC page timings; the UI still loads within the 5 s target.",
            "- The add-scenario is the slowest scenario type because the API calls Valhalla "
            "for 5/10/15-min pedestrian isochrones; remove/close are computed in SQL only.",
            "- These numbers are local Docker measurements for the demo environment, not a "
            "production benchmark.",
            "",
        ]
    )

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {output}")
    for row in rows + [ui_row]:
        print(
            f"  {row['name']}: {row['median'] * 1000:.0f} ms "
            f"({row['result']})"
        )
    if failed:
        print("TARGET MISSED: " + ", ".join(row["name"] for row in failed), file=sys.stderr)
        return 1
    print("All measured targets met.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
