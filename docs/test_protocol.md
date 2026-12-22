# Test Protocol

Verification for the Sofia playground digital twin (Stage 5). All tests run against the
Docker Compose stack (`db`, `valhalla`, `api`). Commands are run from the repository root.

## Environment

- Docker Compose stack: `docker compose up -d db valhalla api` (images pinned in
  `docker-compose.yml`).
- Baseline data populated with `docker compose run --rm etl python -m etl.pipeline all`.
- Host Python 3.12 for smoke/benchmark/clean-copy scripts; .NET 10 SDK image and ETL image
  run inside Docker.

## Automated tests

| Layer | Command | Tests | Result (2026-12-22) |
| --- | --- | ---: | --- |
| ETL unit (normalization) | `docker compose run --rm etl python -m pytest -q etl/tests/test_normalize.py` | 6 | Pass |
| ETL data quality (live DB) | `docker compose run --rm etl python -m pytest -q etl/tests` | 14 (6 unit + 8 data quality) | Pass in 3.2 s |
| API integration (xUnit) | `docker compose run --rm api-tests` | 13 | Pass in 14 s |
| API smoke / contract | `python3 scripts/check_api.py` | end-to-end checks | ALL API CHECKS PASSED |
| Performance | `python3 scripts/bench_api.py` | 11 measured cases | All targets met (see `docs/performance_report.md`) |
| Clean-copy start | `bash scripts/check_clean_copy.sh` | config + build + startup | Pass (see below) |

### ETL data quality (`etl/tests/test_data_quality.py`)

Runs against the populated PostGIS database and skips cleanly if the DB is unreachable.

- Row counts: 1839 playgrounds, 24 districts, 73,846 population cells, 5,517 isochrones,
  636,564 access rows, 250 candidates, 64,408 candidate access rows, 75 KPI rows, 4
  dataset metadata rows.
- All geometries in EPSG:32635, non-empty, valid (`ST_IsValid`), and of the expected type
  (Point / MultiPolygon).
- Playgrounds: unique `source_id`, district assigned, `source = 'Sofia Urban Data'`,
  `data_origin = 'real'`, `source_date = 2019-04-18`.
- Dataset metadata has the four expected sources (`Sofia Urban Data`, `OpenStreetMap`,
  `WorldPop`, `NSI`) with licence and date; district population/child sums equal rounded
  `pop_cell` sums; total population is 1.00–1.15× the NSI 2021 total.
- Isochrones cover every playground with exactly 5/10/15 min; every `access` cell centroid is
  `ST_Contains`-ed by the matching isochrone.
- Candidates are at least ~200 m from existing playgrounds.
- Baseline KPIs: 25 scopes × 3 thresholds (city + 24 districts), shares in [0, 1],
  population/child coverage monotonic in time, and city coverage recomputed cumulatively from
  `access` matches stored values within 0.01.

### API integration (xUnit, `api.Tests/`)

Project `PlaygroundTwin.Api.Tests` runs in the `api-tests` Compose service (profile `test`,
mounted read-only, targeting `API_BASE_URL=http://api:8080`, polling `/api/health`).

- `BaselineTests`: `/api/kpi` shape (city + 24 unique districts, monotonic coverage, share
  in range), playground detail contract and 400/404 errors, OGC landing/conformance/
  collections/items pagination-bbox-single-feature (counts 1839 / 24 / 42,793), Swagger paths.
- `ScenarioInvariantTests`:
  - scenario baseline equals `/api/kpi`; simulation does not modify baseline state;
  - remove never increases coverage, diffs equal baseline − scenario, lost population at
    10 min equals playground #1831 `criticality10`;
  - close ≡ remove, duplicate remove is idempotent;
  - add never decreases coverage, gains in city 10-min coverage, returns three new
    isochrones (5/10/15 min); repeated add returns identical results (volatile `timeStamp`
    ignored);
  - validation: empty changes, missing/out-of-range coordinates, unknown playgrounds (404),
    invalid change type, >100 changes.
- `RecommendationsTests`: default/greedy ranking (5 unique candidates, score/equity in
  [0, 1], distance ≥200 m, explanations and "not field-checked" warning), deterministic
  repeated calls, custom count and weights echoed, top recommendation's ΔPop/ΔChild matches
  the scenario add simulation within rounding (0.06), 400 validation errors.

### Smoke / contract checks (`scripts/check_api.py`)

Exercises the running API and built frontend: health, KPI, detail/validation, scenario
remove/close/add invariants, close ≡ remove, scenario validation, recommendations
default/custom/determinism/validation, OGC landing/conformance/collections/items/bbox/
pagination, static assets, Swagger paths, and expected UI strings in the built bundle.

### Performance (`scripts/bench_api.py`)

One warm-up request, then 3–10 timed runs per endpoint; medians reported in
`docs/performance_report.md`. Design targets: UI initial load ≤ 5 s, KPI ≤ 10 s, scenario
simulation ≤ 15 s. Measured on WSL2/Docker on 2026-12-22 (medians): `/api/kpi` 15 ms,
UI data load 2.5 s, remove scenario 1.4 s, add scenario (Valhalla) 1.4 s, recommendations
1.0 s, underserved-cells page 1.2 s. All targets pass.

### Clean-copy start (`scripts/check_clean_copy.sh`)

Clones committed `HEAD` to a temporary directory (no `data/`, no build artifacts), validates
`docker compose config`, builds the `etl` image and runs normalization tests (6 passed),
builds and starts `db` + `api` from the clean copy on alternate ports (`18080`/`15432`),
checks `/api/health`, the UI HTML, Swagger paths, OGC landing, and that the fresh database
schema was initialized (0 playground rows), then tears the stack and volume down. Verified
PASS on 2026-12-22 (clean clone of HEAD; UI/API/Swagger/OGC reachable, fresh schema). Full
analytics after a clean start require `scripts/fetch_data.py` and the ETL pipeline (data is
not in git). On WSL with Docker Desktop `credsStore`, the script uses a temporary
`DOCKER_CONFIG` without the credential helper so public images can be pulled.

## Manual checks

- **Browser E2E (Stage 4):** headless Chromium (Playwright) verified OSM basemap tiles,
  district panel, scenario add (map click), close/remove, Baseline | Scenario updates,
  recommendation list/apply/clear, overlays, and no console errors. Map info cards were also
  verified: clicking a default blue playground circle, purple recommendation marker, green add
  marker or red affected-playground ring opens the corresponding card with details and actions
  (apply recommendation, remove add, open profile, close via ×), and no console errors occur.
- **Map layer panel:** a “Слоеве” button in the top-right of the map opens a layer panel with
  the layer descriptions and toggles (райони, детски площадки, необслужени клетки); the
  duplicate layers section in the sidebar was removed.
- **QGIS load (pending):** load `/ogc/collections/playgrounds/items` in QGIS and check
  pagination (`self`/`next`), `limit`, `offset`, `bbox`. HTTP-level OGC checks pass; QGIS/GDAL
  is not installed in this environment.

## Reproducibility and assumptions

- Scenario and recommendation responses are deterministic apart from response timestamps
  (verified by repeated calls in xUnit). Scenario state is not persisted (optional scope).
- Analytical timings depend on the precomputed baseline DB; rebuilding with `etl.pipeline`
  from the same inputs is deterministic for the stored attributes/KPIs.
- Walking speed 4.5 km/h, 100 m population cells, 200 m minimum candidate distance, and
  recommendation weights 0.5/0.2/0.3 are documented assumptions (see `README.md`).
