# Urban Digital Twin of Children’s Playgrounds in Sofia

Аналитичен (data-driven) дигитален двойник на детските площадки в Столична община: оценка на пешеходна достъпност, симулация на сценарии и обосновани препоръки за нови локации.

> **Статус:** Етап 1 — инфраструктурен скелет: Docker Compose (PostGIS + Valhalla), схема на базата, одит на данните, изтегляне и подготовка на OSM/WorldPop/райони. API и frontend предстоят по етапите по-долу.

## За проекта

Проектът изгражда цифров двойник на **1839 детски площадки** в София. Всяка площадка е цифров обект със статични свойства, изчислени показатели за достъпност и сценарийни състояния, свързан с пешеходната мрежа и с населението. Двойникът е **аналитичен**, а не в реално време: актуалността идва от периодичен импорт на данни, а динамичните състояния се задават чрез потребителски сценарии.

Системата отговаря на четири въпроса:

1. Къде са площадките и какви са характеристиките им?
2. Колко жители и деца на 0–14 г. достигат пеша до площадка за 5, 10 и 15 минути?
3. Кои райони са недостатъчно обслужени?
4. Какво се променя при даден сценарий и къде нова площадка би дала най-голяма полза?

## Планирана архитектура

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

## Стартиране (Етап 1)

Изисквания: Docker Desktop с Docker Compose v2. Командите се изпълняват от корена на репото.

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
├── docs/
│   ├── D3_Implementation_Plan_Urban_Digital_Twin_revised.docx
│   └── audit_report.md          # одит на данните за площадките
├── data/                        # извън git: raw OSM/WorldPop, processed райони
├── db/init/001_schema.sql       # PostGIS схема
├── etl/                         # Python ETL (Dockerfile, audit.py)
├── scripts/fetch_data.py        # изтегляне/clip на OSM, WorldPop, райони
├── valhalla/entrypoint.sh       # build на tiles + стартиране на Valhalla
├── docker-compose.yml           # db, valhalla, etl (profile)
├── api/                         # предстои (ASP.NET Core)
├── frontend/                    # предстои (React + MapLibre)
└── README.md
```

## Документация

- Пълен план за архитектурата и реализацията: [`docs/D3_Implementation_Plan_Urban_Digital_Twin_revised.docx`](docs/D3_Implementation_Plan_Urban_Digital_Twin_revised.docx)
- Контекст за разработка (стек, модел на данните, методология, график): [`AGENTS.md`](AGENTS.md)

## Екип

- **Нели Илиева** — архитектура и Backend/API (Docker Compose, ASP.NET Core, OGC API – Features)
- **Йоанна Стоева** — данни и PostGIS (ETL, схема, Valhalla, население)
- **Мартин Христов** — анализ, симулации и препоръки (`access`, KPI, сценарии, greedy алгоритъм)
- **Надежда Донева** — frontend/GIS визуализация и UX (React, MapLibre)

## Лиценз

Кодът е под **GNU GPL v3** (виж [`LICENSE`](LICENSE)). Данните запазват собствените си лицензи (CC BY 4.0 за Sofia Urban Data, ODbL за OpenStreetMap).
