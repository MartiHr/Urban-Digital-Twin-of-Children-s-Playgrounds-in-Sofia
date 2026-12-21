# Development Status

> Single place for the current state of the project. Any agent or developer should read this first to know what is done, what is in progress, and what to do next.
>
> **Update rule:** update this file whenever a task starts/finishes or a stage changes state; keep the "Done", "In progress", "Next", and "Known issues" sections accurate. Last update: 2026-12-21.

## Current snapshot

- **Stage:** Stage 2 (baseline ETL) complete; Stage 1 complete; Stage 3 (API + frontend) not started.
- **Live DB state:** populated baseline (run `docker compose run --rm etl python -m etl.pipeline verify` → OK).
- **Latest commit:** `5656659` — "Implement Stage 2 baseline ETL pipeline and baseline report".
- **Runnable now:** `docker compose up -d db valhalla`, ETL pipeline, tests, basic Valhalla `/isochrone`, SQL queries. No API/frontend yet.

## Done

### Stage 1 — infrastructure and data (commit `b066742`)
- [x] Docker Compose: `db` (PostGIS 17-3.5), `valhalla` (3.5.1), one-shot `etl` profile; named volumes `pgdata`, `valhalla_tiles`.
- [x] PostGIS schema `db/init/001_schema.sql` (11 tables, EPSG:32635, GiST indexes).
- [x] Data fetch `scripts/fetch_data.py`: OSM Sofia+buffer PBF, WorldPop 2023 R2025A 100m, 24 Sofia districts (`admin_level=6`) → `data/`.
- [x] Audit `etl/audit.py` → `docs/audit_report.md` (1839 playgrounds, 2019-04-18 snapshot).
- [x] Valhalla tiles built once and reused; pedestrian `/isochrone` verified.

### Stage 2 — baseline ETL (commit `5656659`)
- [x] Schema extended: `playground.owner`, `ownership`, `area_m2`, `age_groups`, `equipment` (raw kept in `attributes`).
- [x] Reference data: `etl/reference/nsi_sofia_population_2021.csv` (24 districts, total 1,274,290).
- [x] `etl/common.py`: normalization of district (aliases/typos), ownership, age groups, area, equipment; DB connection; env constants.
- [x] `etl/load.py`: reset, dataset meta, districts, playgrounds, WorldPop → 100 m `pop_cell` (73,846 cells; 1,344,438 pop; 201,999 children 0–14), district sums.
- [x] `etl/valhalla.py`: `/isochrone` and `/locate` clients with retries; `etl/access.py`: 5,517 isochrones for 1839 playgrounds (0 failures), `access` (636,564 rows), 250 candidates + `candidate_access` (64,408 rows), land-use filter and path snapping.
- [x] `etl/kpis.py`: baseline KPIs for city + 24 districts × 5/10/15 min (75 rows) and `docs/baseline_report.md`.
- [x] `etl/pipeline.py`: CLI `python -m etl.pipeline <load|isochrones|access|candidates|kpis|verify|all>`; `verify` checks counts, validity, KPI consistency/monotonicity.
- [x] Tests `etl/tests/test_normalize.py` (6 passing, run with `python -m pytest -q etl/tests`).
- [x] README/AGENTS updated with Stage 2 commands and results.

### Baseline results (as of `5656659`)
- Population with access (share of total): **5 min 58.0%**, **10 min 78.3%**, **15 min 87.6%** (children 0–14 shares are almost identical).
- Mean time to nearest playground for served cells (population-weighted): **7.2 min**.
- Without 15-min access: **167,094 residents (12.4%)**, **25,104 children 0–14 (12.4%)**.
- WorldPop total in districts is **+5.5%** vs NSI 2021, but several districts differ strongly (e.g. Витоша +127%, Кремиковци +220%, Сердика +77%; Красно село -35%, Студентски -36%). This is documented as a WorldPop spatial-model artifact; raw raster sums were verified.

## In progress

- Nothing actively in progress.

## Next — Stage 3 (API + frontend)

Goal: reviewable interface; playgrounds/KPIs via REST and OGC API – Features; OGC loads in QGIS.

1. [ ] Agree and freeze the OpenAPI contract (endpoints, schemas) before parallel API/frontend work.
2. [ ] ASP.NET Core Web API (.NET 10, Npgsql + Dapper) in `api/`:
   - [ ] OGC API – Features (Core + GeoJSON): landing, conformance, collections (`playgrounds`, `districts` with baseline KPIs, `underserved-cells`), items with `limit`, `offset`, `bbox`, `self`/`next` links, single feature; CRS84 output from EPSG:32635.
   - [ ] REST: `GET /api/playgrounds/{id}`, `GET /api/kpi` (city + districts, 5/10/15 min).
   - [ ] Swagger/OpenAPI; input validation; serve frontend static files; health check.
3. [ ] React + TypeScript + Vite + MapLibre GL JS frontend in `frontend/`:
   - [ ] Interactive map; playground layer loaded from OGC API collection `playgrounds` (bbox/limit).
   - [ ] Selected-playground panel (static/computed properties).
   - [ ] Underserved-cells layer (baseline cells without ≤10-min access).
   - [ ] District KPI panel/table (5/10/15 min).
4. [ ] Verify OGC collections in QGIS; update `STATUS.md`, `AGENTS.md`, `README.md`; commit.

### Later stages (see `AGENTS.md` for details)
- **Stage 4:** scenarios (`add`/`remove`/`close`), Valhalla client in API for `add`, Baseline | Scenario comparison, recommendations (`candidate_access`, greedy, weights 0.5/0.2/0.3), scenario/recommendation UI.
- **Stage 5:** integration, xUnit + pytest, performance/reproducibility measurements, clean-copy start check.
- **Stage 6:** finalize docs/README, presentation + demo, freeze and tag.

## Known issues / follow-ups

- **WorldPop district mismatch vs NSI:** documented in `docs/baseline_report.md`; optional improvement is calibrating cells to NSI district totals (not done; baseline keeps original WorldPop estimate). District KPIs are indicative.
- **Playground OSM cross-check** (audit follow-up, optional): not done yet; OSM `leisure=playground` not compared.
- **.NET 10 SDK** needs pinning in the API Dockerfile when Stage 3 starts.
- **Candidate locations** are analytical only and need a field check; candidate selection currently caps at 250 and rejects unsuitable OSM land use.
- **Valhalla config:** do not pass `--mjolnir-logging-type stdout` in `valhalla/entrypoint.sh`; it fails. Tiles rebuild marker is `/tiles/.tiles_built`.
- **Tests:** always run `docker compose run --rm etl python -m pytest -q etl/tests` (`python -m pytest`, not plain `pytest`).
- **Windows/WSL:** use native `docker` in WSL; `docs/Цифров двойник на детските площадки в София.docx` is user-owned — don't modify it (see AGENTS).

## Quick commands

```bash
docker compose up -d db valhalla
docker compose run --rm etl python scripts/fetch_data.py    # first time only
docker compose run --rm etl python -m etl.pipeline all      # full baseline ETL (~3-4 min)
docker compose run --rm etl python -m etl.pipeline verify
docker compose run --rm etl python -m pytest -q etl/tests
docker compose exec -T db psql -U twin -d twin -c "\dt"
```

## Where things live

- `AGENTS.md` — full project spec, data model, rules, roadmap, verified facts.
- `docs/audit_report.md` — Stage 1 data audit.
- `docs/baseline_report.md` — Stage 2 KPIs, NSI comparison, candidates, assumptions.
- `etl/` — ETL code (`pipeline.py` entrypoint; `common.py`, `load.py`, `valhalla.py`, `access.py`, `kpis.py`; `tests/`; `reference/`).
- `db/init/001_schema.sql` — database schema.
- `valhalla/entrypoint.sh` — tile build/config/server.
- `scripts/fetch_data.py` — data download/clip.
