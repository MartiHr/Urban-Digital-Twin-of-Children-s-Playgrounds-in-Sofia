# Urban Digital Twin of Children’s Playgrounds in Sofia

Аналитичен (data-driven) дигитален двойник на детските площадки в Столична община: оценка на пешеходна достъпност, симулация на сценарии и обосновани препоръки за нови локации.

> **Статус:** Етапи 1–6 са завършени — базов ETL, ASP.NET Core API (REST + OGC API – Features + Swagger), React/MapLibre frontend, сценарии, препоръки, тестове, измервания, проверка за стартиране от чисто копие, финална документация и демо презентация. Версията е замразена с таг `v1.0.0`.

## За проекта

Проектът изгражда цифров двойник на **1839 детски площадки** в София. Всяка площадка е цифров обект със статични свойства, изчислени показатели за достъпност и сценарийни състояния, свързан с пешеходната мрежа и с населението. Двойникът е **аналитичен**, а не в реално време: актуалността идва от периодичен импорт на данни, а динамичните състояния се задават чрез потребителски сценарии.

Системата отговаря на четири въпроса:

1. Къде са площадките и какви са характеристиките им?
2. Колко жители и деца на 0–14 г. достигат пеша до площадка за 5, 10 и 15 минути?
3. Кои райони са недостатъчно обслужени?
4. Какво се променя при даден сценарий и къде нова площадка би дала най-голяма полза?

## Архитектура

- **Офлайн фаза (ETL, Python + GeoPandas + rasterio):** одит и почистване на данните, население по 100 m клетки, изохрони чрез Valhalla, таблица `access`, базови KPI, кандидат-локации.
- **Онлайн фаза (ASP.NET Core API + React):** четене на предварително изчислени резултати от PostgreSQL/PostGIS. Valhalla се извиква само при добавяне на нова площадка в сценарий.

Ключов принцип: тежкото се изчислява предварително, за да е бърза интерактивната работа.

## Технологичен стек

| Слой | Технологии |
| --- | --- |
| Frontend | React, TypeScript, Vite, MapLibre GL JS |
| Backend API | ASP.NET Core Web API (.NET 10), Npgsql, Dapper |
| База данни | PostgreSQL + PostGIS |
| Маршрутизация | Valhalla (Docker) |
| ETL | Python, GeoPandas, rasterio |
| Оркестрация | Docker Compose |
| Стандарт | OGC API – Features (Core + GeoJSON) |

## Стартиране

Изисквания: Docker Desktop с Docker Compose v2. Командите се изпълняват от корена на репото.

### Етап 1 — данни и инфраструктура

```bash
cp .env.example .env                      # по избор: собствени потребител/парола/портове
docker compose run --rm etl python scripts/fetch_data.py   # OSM София + буфер, WorldPop 2023, 24 района
docker compose up -d db valhalla          # PostGIS + Valhalla (tiles се строят при първи старт)
docker compose run --rm etl python etl/audit.py            # одит → docs/audit_report.md
```

- Първото изтегляне е ~180 MB OSM (Geofabrik България, clip за София + буфер) и ~130 MB WorldPop (100 m, 2023, R2025A); файловете са в `data/` и не влизат в git.
- Valhalla строи tiles от `data/raw/osm/sofia.osm.pbf` при първи старт (няколко минути) и ги пази в том `valhalla_tiles`.
- Проверки:
  ```bash
  docker compose ps
  docker compose exec -T db psql -U twin -d twin -c "\dt"
  docker compose exec -T valhalla curl -sS -X POST http://localhost:8002/isochrone \
    -H 'Content-Type: application/json' \
    -d '{"locations":[{"lat":42.6977,"lon":23.3219}],"costing":"pedestrian","costing_options":{"pedestrian":{"walking_speed":4.5}},"contours":[{"time":5,"color":"ff0000"},{"time":10,"color":"00ff00"},{"time":15,"color":"0000ff"}],"polygons":true}'
  ```
- Районите са 24-те района на София (admin_level=6 от OSM, `data/processed/districts.geojson`); за реалните данни за площадките — `docs/audit_report.md`.

### Етап 2 — базов ETL

```bash
docker compose up -d db valhalla
docker compose run --rm etl python -m etl.pipeline all       # load → isochrones → access → candidates → kpis + verify
docker compose run --rm etl python -m pytest -q etl/tests    # нормализация, НСИ референция и качество на данните
```

- Отделни стъпки: `python -m etl.pipeline <load|isochrones|access|candidates|kpis|verify|all>`. `all` отнема ~3–4 минути (Valhalla изчислява 5517 изохрони за 1839 площадки + 250 кандидата).
- `load` изчиства и презарежда базовите таблици (идемпотентно); площадките се нормализират (район, собственост, площ, възрастови групи, оборудване), населението е WorldPop 2023 по 100 m клетки (само клетки с население > 0 в границите на районите).
- Резултат: `docs/baseline_report.md` (базови KPI за града и по райони, сравнение с НСИ 2021, средно време, необслужени територии, кандидати и допускания). Неуспешни Valhalla заявки (ако има) се записват в `data/processed/failures_*.json`.
- Допускания: пешеходна скорост 4.5 km/h; клетка е обслужена, ако центроидът ѝ е в изохрона ≤ T; кандидатите са ≥200 m от площадка и един от друг, прилепени към пътека, без OSM landuse/natural неподходящи зони; WorldPop е оценка, а не преброяване (виж забележката за районните разлики в доклада).

### Етап 3 — API и frontend

```bash
docker compose up -d --build api          # API + UI на http://localhost:8080
python3 scripts/check_api.py              # димни проверки на REST, OGC, статични файлове и Swagger
```

- **UI:** http://localhost:8080 (интерактивна карта с OSM растерен фон и площадки/райони от OGC API; клик върху площадка отваря нейния панел, а клик върху район или ред от таблицата избира района и показва неговите KPI; слой необслужени клетки ≤10 мин, градски и районни KPI за 5/10/15 мин, превключване на слоеве).
- **Swagger:** http://localhost:8080/swagger (договор: `docs/openapi.yaml`).
- **REST API:** `GET /api/health`, `GET /api/kpi` (град + 24 района, 5/10/15 мин, дялове за деца 0–14), `GET /api/playgrounds/{id}` (сурови + нормализирани атрибути, достъп 5/10/15 мин, критичност при 10 мин, разстояние до най-близката друга площадка).
- **OGC API – Features (Core + GeoJSON):** `/ogc` (landing), `/ogc/conformance`, `/ogc/collections`, `/ogc/collections/{id}` и `/ogc/collections/{id}/items` за колекциите `playgrounds` (1839), `districts` (24, с базови KPI) и `underserved-cells` (42 793 клетки без достъп ≤10 мин); параметри `limit` (1–50000, по подразбиране 100), `offset`, `bbox` (4 или 6 числа в CRS84), `f`; `self`/`next` връзки и единичен feature. CRS84 на изхода от EPSG:32635.
- **Архитектура:** multi-stage `api/Dockerfile` (Node 22 за frontend build → .NET SDK 10.0 → ASP.NET runtime 10.0); API сервира вградения `wwwroot`, без CORS; `api` зависи от здрав `db`; порт 8080 публичен.
- **Проверки:** `scripts/check_api.py` минава успешно (здраве, KPI, детайл, 400/404, бройки 1839/24/42793, пагинация, `bbox` 4/6, формати, статични файлове, Swagger). Ръчна проверка на OGC в QGIS остава за следващо потвърждение (QGIS не е наличен в средата).

### Етап 4 — Сценарии и препоръки

- **Сценарии:** `POST /api/scenarios/simulate` — промени `add` (lon/lat), `remove`/`close` (playgroundId); връща базови и сценарни KPI (град + 24 района, 5/10/15 мин), разлики по прагове (загубено/новодостъпно население и деца 0–14), приложените промени и GeoJSON на новите изохрони (CRS84) за `add`. `remove`/`close` се смятат в SQL върху `access` (без Valhalla); `add` вика Valhalla `/isochrone` и преобразува полигоните в EPSG:32635.
- **Препоръки:** `POST /api/recommendations` — greedy избор до N кандидата (по подразбиране 5) върху предварително изчислените `candidate_access`; тегла по подразбиране ΔPop 0.5 / ΔTime 0.2 / Equity 0.3 (по избор на потребителя), нормализирана сума, обяснение на български с реални числа и предупреждение, че предложенията не са проверени на терен. Без Valhalla.
- **UI за сценарии и препоръки:** панел „Сценарий (what-if)“ — добавяне на площадка с клик на картата, затваряне/премахване от панела на избрана площадка, списък на промените с възможност за махане, автоматично преизчисляване; таблица „Град: базово срещу сценарий“ (дял, Δ дял, Δ жители, Δ деца) и таблица по засегнати райони (10-мин базово → сценарий, Δ 5/10/15); новите изохрони се очертават в синьо, новите площадки са зелени, засегнатите — с червен кръг. Клик върху синя точка на площадка, лилаво препоръчано кръгче, зелено маркерче на добавена площадка или червен кръг на засегната площадка отваря информационна карта с детайли и действия (прилагане/премахване на промяна, отваряне на профила). Слоевете (райони, детски площадки, необслужени клетки) се управляват и описват чрез инфо-кнопка в десния край на картата. Панел „Препоръки“ — брой и тегла, класиран списък с обяснения, бутон „Приложи в сценария“ и предупреждение за теренна проверка. Базовите KPI остават непроменени (сценарият е отделно състояние).
- **Проверки:** `scripts/check_api.py` покрива и сценарии (remove/close, add, инварианти, валидация) и препоръки (брой, тегла, детерминираност, валидация), както и че новият UI е вграден в статичните файлове. UI потокът (препоръка → прилагане, добавяне с клик, затваряне, махане на промяна) е проверен в headless Chromium без конзолни грешки.

### Етап 5 — интеграция, тестове и измервания

```bash
docker compose run --rm etl python -m pytest -q etl/tests    # 6 unit + 8 data-quality теста
docker compose run --rm api-tests                            # 13 xUnit интеграционни теста (profile test)
python3 scripts/check_api.py                                 # smoke / договорни проверки
python3 scripts/bench_api.py                                 # измервания → docs/performance_report.md
bash scripts/check_clean_copy.sh                             # стартиране от чисто копие на HEAD
```

- **ETL тестове:** `etl/tests/test_normalize.py` (6 unit) и `etl/tests/test_data_quality.py` (8 теста срещу живата база: бройки, EPSG:32635/валидност/тип на геометриите, уникалност и метаданни на площадките, `dataset_meta`, съвпадение на районните суми с `pop_cell`, НСИ диапазон, 5/10/15-мин изохрони и `access` съдържание, ≥200 m кандидати, KPI монотонност и преизчисление от `access`). Общо **14 passed**.
- **API xUnit тестове:** нов проект `api.Tests/` + Compose сервиз `api-tests` (profile `test`, SDK образ, чака `/api/health`). Покрити са KPI/детайл/OGC/Swagger договори, инварианти на сценариите (remove не увеличава, add не намалява, close ≡ remove, дублирано remove е идемпотентно, remove+add не променя baseline, загубата при remove #1831 = criticality10, нови 5/10/15-мин изохрони при add, детерминираност без `timeStamp`, валидация), препоръки (класиране, тегла/брой, детерминираност, съвпадение на топ препоръката със сценарий add, валидация). **13 passed** за ~14 s.
- **Производителност:** `scripts/bench_api.py` измерва 11 случая (медиана след загрявка) и пише `docs/performance_report.md`. На WSL2/Docker (22.12.2026): `/api/kpi` 15 ms, UI начално зареждане 2.5 s, remove сценарий 1.4 s, add сценарий с Valhalla 1.4 s, препоръки 1.0 s, `underserved-cells` страница 1.2 s. Целите 5 s / 10 s / 15 s са изпълнени.
- **Чисто копие:** `scripts/check_clean_copy.sh` клонира HEAD във временна папка без `data/` и build артефакти, проверява `docker compose config`, билдва `etl` и пуска normalization тестовете, билдва и стартира `db` + `api` на алтернативни портове, проверява `/api/health`, UI HTML, Swagger, OGC landing и че свежата схема е инициализирана (0 площадки). За пълни анализи след това се пускат `fetch_data.py` и ETL (данните не са в git).
- **Документация:** пълният протокол за тестване и ръчните проверки е в [`docs/test_protocol.md`](docs/test_protocol.md); ръчната QGIS проверка на OGC остава за потвърждение (QGIS не е наличен в средата).

### Етап 6 — финална документация, презентация и замразяване

```bash
python3 scripts/check_api.py
docker compose run --rm etl python -m pytest -q etl/tests
docker compose run --rm api-tests
python3 scripts/bench_api.py
bash scripts/check_clean_copy.sh
```

- **Демо презентация:** [`docs/demo_presentation.pptx`](docs/demo_presentation.pptx) (генерирана чрез `scripts/create_presentation.py`).
- **Финализиране:** README, `STATUS.md`, `AGENTS.md` и `docs/test_protocol.md` са финализирани; кодът е замразен и отбелязан с таг `v1.0.0` (D4.1 код, D4.2 документация, D4.3 демо презентация).

## Данни и атрибуция

| Източник | Роля | Лиценз |
| --- | --- | --- |
| Sofia Urban Data (ОП Софияплан) | Площадки (към 18.04.2019) | CC BY 4.0 |
| OpenStreetMap | Пешеходна мрежа | ODbL, © OpenStreetMap contributors |
| WorldPop | Население по 100 m клетки (оценка) | според източника |
| НСИ | Валидация на населението по райони | публични данни |

Данните за площадките са снимка към **18.04.2019**; датите „актуализиран 2026“ на портала са CKAN метаданни, а не дата на съдържанието.

## Пътна карта

| Етап | Период | Очакван резултат |
| --- | --- | --- |
| 1 | 17.12 – 22.12.2026 | Docker Compose скелет, одит на данните, Valhalla tiles, PostGIS схема |
| 2 | 23.12.2026 – 02.01.2027 | ETL, население → клетки, изохрони, `access`, базови KPI, кандидати |
| 3 | 03.01 – 09.01.2027 | API (площадки, KPI, OGC API – Features), frontend карта и панели |
| 4 | 10.01 – 16.01.2027 | Сценарии (add/remove/close), Baseline \| Scenario, препоръки |
| 5 | 17.01 – 21.01.2027 | Интеграция, тестове, измервания, стабилна версия |
| 6 | 22.01 – 24.01.2027 | Документация, презентация и демонстрация |

## Структура на репозиторито

```
.
├── AGENTS.md                    # контекст и насоки за работа
├── STATUS.md                    # актуален статус на разработката (какво е готово / следва)
├── docs/
│   ├── D3_Implementation_Plan_Urban_Digital_Twin_revised.docx
│   ├── openapi.yaml             # договор REST + OGC API – Features + сценарии/препоръки
│   ├── audit_report.md          # одит на данните за площадките
│   ├── baseline_report.md       # базови KPI, сравнение с НСИ, кандидати
│   ├── test_protocol.md         # тестов протокол, инварианти, ръчни проверки
│   └── performance_report.md    # измерени времена срещу целите
├── data/                        # извън git: raw OSM/WorldPop, processed райони
├── db/init/001_schema.sql       # PostGIS схема
├── etl/                         # Python ETL: pipeline, load, valhalla, access, kpis, audit, tests, reference
├── api.Tests/                   # xUnit интеграционни тестове (Compose profile test)
├── scripts/fetch_data.py        # изтегляне/clip на OSM, WorldPop, райони
├── scripts/check_api.py         # HTTP димни проверки на API/OGC/UI
├── scripts/bench_api.py         # измерване на времената → docs/performance_report.md
├── scripts/check_clean_copy.sh  # стартиране от чисто копие на HEAD
├── valhalla/entrypoint.sh       # build на tiles + стартиране на Valhalla
├── docker-compose.yml           # db, valhalla, api, api-tests (profile), etl (profile)
├── api/                         # ASP.NET Core API + Dockerfile (REST, OGC, Swagger)
├── frontend/                    # React + TypeScript + Vite + MapLibre
└── README.md
```

## Документация

- Пълен план за архитектурата и реализацията: [`docs/D3_Implementation_Plan_Urban_Digital_Twin_revised.docx`](docs/D3_Implementation_Plan_Urban_Digital_Twin_revised.docx)
- Актуален статус на разработката: [`STATUS.md`](STATUS.md)
- Базови резултати от ETL: [`docs/baseline_report.md`](docs/baseline_report.md)
- Тестов протокол: [`docs/test_protocol.md`](docs/test_protocol.md)
- Производителност: [`docs/performance_report.md`](docs/performance_report.md)
- API договор (OpenAPI): [`docs/openapi.yaml`](docs/openapi.yaml)
- Контекст за разработка (стек, модел на данните, методология, график): [`AGENTS.md`](AGENTS.md)

## Екип

- **Нели Илиева** — архитектура и Backend/API (Docker Compose, ASP.NET Core, OGC API – Features)
- **Йоанна Стоева** — данни и PostGIS (ETL, схема, Valhalla, население)
- **Мартин Христов** — анализ, симулации и препоръки (`access`, KPI, сценарии, greedy алгоритъм)
- **Надежда Донева** — frontend/GIS визуализация и UX (React, MapLibre)

## Лиценз

Кодът е под **GNU GPL v3** (виж [`LICENSE`](LICENSE)). Данните запазват собствените си лицензи (CC BY 4.0 за Sofia Urban Data, ODbL за OpenStreetMap).
