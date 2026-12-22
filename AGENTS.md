# AGENTS.md

## Repo shape / ground rules
- Git repo (GitHub: `MartiHr/Urban-Digital-Twin-of-Children-s-Playgrounds-in-Sofia`). Stages 1–5 are implemented: Docker/PostGIS/Valhalla skeleton, baseline ETL, API + frontend, scenarios + recommendations API/UI, and Stage 5 integration tests, performance measurements, reproducibility and clean-copy start check. Stage 6 (final docs/README, demo presentation, freeze/tag) is next; QGIS manual OGC check stays pending.
- Commands: `docker compose up -d db valhalla` (PostGIS + Valhalla); `docker compose run --rm etl python scripts/fetch_data.py` (download/clip OSM + WorldPop + districts into `data/`); `docker compose run --rm etl python etl/audit.py` → `docs/audit_report.md` (audit itself is stdlib-only, can run on host with `python3 etl/audit.py`). Stage 2 ETL: `docker compose run --rm etl python -m etl.pipeline <load|isochrones|access|candidates|kpis|verify|all>` → `docs/baseline_report.md`; tests: `docker compose run --rm etl python -m pytest -q etl/tests` (6 unit + 8 data-quality tests; use `python -m pytest`, plain `pytest` fails to import `etl` from `/work`). Contract `docs/openapi.yaml`; `docker compose up -d --build api` → UI/API/Swagger on http://localhost:8080 (`/api/*`, `/ogc/*`, `/swagger`); smoke check `python3 scripts/check_api.py` (includes scenario and recommendation checks). Stage 4 live: `POST /api/scenarios/simulate`, `POST /api/recommendations`, and the UI scenario/recommendation panels (add point via map click, remove/close from the playground panel, Baseline | Scenario tables, recommendation list + apply, isochrone/add/affected overlays, clickable info cards on playground/recommendation/add/affected circles, and a top-right “Слоеве” layer panel for layer toggles). Stage 5: API integration tests `docker compose run --rm api-tests` (xUnit, 13 tests; Compose `api-tests` service, profile `test`, waits for `api` health); performance `python3 scripts/bench_api.py` → `docs/performance_report.md` (targets pass: UI load ~2.5 s, KPI ~15 ms, remove/add scenario ~1.4 s); clean-copy check `bash scripts/check_clean_copy.sh` (clones HEAD, builds etl/api, starts db+api on alternate ports, checks health/UI/Swagger/OGC/fresh schema); test protocol in `docs/test_protocol.md`. Docker Desktop runs from WSL via native `docker` (socket `/var/run/docker.sock`). Add new commands here when they land.
- **Development status lives in `STATUS.md`** (done / in progress / next / known issues). Read it before starting work and **update it whenever a task or stage changes state**.
- **Answer format (user requirement, applies to every session):** every substantive answer must end with exactly three sections: **In simple terms** (plain-language, user-friendly recap of what was done/found and what the user should do now), **What comes next** (the immediate next steps), and **Technical note** (bulleted list with concrete details: changed files with paths, commands, versions, verification results, and the commit hash). Do not skip any of the three sections and do not add other trailing commentary.
- Deliverable: an Urban Digital Twin of Sofia playgrounds (university project); the implementation plan is the design reference.
- Design doc: `docs/D3_Implementation_Plan_Urban_Digital_Twin_revised.docx` (Word). `Цифров двойник на детските площадки в София.docx` (in `docs/`) belongs to the user — don't modify it.
- `~$*.docx` is a Word owner/lock file (binary), not content; it means the doc is open in Word. Close Word before python-docx saves or they collide.
- **Do NOT read the .docx for normal questions — parsing it is slow and expensive.** This file is a faithful summary so you normally never need it. Open the .docx only when the task is explicitly to edit/verify it, and say so first.

## Project in one paragraph
An **analytical (data-driven, not real-time)** digital twin of the 1839 Sofia playgrounds. Every playground is a digital object with static attributes, computed accessibility properties, and scenario states, linked to the pedestrian network and to population. It answers 4 questions: (1) where playgrounds are + attributes; (2) how many residents / children 0–14 reach a playground on foot in 5/10/15 min; (3) which districts are underserved; (4) what changes under a what-if scenario and where a new playground helps most. Freshness comes from periodic ETL re-runs, not sensors.

## Data-type taxonomy (keep these separate; never mix)
- **Real source:** playground positions/attributes (Sofia Urban Data); pedestrian network (OSM); district boundaries. Tag `source` + `source_date`.
- **External modelled estimate:** population per 100 m cell (WorldPop) — a statistical estimate, not a census. Tag `source`; label "estimate" in UI.
- **Derived indicators:** walking times / isochrones, population with access, coverage by district, Δ-served population, candidate ranking. Tag `derived`.
- **Assumptions:** walking speed 4.5 km/h; cell is "served" if its centroid is inside an isochrone; recommendation weights; min distance candidate→existing playground. Tag `assumed`; params in config + docs.
- **Scenario (simulated):** states closed/removed/proposed; candidate locations; scenario results. Tag `scenario`; **never written over baseline**.

## Architecture
### Principles (§1.1)
- One DB is the source of truth; all layers/results live in PostgreSQL/PostGIS; spatial aggregation in SQL.
- Heavy work precomputed offline; interactive scenarios run over precomputed links.
- Valhalla is the single source of pedestrian travel times; no home-grown routing.
- Python is offline only; the runtime is .NET + React (Python is not a running service).
- OGC API – Features is actually implemented in the API and used by the UI for the playground layer.
- Deployment simplicity: 3 always-on containers (API, DB, Valhalla) + 1 one-shot (ETL); no queues, no microservices, no extra frameworks.

### Two phases
- **Offline (ETL, Python+GeoPandas+rasterio):** audit/clean data, reproject EPSG:32635, population raster → 100 m cell centroids, build Valhalla tiles, call `/isochrone` for all playgrounds and candidates, build `access` table, baseline KPIs, candidate locations. Run manually: `docker compose run --rm etl`.
- **Online (.NET API + React):** reads precomputed results via SQL/PostGIS; calls Valhalla **only** when a scenario *adds* a playground.

### Components (doc Table: Компоненти)
- **Frontend** — React, TypeScript, Vite, MapLibre GL JS: interactive map; playground layer (from OGC API); selected-playground panel; underserved-cells layer; scenario control (add/remove/close); Baseline|Scenario table and recommendation list.
- **Backend API** — ASP.NET Core Web API (.NET 10), Npgsql, Dapper. Five modules: (a) OGC API–Features (read-only); (b) Assets & KPI; (c) Scenarios; (d) Recommendations; (e) Valhalla client. Validates input; serves frontend static files.
- **Database** — PostgreSQL + PostGIS: single source of truth (playgrounds, districts, population, isochrones, `access`, candidates, scenarios, metadata); GiST indexes; all aggregation in SQL.
- **Routing** — Valhalla (Docker) over OSM tiles: pedestrian `/isochrone` for 5/10/15 min (costing pedestrian, 4.5 km/h); tiles built once from the OSM extract.
- **ETL** — Python, GeoPandas, rasterio, SQLAlchemy/psycopg, pytest: offline prep only.
- **Orchestration** — Docker Compose starts db, valhalla, api; etl is one-shot; volumes for PostGIS data and Valhalla tiles; whole system with one command.

### Communication (doc Table: Връзка)
- Browser→API REST (HTTP/JSON): `GET /api/playgrounds/{id}`, `GET /api/kpi`, `POST /api/scenarios/simulate`, `POST /api/recommendations` — only on user action.
- Browser→API OGC (HTTP GET/GeoJSON): `GET /ogc/collections/playgrounds/items?bbox=…&limit=…` — playground layer; also used by external clients (e.g. QGIS).
- API→PostGIS (Npgsql, parameterized SQL, `ST_AsGeoJSON`): read objects/KPI from `access`, write scenarios — every request.
- API→Valhalla (`POST /isochrone` JSON→GeoJSON): only when adding a new playground. Not for remove/close/recommendations.
- ETL→PostGIS (batch GeoPandas `to_postgis`/COPY); ETL→Valhalla (`/isochrone`, batch for all playgrounds/candidates); OSM `.pbf`→Valhalla (shared volume; tiles built on first start, rebuilt only for a new extract).
- Networking: Valhalla and DB are not published outside the Docker network; only the API port is public and it also serves the frontend (no CORS). In dev, Vite proxies `/api` and `/ogc` to the API.

### Data model / CRS (§2.4, doc Table: Таблица)
Geometries stored in **EPSG:32635** (UTM 35N); Valhalla and OGC output are **WGS84 lon/lat**, so `ST_Transform` happens at system boundaries. `attributes` jsonb keeps all originals; normalized columns only for attributes actually present.
- `playground`: id, source_id, district_id, geom (Point, 32635), attributes (jsonb), source, source_date, data_origin.
- `district`: id, name, geom (MultiPolygon), pop_total, pop_child.
- `pop_cell`: id, geom (Point), pop_total, pop_child_0_14, district_id, source.
- `isochrone`: playground_id, minutes (5/10/15), geom (MultiPolygon, validated).
- `access`: cell_id, playground_id, minutes (5/10/15) — smallest contour a cell falls in.
- `candidate`, `candidate_access`: id, geom, origin; candidate_id, cell_id, minutes.
- `scenario`, `scenario_change`: scenario.id, name, params (jsonb), result (jsonb); change_type (add/remove/close), playground_id, geom.
- `kpi_baseline`: scope, minutes, covered_pop, covered_child, share.
- `dataset_meta`: source, url, licence, retrieved_at, source_date, version.

### Deployment (doc Table: Услуга)
- `db` — `postgis/postgis`; port 5432 local; volume; schema from SQL scripts on first start; port open for QGIS during dev.
- `valhalla` — supported image (pin image+version in Stage 1); port 8002 internal only; volume for tiles; OSM extract in a shared folder; first build is slow, then reused.
- `api` — multi-stage Dockerfile: Node (frontend build) → .NET SDK (publish) → ASP.NET runtime; port 8080 public; frontend embedded as static files; config via env vars.
- `etl` — Python image with GeoPandas + rasterio; run manually via `docker compose run --rm etl`.

## Data & integration
### Sources (doc Table: Източник)
1. **Sofia Urban Data** (ОП Софияплан, `urbandata.sofia.bg/dataset/playgrounds`) — GeoJSON; primary source of physical objects. Confirmed: 1839 points, WGS84/CRS84, data to **2019-04-18**; license not declared in the record → portal Level 1 policy **CC BY 4.0** (attribution required).
2. **OpenStreetMap** — `.osm.pbf` clipped to Sofia + a few km buffer; pedestrian network for Valhalla; optionally district boundaries and OSM `leisure=playground` for completeness checks. ODbL → attribute "© OpenStreetMap contributors" in UI. Buffer needed for correct edge isochrones.
3. **WorldPop** — 100 m rasters by age/sex, Bulgaria 2023 (R2025A); population per cell incl. 0–14. Modelled estimate. Fallback: GHSL GHS-POP (100 m, total) + 0–14 share by district from NSI.
4. **NSI** — tabular population by district; validates district sums and is a fallback for children share. Not assumed more detailed than district, so not the basis of the 15-min analysis.

District boundaries: from Sofia Urban Data if a CC BY layer exists, else OSM (administrative).

### ETL pipeline (§3.2)
1. **Audit** — schema, counts, missing attributes, duplicates, invalid geometries, date, license; short report tagged real/computed/assumption.
2. **Normalize** — validate geometries, dedupe, transform to EPSG:32635, record source/source_date/data_origin. Concrete rules for this dataset: `raion` → the official 24 districts (fix case/spacing/typos: "Бнакя"→"Банкя", "Нови искър"→"Нови Искър", …); `new_vazrgrupi` and `new_vids_kk` → controlled vocabularies (raw kept in `attributes`); `new_plost` (string, "―") → numeric; equipment "0/1/―" → boolean. Portal dates are NOT `source_date`; use 2019-04-18.
3. **Population** — clip raster to extent, cells → centroids with values (total + 0–14), assign district, compare district sums to NSI (document differences).
4. **Routing** — build Valhalla tiles; `/isochrone` 5/10/15 min per playground (`polygons=true`); `ST_MakeValid` the polygons (Valhalla simplification can self-intersect).
5. **Access table** — spatial join cell centroids × isochrones; store the smallest contour (5/10/15) per cell–playground.
6. **Candidate locations** — per §4.4 method; compute isochrones and `candidate_access`.
7. **Baseline KPIs** — per city and per district → `kpi_baseline`.

### OGC API – Features (§3.3)
Own module in ASP.NET Core, read-only over PostGIS. Implement Core + GeoJSON conformance classes. Responses in CRS84 (WGS84 lon/lat); support `limit`, `offset`, `bbox` and navigation links (`self`, `next`). Collections: `playgrounds`, `districts` (with baseline KPIs as properties), `underserved-cells` (baseline cells without ≤10-min access). Scenario results are NOT OGC collections (computed, not objects) — served by REST. Verify by loading collections in QGIS (and, if time, the OGC executable test suite).
Endpoints: `GET /ogc` (landing), `GET /ogc/conformance`, `GET /ogc/collections`, `GET /ogc/collections/{id}`, `GET /ogc/collections/{id}/items` (limit, offset, bbox), `GET /ogc/collections/{id}/items/{featureId}`.

## Twin object, KPIs, what-if, recommendations
### Object properties (doc Table: Група)
- **Static:** id, position, district, available attributes (ownership, area, age groups, equipment, owner РА/ДЗС — only if present). From real data, validated in ETL.
- **Computed:** 5/10/15 min isochrones; population/children 0–14 with access; population served *only* by this playground within 10 min ("criticality"); nearest other playground. From `access`/`isochrone`.
- **Dynamic state:** `active` (default), `closed`, `removed`, `proposed`. Scenario values set by user; states exist only inside a scenario and never change the baseline.

### KPIs (§4.2)
Population with access within 5/10/15 min (absolute + share) for the city and each district, separately for children 0–14; mean time to nearest playground for served cells plus a separate share without 15-min access (so unserved areas don't skew the mean); geographic equity (coverage by district, min/max and spread); playground criticality (population losing 10-min access if removed).

### What-if (§4.3)
A scenario = set of changes on the baseline: `add` (map point), `remove` (playground id), `close` (temporary closure). A cell is served for time T if any active playground has minutes ≤ T.
- remove/close: active set = baseline minus affected; computed in SQL over `access`, no Valhalla.
- add: API calls Valhalla `/isochrone` (5/10/15) for the point, transforms to EPSG:32635, finds covered cells via `ST_Contains` on centroids, adds them to the active set.
- result: scenario KPIs, diff vs baseline (city + districts), lost/gained population, GeoJSON of new isochrones; params + result stored for reproducibility.
- limits: no street closures / network changes; no capacity or crowding.

### Recommendations (§4.4)
Analytical suggestions, not verified free land.
- **Candidates (offline):** centroids of cells with the highest unserved (>10 min) population, snapped to nearest footpath, ≥ ~200 m from an existing playground (initial value — assumption); a few hundred max; reject OSM-unsuitable zones (industrial, forest, water).
- **Score:** per candidate ΔPop (additional children/residents served within 10 min), ΔTime (time improvement for newly served), Equity (higher for low-coverage districts); weighted sum of normalized values, default weights **0.5 / 0.2 / 0.3** (assumption, user-adjustable).
- **Selection:** greedy — pick best, recompute unserved, repeat to N (e.g. 5) so proposals don't overlap; runs over precomputed `candidate_access`, no Valhalla.
- **Explanation + warning:** generated text with real numbers (newly served children/residents, district coverage a% → b%, distance to nearest existing playground); "not field-checked for ownership/land/regulations" warning shown in the UI.

## Stack & rationale (§5)
React+TS+Vite+MapLibre GL JS · ASP.NET Core Web API (.NET 10 LTS) with Npgsql+Dapper · PostgreSQL+PostGIS · Valhalla (Docker) · Python+GeoPandas+rasterio ETL · Docker Compose. OGC API–Features implemented in ASP.NET itself (~5 endpoints over PostGIS) and actually used by the frontend.
- Dapper, not EF Core: logic is mostly spatial SQL (`ST_Contains`, `ST_Transform`, `ST_AsGeoJSON`, aggregation); EF Core adds mapping friction with no benefit.
- .NET 10 because .NET 8/9 go out of support 10.11.2026 (project runs Dec 2026–Jan 2027).
- **Deliberately NOT used:** SUMO/MATSim (traffic, not pedestrian), message brokers/streaming (no data streams), separate microservices, EF Core, a vector-tile server, auth. Fallbacks noted: pg_featureserv instead of own OGC; OSMnx+NetworkX for offline isochrones if Valhalla stalls; GHSL instead of WorldPop.

## Requirements coverage (doc Table: Изискване)
3+ data sources (Sofia Urban Data, OSM, WorldPop, NSI in ETL with `dataset_meta`) · physical object with static/computed/states (active/closed/removed/proposed) · what-if add/remove/close with Baseline|Scenario · justified greedy recommendations (ΔPop/ΔTime/Equity + explanation) · interactive React+MapLibre UI · OGC API–Features (Core+GeoJSON, loadable in QGIS) · Git repo + README (`docker compose up`) + docs + demo presentation.

## Schedule / team / risk / testing (§7)
### Stages (doc Table: Етап и период) — 6 stages, 17.12.2026–24.01.2027, 4-person team
1. **17.12–22.12.2026:** repo + Docker Compose skeleton; audit Sofia Urban Data; select/download population + districts; Valhalla tiles (Sofia+buffer); PostGIS schema. Deliverable: `docker compose up` starts DB+Valhalla, test isochrone, audit report. (Audit partially done — remaining: OSM cross-check, district boundaries, license; pin .NET 10 SDK and Valhalla image.)
2. **23.12–02.01.2027:** ETL load/clean, population→cells, isochrones, `access`, baseline KPIs, candidates; checks (QGIS spot-check, OSM playgrounds, NSI sums). Deliverable: populated baseline DB + KPIs by district.
3. **03.01–09.01.2027:** API (playgrounds, KPI, OGC API–Features, Swagger); frontend (map, playground layer from OGC, panel, underserved cells, district KPIs). Fix the OpenAPI contract first for parallel work. Deliverable: review interface; OGC loads in QGIS.
4. **10.01–16.01.2027:** scenarios (add/remove/close), Valhalla client, Baseline|Scenario comparison; recommendations module + justification; scenario/recommendation UI. Deliverable: end-to-end demo scenario.
5. **17.01–21.01.2027:** integration/fixes; xUnit + pytest; measure times + reproducibility; verify start from a clean copy. Deliverable: test protocol + measured times; stable version.
6. **22.01–24.01.2027:** finalize docs/README; presentation + demo prep; freeze code and tag version. Deliverable: D4.1 code, D4.2 docs, D4.3 demo presentation.

### Team (doc Table: Член на екипа)
- **Нели Илиева (1MI0600400)** — architect & backend/API: Docker Compose env, ASP.NET Core API, OGC API–Features, integration, system tests.
- **Йоанна Стоева (3MI0600342)** — data engineer & PostGIS: data audit/ETL (Python, GeoPandas, rasterio), PostGIS schema, Valhalla tiles, population + districts, data-quality tests.
- **Мартин Христов (0MI0600343)** — analysis, simulations, recommendations: `access` table + KPI queries, scenarios module, candidates + greedy algorithm, explanations.
- **Надежда Донева (2MI0600333)** — frontend/GIS visualization & UX: React+MapLibre map, layers, playground panel, scenario management, Baseline|Scenario table, recommendation list.

### Risks (doc Table: Риск)
Incomplete/outdated playground data (needs only position; document `data_origin`; show date; compare OSM) · population estimate/detail (100 m raster, compare NSI, mark estimate, GHSL fallback) · Valhalla setup/time/memory (Sofia+buffer only, pin image, tiles in volume, OSMnx fallback) · playground in park / entrances+fences not modelled (documented assumption, QGIS spot-check) · isochrone self-intersections (`ST_MakeValid`, moderate generalize, pytest) · OGC non-conformance (Core+GeoJSON, QGIS check, pg_featureserv fallback) · slow scenarios (>15 s; indexed `access`, Valhalla at most once per new point, aggregate cells) · React inexperience (minimal libs, OpenAPI types, early skeleton, code review) · scope/time (mandatory: baseline, add/remove, recommendations, OGC; desired: close, district equity; optional: scenario storage, OSM check, export) · unverified candidate land (analytical only; warning) · license not declared (CC BY 4.0 portal policy + attribution; confirm with publisher if redistributing the raw file).

### Verification (doc Table: Какво се проверява)
Data quality via pytest (valid geometries, no duplicates, CRS, metadata, NSI sums) · isochrones vs QGIS/route times (no anomalies; assumptions documented) · what-if invariants via xUnit (remove doesn't increase coverage, add doesn't decrease, remove+restore = baseline) · reproducibility (same scenario twice → identical) · OGC in QGIS (self/next, limit, offset, bbox) · performance (scripted `scripts/bench_api.py`; targets 5 s load / 10 s KPI / 15 s simulation — measured in Stage 5, all pass) · start from a clean repo copy on another member's machine (`scripts/check_clean_copy.sh`).

## Deliverables, demo, limits (§8)
- Deliverables: working web app (interactive map, playground properties, 5/10/15 accessibility, underserved areas); what-if (add/remove/close) with Baseline|Scenario; justified recommendations; OGC API–Features for playgrounds/districts/underserved-cells; D4.1 code (Git repo, Docker Compose, ETL, API, frontend, README), D4.2 docs, D4.3 demo presentation.
- Demo script: overview map + district coverage (5/10/15) → open a playground panel → close a high-criticality playground and view lost population → add a playground in an underserved district and view KPI gains → request recommendations, view ranking/justifications, apply one → Baseline|Scenario compare → load `playgrounds` in QGIS via OGC API–Features.
- Limits: analytical (no sensors/realtime; states are scenario); population is a statistical estimate (small-area results not exact counts); accessibility from nearest footpath (entrances, fences, route safety not modelled); candidate locations need a field check; measured runtimes in `docs/performance_report.md` (local Docker/WSL2, not production).
- Playground data is a 2019-04-18 snapshot (changes/new playgrounds possible; cross-check with OSM `leisure=playground`).

## Verified facts (don't contradict)
- Sofia Urban Data playgrounds: **1839 points, one point each, WGS84/CRS84**, data as of **2019-04-18**. License not declared in the record → portal Level 1 policy **CC BY 4.0** (attribution required). Portal "created/updated 2026" dates are CKAN metadata, not content dates.
- Attributes available: ownership (`new_vids_kk`), area (`new_plost`), age groups (`new_vazrgrupi`), equipment (lullki, climbing frames, sandbox, fence, info table…), owner (`stopanin`: РА 1715 / ДЗС 124), plus remarks. There is **no paving ("настилка")** field.
- Categorical fields are messy and need normalization: `raion` has case/whitespace/typo variants; age groups and ownership are free text; area is a string with "―"; equipment is "0/1/―".

## If you must read/edit the .docx
- The Read tool fails on binary. python-docx 1.2.0 is installed; no libreoffice/soffice/pandoc.
  ```bash
  python3 -c "import docx; d=docx.Document('FILE.docx'); [print(i, repr(p.text)) for i,p in enumerate(d.paragraphs)]"
  ```
- Tables are NOT in `document.paragraphs`; use `d.tables[t].rows[r].cells[c].text`. Paragraphs and tables interleave in `document.element.body` (`w:p` / `w:tbl`); don't assume all tables follow all paragraphs.
- Preserve formatting: rewrite runs (set run text, blank the rest) instead of `paragraph.text =`; clone nodes with `copy.deepcopy(p._p)` / `deepcopy(row._tr)` rather than `add_paragraph`/`add_row` (which drop styles/numbering).
- After saving, re-open and verify text, tables, and body order of inserted nodes. New content stays in Bulgarian.
