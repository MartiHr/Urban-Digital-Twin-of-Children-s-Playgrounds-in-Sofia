# Development Status

> Single place for the current state of the project. Any agent or developer should read this first to know what is done, what is in progress, and what to do next.
>
> **Update rule:** update this file whenever a task starts/finishes or a stage changes state; keep the "Done", "In progress", "Next", and "Known issues" sections accurate. Last update: 2026-12-23.

## Current snapshot

- **Stage:** Stages 1–6 **complete** — baseline ETL, API + frontend, scenarios + recommendations, integration tests, performance measurements, clean-copy start check, map info cards/layer panel, final documentation, demo presentation and freeze/tag (`v1.0.0`). Only the optional QGIS manual OGC load check remains pending.
- **Live DB state:** populated baseline (run `docker compose run --rm etl python -m etl.pipeline verify` → OK).
- **Latest commit / tag:** Stage 6 — final docs, demo presentation, freeze (`v1.0.0`; see `git log -1 --oneline` and `git tag`).
- **Runnable now:** `docker compose up -d --build api` → http://localhost:8080 (UI, Swagger, REST API, OGC API); `python3 scripts/check_api.py` smoke-checks everything; `docker compose run --rm api-tests` runs xUnit; `python3 scripts/bench_api.py` measures performance; `bash scripts/check_clean_copy.sh` verifies clean-copy startup.

## Done

### Stage 4 — scenarios + recommendations (complete)
- [x] OpenAPI contract extended with scenario/recommendation endpoints and schemas (`docs/openapi.yaml` v1.1.0; `POST /api/scenarios/simulate` includes a 502 Valhalla failure response).
- [x] Scenarios API implemented (`POST /api/scenarios/simulate`): validation (400/404), Valhalla `/isochrone` client for `add` (pedestrian 4.5 km/h, 5/10/15 min), SQL scenario access + KPI/diff queries over `access`/`pop_cell`, `RestEndpoints.BuildKpiResponseAsync` reused for baseline KPIs.
- [x] Recommendations API implemented (`api/RecommendationsEndpoints.cs`, `POST /api/recommendations`): greedy selection to N (default 5, max 20) over precomputed `candidate_access`; ΔPop/ΔChild = baseline-unserved-within-10 cells covered by the candidate within 10 min; ΔTime = population-weighted mean of (15 − candidate minutes); Equity = 1 − district 10-min baseline share; min-max normalization per greedy iteration, weights normalized (default 0.5/0.2/0.3, user-adjustable); Bulgarian explanation with real numbers + "not field-checked" warning; deterministic, no Valhalla. Default result: 5 recommendations `[208, 16, 183, 235, 37]`; best ΔPop 6528.3 residents / 981 children (district Витоша); custom weights reorder the ranking.
- [x] Frontend map improved (`frontend/src/App.tsx`, `frontend/src/styles.css`): OSM raster basemap with attribution control, reduced district fill opacity, click on district or district-table row selects the district (highlight outline, fit bounds, `DistrictPanel` with population/children and 5/10/15-min KPI), playground clicks take precedence over district clicks. Verified in headless Chromium (tile requests 200, panel opens, map click selects district, no console errors).
- [x] Frontend scenario/recommendation UI implemented (`frontend/src/App.tsx`, `frontend/src/api.ts`, `frontend/src/styles.css`):
  - [x] Scenario controls: “Добави площадка” (map-click add mode with crosshair and guarded layer clicks), “Затвори временно”/“Премахни” in the playground panel, change list with per-item removal, “Изчисти”, retry on error, automatic re-simulation with stale-response guarding; baseline KPIs never overwritten.
  - [x] Baseline | Scenario comparison: city table per 5/10/15 min (baseline share, scenario share + Δ pp, Δ residents, Δ children) and affected-district table (10-min baseline → scenario share, Δ residents at 5/10/15); signed values colored green/red.
  - [x] Map overlays: new 5/10/15-min isochrones (fill + line, blue palette), green add markers, red rings on removed/closed playgrounds, purple recommendation points.
  - [x] Clickable map info cards (post-Stage 5): clicking a purple recommendation point shows score, Δ residents/children/time, equity, distance to nearest playground, coordinates, explanation + warning and an “Приложи в сценария” button; clicking a green add marker shows coordinates, scenario 10-min city coverage, Δ residents and “Премахни от сценария”; clicking a red affected ring shows playground district, scenario status, owner/ownership/area/equipment, “Отвори профила” and “Махни промяната”; clicking a default blue playground circle shows its district, coordinates, owner/ownership, area, equipment count, age groups, criticality/10-min access when the detail loads, and opens the full sidebar profile alongside the card. Cards are positioned from map projection, follow pan/zoom, flip below near the top edge, close via × or map click, and are cleared when switching to add mode. Verified in headless Chromium (all four card types, apply/remove/profile actions, X close, no console errors).
  - [x] Recommendations panel: count (3/5/10) and weight inputs (ΔPop/ΔTime/Equity), ranked list with score, Δ residents/children/time/equity, explanation, “Приложи в сценария” (disabled once applied), “not field-checked” warning; applying flies to the candidate and adds it to the scenario.
- [x] Verification: `scripts/check_api.py` extended (remove/close, add, invariants remove ≤ baseline and add ≥ baseline, close ≡ remove, validation, recommendations default/custom/determinism/validation, Swagger paths, OSM basemap + recommendations + scenario UI strings in built JS); manual checks confirmed remove playground 1831 loses exactly its criticality10 (6157.6) and add in Младост gains 2867.7 residents / 430.9 children (share 0.8211 → 0.8505). Headless Chromium end-to-end: recommendation list (5), apply → +6,528 residents / +981 children at 10 min and “Приложено”, clear, map-click add → +213 residents at 10 min, close playground 1408 → −61.9 at 5 min, remove change → controls restored, no console errors.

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

### Stage 3 — API + frontend (current)
- [x] OpenAPI contract frozen in `docs/openapi.yaml` (REST + OGC API – Features, schemas, parameters).
- [x] ASP.NET Core Web API `.NET 10` (`api/`): `PlaygroundTwin.Api.csproj` (Npgsql 10.0.4, Dapper 2.1.100, Swashbuckle 10.3.1), `Program.cs`, `Contracts.cs`, `RestEndpoints.cs`, `OgcEndpoints.cs`.
  - [x] REST: `GET /api/health`, `GET /api/kpi` (city + 24 districts, 5/10/15 min, child shares), `GET /api/playgrounds/{id}` (raw + normalized + computed access/criticality/nearest); validation 400/404.
  - [x] OGC API – Features (Core + GeoJSON + OAS30): landing, conformance, collections (`playgrounds`, `districts`, `underserved-cells`), items with `limit`/`offset`/`bbox` (4- and 6-value GeoJSON form), `self`/`next` links, single feature; CRS84 from EPSG:32635.
  - [x] Swagger UI + OpenAPI JSON at `/swagger`; serves frontend static files; attribution/data notes in responses.
- [x] React + TypeScript + Vite + MapLibre GL JS frontend (`frontend/`):
  - [x] Interactive map with districts and playgrounds loaded from OGC API (`playgrounds` paginated, `districts`); OSM raster basemap (attribution "© OpenStreetMap contributors") + selectable districts with KPI panel (added in Stage 4, see above).
  - [x] Selected-playground panel: normalized attributes, equipment, computed 5/10/15-min access populations, criticality10, nearest other playground, raw attributes (collapsible).
  - [x] Underserved-cells layer (OGC `underserved-cells`, 42,793 cells without ≤10-min access).
  - [x] City KPI summary + district KPI table (5/10/15 min shares; sorted by 10-min share), layer toggles (now exposed via the map info panel in the top-right corner), Bulgarian UI, attribution footer.
- [x] Multi-stage `api/Dockerfile` (Node 22 Alpine frontend build → .NET SDK 10.0 publish → ASP.NET runtime 10.0 with embedded `wwwroot`); root `.dockerignore` keeps build context tiny.
- [x] `docker-compose.yml`: `api` service (port 8080, DB connection string, `VALHALLA_URL`, depends_on `db` healthy, restart unless-stopped).
- [x] Build issues fixed: MapLibre v6 named exports, `MapLayerMouseEvent` and worker URL via `setWorkerUrl()` with `maplibre-gl/dist/maplibre-gl-worker.mjs?url` (self-contained worker copied untouched; Vite 6 `?worker&url` re-bundled it into a broken worker with `e is not defined`, leaving only the gray background; verified with a headless browser); Dapper `age_groups` array materialization (now `array_to_json` + parse); nullable conditional typing in KPI builder; 6-value bbox ordering.
- [x] Verification: `python3 scripts/check_api.py` passes (health, KPI, detail, validation, OGC counts 1839/24/42793, pagination/next, single items, bbox 4/6, formats, static assets, Swagger). Measured on local Docker: full playgrounds 1839 ~0.23 s, districts 24 ~0.11 s, underserved-cells 42,793 ~5.1 s (11.7 MB), `/api/kpi` ~0.15 s, `/api/playgrounds/1` ~0.32 s.
- [ ] QGIS manual load of `/ogc/collections/playgrounds/items` — QGIS/GDAL not installed in this environment; HTTP-level OGC validation done, manual check pending.

### Baseline results (as of `5656659`)
- Population with access (share of total): **5 min 58.0%**, **10 min 78.3%**, **15 min 87.6%** (children 0–14 shares are almost identical).
- Mean time to nearest playground for served cells (population-weighted): **7.2 min**.
- Without 15-min access: **167,094 residents (12.4%)**, **25,104 children 0–14 (12.4%)**.
- WorldPop total in districts is **+5.5%** vs NSI 2021, but several districts differ strongly (e.g. Витоша +127%, Кремиковци +220%, Сердика +77%; Красно село -35%, Студентски -36%). This is documented as a WorldPop spatial-model artifact; raw raster sums were verified.

### Stage 5 — integration, tests, performance (complete)
- [x] ETL data-quality tests `etl/tests/test_data_quality.py` (8 tests, live DB): counts (1839/24/73846/5517/636564/250/64408/75/4), EPSG:32635 + validity + geometry types, unique playground source IDs + source metadata, `dataset_meta` sources/licences/dates, district sums vs `pop_cell`, total vs NSI range, isochrones 5/10/15 per playground, `access` centroid containment, candidates ≥200 m, KPI scope/threshold completeness, monotonicity and cumulative city coverage recomputation. `etl/tests` total **14 passed** (3.2 s).
- [x] API xUnit test project `api.Tests/` (net10.0; xunit 2.9.3, Microsoft.NET.Test.Sdk 18.13.0, xunit.runner.visualstudio 3.1.5) + Compose service `api-tests` (profile `test`, `mcr.microsoft.com/dotnet/sdk:10.0`, NuGet cache volume, polls `/api/health`, `API_BASE_URL=http://api:8080`). **13 passed** (~14 s): baseline KPI shape/monotonicity, playground detail/errors, OGC collections/pagination/bbox/single items, Swagger paths; scenario baseline = `/api/kpi`, statelessness, remove ≤ baseline and lost = criticality10 (#1831), close ≡ remove, duplicate remove idempotent, add ≥ baseline + 3 isochrones, add determinism (ignoring `timeStamp`), validation (400/404, >100 changes); recommendations default ranking/warning/determinism, custom count/weights, top recommendation gain matches scenario add, validation.
- [x] Performance script `scripts/bench_api.py` → `docs/performance_report.md` (11 cases, medians): health 2 ms, `/api/kpi` 15 ms, detail 115 ms, playgrounds pages ~30 ms each, districts 31 ms, underserved-cells 1.2 s, remove scenario 1.4 s, add scenario (Valhalla) 1.4 s, recommendations 1.0 s, UI initial load chain 2.5 s; all design targets pass (UI ≤ 5 s, KPI ≤ 10 s, scenario ≤ 15 s).
- [x] Clean-copy script `scripts/check_clean_copy.sh`: clones committed HEAD to a temp dir (no `data/`/build artifacts), checks `docker compose config`, builds `etl` and runs normalization tests, builds + starts `db` + `api` on alternate ports (`18080`/`15432`), checks `/api/health`, UI HTML, Swagger paths, OGC landing and fresh schema (`playground` count 0), then removes containers/volume. **Verified PASS on 2026-12-22** from a clean clone (etl normalizations 6/6, UI/Swagger/OGC reachable, schema initialized with 0 rows); uses a temporary `DOCKER_CONFIG` when WSL Docker Desktop `credsStore` is present.
- [x] Test protocol documented in `docs/test_protocol.md` (test matrix, assertions, commands, manual checks, reproducibility/assumptions). Smoke check `scripts/check_api.py` rerun: ALL API CHECKS PASSED.
- [x] Docs updated: `README.md` Stage 5 section + commands/tree, `AGENTS.md` commands/status/testing, `STATUS.md`.

### Stage 6 — final docs, presentation, freeze (complete)
- [x] Final documentation pass: `README.md` status/Stage 6 section, `STATUS.md`, `AGENTS.md`, `docs/test_protocol.md`.
- [x] Demo presentation generated with `scripts/create_presentation.py` → `docs/demo_presentation.pptx` (10 slides: overview, architecture, data sources, baseline KPIs, scenarios/recommendations, tech stack/verification, demo script, limits, deliverables).
- [x] Verification rerun before freeze: `python3 scripts/check_api.py` → ALL API CHECKS PASSED; `docker compose run --rm etl python -m pytest -q etl/tests` → 14 passed; `docker compose run --rm api-tests` → 13 passed; `python3 scripts/bench_api.py` → all targets PASS; `bash scripts/check_clean_copy.sh` → PASS.
- [x] Code frozen and tagged `v1.0.0` (D4.1 code, D4.2 docs, D4.3 demo presentation).

## In progress

- Optional cross-cutting item: QGIS manual OGC load verification (QGIS/GDAL not available in WSL); HTTP-level OGC checks pass.

## Stage 4 checklist (scenarios + recommendations)

Goal: end-to-end demo scenario (add/remove/close + Baseline | Scenario + justified recommendations).

1. [x] Extend `docs/openapi.yaml` with scenario/recommendation endpoints and schemas (contract only; API implementation lands in Stage 4).
2. [x] API scenarios module: `POST /api/scenarios/simulate` (`api/ScenariosEndpoints.cs`; `remove`/`close` recomputed in SQL over `access`, no Valhalla; `add` calls Valhalla `/isochrone`, transforms to EPSG:32635 and finds covered cell centroids via `ST_Contains`); returns baseline + scenario KPIs (city + 24 districts, 5/10/15), per-scope threshold diffs (lost/gained pop + children), echoed changes and new isochrone GeoJSON (CRS84) for adds; 400/404/502 validation. Scenario persistence not implemented (optional).
3. [x] API recommendations module (`api/RecommendationsEndpoints.cs`): candidate ranking over `candidate_access` (ΔPop, ΔTime, Equity; normalized weighted sum, defaults 0.5/0.2/0.3, user-adjustable), greedy selection to N (default 5, max 20), explanation text with real numbers + "not field-checked" warning; deterministic; covered by `scripts/check_api.py`.
4. [x] Frontend: scenario controls (add point / remove / close), Baseline | Scenario KPI comparison (city + districts), recommendation list + apply, new isochrone rendering, invalid/scenario states (never overwrite baseline). Map improvements done (OSM basemap + district selection/KPI panel).
5. [x] Verify scenario invariants (remove/close does not increase coverage; add does not decrease; remove+restore = baseline) via `scripts/check_api.py`; update `STATUS.md`, `AGENTS.md`, `README.md`; commit.

### Later stages (see `AGENTS.md` for details)
- **Stage 6 — complete:** docs/README finalized, demo presentation in `docs/demo_presentation.pptx`, tag `v1.0.0`.

## Known issues / follow-ups

- **QGIS manual OGC check** pending (QGIS/GDAL not available in the WSL environment); OGC Core/GeoJSON behavior verified over HTTP via `scripts/check_api.py`.
- **Underserved-cells payload:** 42,793 points ≈ 11.7 MB; measured median ~1.2 s per request in `docs/performance_report.md`; UI load chain still 2.5 s (target ≤ 5 s). Optimization optional.
- **Frontend bundle:** MapLibre makes the JS chunk ~1.16 MB pre-gzip (~320 KB gzip); build warns about chunk size; code-splitting optional later.
- **MapLibre worker:** keep the raw `?url` import for `maplibre-gl-worker.mjs` while on MapLibre 6.x (the worker is self-contained since 6.13). Do not switch to Vite `?worker&url` without re-testing the built map in a real browser; Vite 6 re-bundling broke it silently (map rendered background only, worker errors "e is not defined").
- **WorldPop district mismatch vs NSI:** documented in `docs/baseline_report.md`; optional improvement is calibrating cells to NSI district totals (not done; baseline keeps original WorldPop estimate). District KPIs are indicative.
- **Playground OSM cross-check** (audit follow-up, optional): not done yet; OSM `leisure=playground` not compared.
- **Candidate locations** are analytical only and need a field check; candidate selection currently caps at 250 and rejects unsuitable OSM land use.
- **Scenarios:** `remove` and `close` are analytically identical (both deactivate a playground; no reopening); `add` requires Valhalla (502 if `/isochrone` fails); scenarios are not persisted yet; measured medians: remove ~1.4 s, add ~1.4 s. The UI re-simulates automatically on every change (one request per change; add mode adds one point at a time).
- **Recommendations:** default request (5 picks) ~1.0 s; `score` is min-max normalized within each greedy iteration, so scores are not comparable across iterations; district "before → after" coverage in the explanation is computed per candidate against the baseline (ignores earlier picks); only `distanceToNearestExistingPlaygroundM` may be null if candidate has no nearby-playground attribute.
- **OSM basemap:** frontend loads tiles from `tile.openstreetmap.org` (attribution shown via MapLibre in bottom-right and in the footer); acceptable for low-volume university demo use; without internet the basemap tiles do not load but districts/playgrounds/underserved cells still render.
- **Valhalla config:** do not pass `--mjolnir-logging-type stdout` in `valhalla/entrypoint.sh`; it fails. Tiles rebuild marker is `/tiles/.tiles_built`.
- **Tests:** always run `docker compose run --rm etl python -m pytest -q etl/tests` (`python -m pytest`, not plain `pytest`); API integration tests `docker compose run --rm api-tests` (profile `test`, first run downloads NuGet packages into the `nuget_cache` volume); smoke check `python3 scripts/check_api.py`; performance `python3 scripts/bench_api.py`; clean-copy `bash scripts/check_clean_copy.sh` (clones HEAD; commit changes before running).
- **Windows/WSL:** use native `docker` in WSL; `docs/Цифров двойник на детските площадки в София.docx` is user-owned — don't modify it (see AGENTS). If BuildKit fails resolving `node:22-alpine` with `docker-credential-desktop.exe` exec format error, pre-pull it with `docker pull node:22-alpine` (or use a `DOCKER_CONFIG` without `credsStore`).

## Quick commands

```bash
docker compose up -d db valhalla
docker compose up -d --build api                             # API + frontend on http://localhost:8080
python3 scripts/check_api.py                                 # API/OGC/UI smoke checks
docker compose run --rm etl python scripts/fetch_data.py    # first time only
docker compose run --rm etl python -m etl.pipeline all      # full baseline ETL (~3-4 min)
docker compose run --rm etl python -m etl.pipeline verify
docker compose run --rm etl python -m pytest -q etl/tests
docker compose run --rm api-tests                            # xUnit API integration tests
python3 scripts/bench_api.py                                 # performance report
bash scripts/check_clean_copy.sh                             # clean-copy start check
docker compose exec -T db psql -U twin -d twin -c "\dt"
```

## Where things live

- `AGENTS.md` — full project spec, data model, rules, roadmap, verified facts.
- `docs/openapi.yaml` — OpenAPI contract (REST + OGC API – Features; Stage 4 scenario/recommendation endpoints/schemas).
- `docs/audit_report.md` — Stage 1 data audit.
- `docs/baseline_report.md` — Stage 2 KPIs, NSI comparison, candidates, assumptions.
- `docs/test_protocol.md` — test matrix, invariants, manual checks, reproducibility notes.
- `docs/performance_report.md` — measured timings vs design targets.
- `api/` — ASP.NET Core API (`Program.cs`, `Contracts.cs`, `RestEndpoints.cs`, `ScenariosEndpoints.cs`, `RecommendationsEndpoints.cs`, `OgcEndpoints.cs`, `Dockerfile`).
- `api.Tests/` — xUnit integration tests (`ApiFixture.cs`, `BaselineTests.cs`, `ScenarioInvariantTests.cs`, `RecommendationsTests.cs`, `PlaygroundTwin.Api.Tests.csproj`).
- `frontend/` — React + TypeScript + Vite + MapLibre frontend (`src/api.ts`, `src/App.tsx`, `src/styles.css`).
- `etl/` — ETL code (`pipeline.py` entrypoint; `common.py`, `load.py`, `valhalla.py`, `access.py`, `kpis.py`; `tests/test_normalize.py`, `tests/test_data_quality.py`; `reference/`).
- `db/init/001_schema.sql` — database schema.
- `valhalla/entrypoint.sh` — tile build/config/server.
- `scripts/fetch_data.py` — data download/clip.
- `scripts/check_api.py` — HTTP smoke check for API, OGC, static UI and Swagger.
- `scripts/bench_api.py` — performance measurements → `docs/performance_report.md`.
- `scripts/check_clean_copy.sh` — clean-copy build/start verification from committed HEAD.
