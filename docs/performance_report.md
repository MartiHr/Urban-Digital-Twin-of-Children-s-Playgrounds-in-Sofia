# Performance Report

Measured: 2026-12-22 10:05 UTC with `python3 scripts/bench_api.py` against `http://localhost:8080`.
Environment: Docker Compose stack on WSL2 (Linux-5.15.167.4-microsoft-standard-WSL2-x86_64-with-glibc2.39), warm caches.

Method: each endpoint gets one warm-up request, then the stated number of timed requests; the table reports the median (min/max in parentheses). Response size is the largest body observed. Times include local HTTP, JSON serialization and, for add-scenarios, the Valhalla `/isochrone` calls.

Targets (design): UI load ≤ 5 s, KPI ≤ 10 s, scenario simulation ≤ 15 s.

| Group | Case | Runs | Median (ms) | Min / Max (ms) | Response size | Target | Result |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| REST | GET /api/health | 10 | 2 | 2 / 3 | 0 KB | — | — |
| REST | GET /api/kpi | 5 | 15 | 14 / 16 | 12 KB | 10 s | PASS |
| REST | GET /api/playgrounds/1 | 5 | 115 | 112 / 126 | 2 KB | — | — |
| OGC | GET playgrounds, page 1 (limit=1000) | 5 | 30 | 30 / 38 | 554 KB | — | — |
| OGC | GET playgrounds, page 2 (offset=1000) | 5 | 31 | 30 / 33 | 467 KB | — | — |
| OGC | GET districts (limit=100) | 5 | 31 | 29 / 42 | 507 KB | — | — |
| OGC | GET underserved-cells (limit=50000) | 3 | 1243 | 1242 / 1346 | 11758 KB | — | — |
| Scenario | POST simulate remove #1831 | 3 | 1407 | 1371 / 1664 | 29 KB | 15 s | PASS |
| Scenario | POST simulate add (Valhalla /isochrone) | 3 | 1433 | 1347 / 1515 | 31 KB | 15 s | PASS |
| Recommendations | POST recommendations (count=5) | 3 | 1004 | 763 / 1264 | 4 KB | — | — |
| UI | Initial load: HTML + assets + parallel data | 2 | 2513 | 1959 / 3068 | 14526 KB | 5 s | PASS |

## UI initial load chain

The UI serves `index.html` plus JS/CSS assets, then issues four data requests in parallel (`/api/kpi`, `districts`, `playgrounds` two pages, and `underserved-cells`). Median wall time:

- Total: 2.51 s (target ≤ 5 s, PASS)
- Run: static 0.02 s (2 assets) + parallel data 3.05 s = 3.07 s; data payloads: districts 0.19 s / 507 KB, kpi 0.10 s / 12 KB, playgrounds 0.54 s / 1021 KB, underserved 3.04 s / 11758 KB
- Run: static 0.01 s (2 assets) + parallel data 1.94 s = 1.96 s; data payloads: districts 0.21 s / 507 KB, kpi 0.12 s / 12 KB, playgrounds 0.28 s / 1021 KB, underserved 1.94 s / 11758 KB

## Notes

- `underserved-cells` (42,793 point features, ~11.7 MB GeoJSON) dominates the UI data load and the OGC page timings; the UI still loads within the 5 s target.
- The add-scenario is the slowest scenario type because the API calls Valhalla for 5/10/15-min pedestrian isochrones; remove/close are computed in SQL only.
- These numbers are local Docker measurements for the demo environment, not a production benchmark.
