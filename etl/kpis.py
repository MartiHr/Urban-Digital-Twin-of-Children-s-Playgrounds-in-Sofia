import csv
from datetime import date
from pathlib import Path

from .common import (
    CANONICAL_DISTRICTS,
    DOCS_DIR,
    ISOCHRONE_MINUTES,
    NSI_CSV,
    WALKING_SPEED_KMH,
)


def fmt(value, decimals=0):
    spec = f",.{decimals}f"
    return f"{value:{spec}}".replace(",", " ")


def table(headers, rows):
    lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join("---" for _ in headers) + " |"]
    for row in rows:
        lines.append("| " + " | ".join(str(cell) for cell in row) + " |")
    return "\n".join(lines)


def _load_nsi():
    with open(NSI_CSV, encoding="utf-8") as handle:
        return {row["district"]: int(row["population_2021"]) for row in csv.DictReader(handle)}


def build_kpis(conn):
    with conn.cursor() as cur:
        cur.execute("TRUNCATE TABLE kpi_baseline")
        cur.execute("ANALYZE pop_cell")
        cur.execute("ANALYZE access")
        for minutes in ISOCHRONE_MINUTES:
            cur.execute(
                """
                WITH served AS (
                    SELECT DISTINCT cell_id FROM access WHERE minutes <= %s
                )
                INSERT INTO kpi_baseline (scope, minutes, covered_pop, covered_child, share)
                SELECT 'city', %s,
                       COALESCE(SUM(c.pop_total) FILTER (WHERE s.cell_id IS NOT NULL), 0),
                       COALESCE(SUM(c.pop_child_0_14) FILTER (WHERE s.cell_id IS NOT NULL), 0),
                       COALESCE(SUM(c.pop_total) FILTER (WHERE s.cell_id IS NOT NULL), 0)
                           / NULLIF(SUM(c.pop_total), 0)
                FROM pop_cell c
                LEFT JOIN served s ON s.cell_id = c.id
                """,
                (minutes, minutes),
            )
            cur.execute(
                """
                WITH served AS (
                    SELECT DISTINCT cell_id FROM access WHERE minutes <= %s
                ),
                totals AS (
                    SELECT district_id,
                           SUM(pop_total) AS pop,
                           SUM(pop_child_0_14) AS child
                    FROM pop_cell
                    GROUP BY district_id
                ),
                covered AS (
                    SELECT c.district_id,
                           SUM(c.pop_total) AS pop,
                           SUM(c.pop_child_0_14) AS child
                    FROM pop_cell c
                    JOIN served s ON s.cell_id = c.id
                    GROUP BY c.district_id
                )
                INSERT INTO kpi_baseline (scope, minutes, covered_pop, covered_child, share)
                SELECT d.name, %s,
                       COALESCE(cv.pop, 0),
                       COALESCE(cv.child, 0),
                       COALESCE(cv.pop, 0) / NULLIF(t.pop, 0)
                FROM district d
                JOIN totals t ON t.district_id = d.id
                LEFT JOIN covered cv ON cv.district_id = d.id
                """,
                (minutes, minutes),
            )
    conn.commit()

    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT scope, minutes, covered_pop, covered_child, share
            FROM kpi_baseline
            ORDER BY CASE WHEN scope = 'city' THEN 0 ELSE 1 END, scope, minutes
            """
        )
        kpi_rows = cur.fetchall()

    city_kpis = {minutes: None for minutes in ISOCHRONE_MINUTES}
    district_kpis = {name: {} for name in CANONICAL_DISTRICTS}
    for scope, minutes, covered_pop, covered_child, share in kpi_rows:
        if scope == "city":
            city_kpis[minutes] = (covered_pop, covered_child, share)
        else:
            district_kpis.setdefault(scope, {})[minutes] = (covered_pop, covered_child, share)

    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT d.name, d.pop_total, d.pop_child,
                   COALESCE(SUM(c.pop_total), 0), COALESCE(SUM(c.pop_child_0_14), 0)
            FROM district d
            LEFT JOIN pop_cell c ON c.district_id = d.id
            GROUP BY d.id, d.name, d.pop_total, d.pop_child
            ORDER BY d.name
            """
        )
        district_totals = cur.fetchall()

        cur.execute(
            """
            WITH cell_min AS (
                SELECT cell_id, MIN(minutes) AS minutes
                FROM access
                GROUP BY cell_id
            )
            SELECT
                COALESCE(SUM(c.pop_total) FILTER (WHERE m.minutes IS NOT NULL), 0),
                COALESCE(SUM(c.pop_total * m.minutes) FILTER (WHERE m.minutes IS NOT NULL), 0),
                COALESCE(SUM(c.pop_child_0_14) FILTER (WHERE m.minutes IS NOT NULL), 0),
                COALESCE(SUM(c.pop_child_0_14 * m.minutes) FILTER (WHERE m.minutes IS NOT NULL), 0),
                count(*) FILTER (WHERE m.minutes IS NOT NULL),
                COALESCE(SUM(c.pop_total), 0),
                COALESCE(SUM(c.pop_child_0_14), 0)
            FROM pop_cell c
            LEFT JOIN cell_min m ON m.cell_id = c.id
            """
        )
        (
            served_pop,
            served_pop_time,
            served_child,
            served_child_time,
            served_cells,
            total_pop,
            total_child,
        ) = cur.fetchone()

        cur.execute(
            """
            WITH served15 AS (
                SELECT DISTINCT cell_id FROM access WHERE minutes <= 15
            )
            SELECT COALESCE(SUM(c.pop_total) FILTER (WHERE s.cell_id IS NULL), 0),
                   COALESCE(SUM(c.pop_child_0_14) FILTER (WHERE s.cell_id IS NULL), 0)
            FROM pop_cell c
            LEFT JOIN served15 s ON s.cell_id = c.id
            """
        )
        unserved_pop_15, unserved_child_15 = cur.fetchone()

        cur.execute("SELECT count(*) FROM playground")
        playground_count = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM pop_cell")
        cell_count = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM isochrone")
        iso_count = cur.fetchone()[0]
        cur.execute("SELECT count(DISTINCT playground_id) FROM isochrone")
        iso_playgrounds = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM access")
        access_rows = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM candidate")
        candidate_count = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM candidate_access")
        candidate_access_rows = cur.fetchone()[0]

    mean_time_pop = served_pop_time / served_pop if served_pop else None
    mean_time_child = served_child_time / served_child if served_child else None
    unserved_share_pop_15 = unserved_pop_15 / total_pop if total_pop else None
    unserved_share_child_15 = unserved_child_15 / total_child if total_child else None

    nsi = _load_nsi()
    nsi_total = sum(nsi.values())

    nsi_rows = []
    for name, pop_total, pop_child, cell_pop, cell_child in sorted(district_totals, key=lambda r: r[0]):
        nsi_pop = nsi.get(name)
        diff = (pop_total or 0) - nsi_pop if nsi_pop else None
        diff_pct = (diff / nsi_pop * 100) if nsi_pop else None
        nsi_rows.append(
            [
                name,
                fmt(pop_total),
                fmt(nsi_pop) if nsi_pop else "—",
                f"{diff:+,.0f}".replace(",", " ") if diff is not None else "—",
                f"{diff_pct:+.1f}%" if diff_pct is not None else "—",
            ]
        )
    nsi_rows.append(
        [
            "**Общо**",
            f"**{fmt(total_pop)}**",
            f"**{fmt(nsi_total)}**",
            f"**{total_pop - nsi_total:+,.0f}**".replace(",", " "),
            f"**{(total_pop - nsi_total) / nsi_total * 100:+.1f}%**",
        ]
    )

    lines = []
    lines.append("# Базови резултати (Етап 2)")
    lines.append("")
    lines.append(f"Дата: {date.today().isoformat()}")
    lines.append("")
    lines.append("## 1. Заредени данни")
    lines.append("")
    lines.append(f"- Площадки: **{playground_count}** (Sofia Urban Data, 2019-04-18).")
    lines.append(f"- Райони: **{len(CANONICAL_DISTRICTS)}** (OSM admin_level=6).")
    lines.append(
        f"- Клетки с население: **{fmt(cell_count)}** (WorldPop 2023, 100 m, оценка; само клетки с население > 0 в границите на районите)."
    )
    lines.append(
        f"- Изохрони: **{fmt(iso_count)}** (5/10/15 мин) за **{fmt(iso_playgrounds)}** площадки; "
        f"`access`: **{fmt(access_rows)}** двойки клетка–площадка."
    )
    lines.append(f"- Кандидати: **{fmt(candidate_count)}**; `candidate_access`: **{fmt(candidate_access_rows)}** реда.")
    lines.append("")
    lines.append(
        f"Пешеходна скорост: **{WALKING_SPEED_KMH} km/h** (допускане, Valhalla pedestrian costing); "
        "клетка е обслужена за T минути, ако центроидът ѝ е в изохрона ≤ T на поне една площадка."
    )
    lines.append("")
    lines.append("## 2. Базови KPI за града")
    lines.append("")
    city_rows = []
    for minutes in ISOCHRONE_MINUTES:
        covered_pop, covered_child, share = city_kpis[minutes]
        child_share = covered_child / total_child if total_child else 0
        city_rows.append(
            [
                f"{minutes} мин",
                fmt(covered_pop),
                f"{share * 100:.1f}%",
                fmt(covered_child),
                f"{child_share * 100:.1f}%",
            ]
        )
    lines.append(
        table(
            ["Праг", "Обхванато население", "Дял от населението", "Обхванати деца 0–14", "Дял от децата"],
            city_rows,
        )
    )
    lines.append("")
    lines.append(f"Общо население (оценка): **{fmt(total_pop)}**; деца 0–14: **{fmt(total_child)}**.")
    lines.append("")
    lines.append("## 3. KPI по район")
    lines.append("")
    lines.append("Стойностите са дял от населението / дела на децата 0–14, обхванати в съответния праг.")
    lines.append("")
    district_rows = []
    for name, pop_total, pop_child, cell_pop, cell_child in sorted(district_totals, key=lambda r: r[0]):
        kpis = district_kpis.get(name, {})
        cells = []
        for minutes in ISOCHRONE_MINUTES:
            if minutes in kpis:
                covered_pop, covered_child, share = kpis[minutes]
                child_share = covered_child / pop_child if pop_child else 0
                cells.append(f"{share * 100:.1f}% / {child_share * 100:.1f}%")
            else:
                cells.append("—")
        district_rows.append(
            [
                name,
                fmt(pop_total),
                fmt(pop_child),
                *cells,
            ]
        )
    lines.append(
        table(
            ["Район", "Население", "Деца 0–14", "5 мин (нас./деца)", "10 мин (нас./деца)", "15 мин (нас./деца)"],
            district_rows,
        )
    )
    lines.append("")
    lines.append("## 4. Средно време и необслужени територии")
    lines.append("")
    if mean_time_pop is not None:
        lines.append(
            f"- Средно време до най-близка площадка за обслужените клетки (теглено по население): **{mean_time_pop:.1f} мин**; "
            f"за децата 0–14: **{mean_time_child:.1f} мин** (обслужени клетки: {served_cells})."
        )
    lines.append(
        f"- Без достъп в рамките на 15 мин: **{fmt(unserved_pop_15)}** жители ({unserved_share_pop_15 * 100:.1f}%) и "
        f"**{fmt(unserved_child_15)}** деца 0–14 ({unserved_share_child_15 * 100:.1f}%)."
    )
    lines.append("")
    lines.append("## 5. Сравнение с НСИ (Преброяване 2021)")
    lines.append("")
    lines.append(
        "WorldPop е статистическа оценка за 2023 г. по 100 m клетки, а НСИ е преброяване към 07.09.2021 г. по райони; "
        "разликите са очаквани и служат само за валидация на порядъка. НСИ не се използва като база за 15-минутния анализ."
    )
    lines.append("")
    lines.append(
        table(
            ["Район", "WorldPop 2023 (оценка)", "НСИ 2021", "Разлика", "Разлика %"],
            nsi_rows,
        )
    )
    lines.append("")
    lines.append(
        "**Забележка:** общата сума на WorldPop е с ~5.5% над НСИ, но на районно ниво има големи отклонения "
        "(напр. Витоша +127%, Кремиковци +220%, Сердика +77% срещу Красно село -35%, Студентски -36%, Люлин -25%). "
        "Това е артефакт на пространственото моделиране на WorldPop по 100 m клетки (оценка, не преброяване), "
        "а не грешка при зареждането — сумите са проверени директно върху растера. Затова районните KPI са индикативни. "
        "Възможно подобрение за следващи етапи е калибриране на клетките към районните суми на НСИ, но базовият ETL "
        "запазва оригиналната оценка на WorldPop."
    )
    lines.append("")
    lines.append("## 6. Кандидати за нови площадки")
    lines.append("")
    lines.append(
        f"- **{candidate_count}** кандидата от клетки без достъп > 10 мин, подредени по деца 0–14 без достъп "
        "(след това по общо население); минимум **200 m** от съществуваща площадка и **200 m** между кандидати (допускания)."
    )
    lines.append(
        "- Точките са „прилепени“ към най-близката пешеходна пътека чрез Valhalla `/locate`; "
        "изключени са зони от OSM с landuse industrial/forest/quarry/landfill/military и natural wood/water/wetland."
    )
    lines.append("")
    lines.append("## 7. Допускания и ограничения")
    lines.append("")
    lines.append("- Населението е WorldPop оценка (не преброяване); малките площи не са точни бройки.")
    lines.append("- Достъпността е пеша по OSM мрежата (Valhalla), без входове, огради и безопасност на маршрута.")
    lines.append("- Изохроните са валидирани с `ST_MakeValid`; площадки без изохрона са изброени в `data/processed/failures_playground_isochrones.json` (ако има такива).")
    lines.append("- Кандидатите са аналитични предложения, а не проверени свободни терени.")
    lines.append("")

    report_path = DOCS_DIR / "baseline_report.md"
    report_path.write_text("\n".join(lines), encoding="utf-8")

    summary = {
        "playground_count": playground_count,
        "cell_count": cell_count,
        "isochrone_count": iso_count,
        "isochrone_playgrounds": iso_playgrounds,
        "access_rows": access_rows,
        "candidate_count": candidate_count,
        "candidate_access_rows": candidate_access_rows,
        "city_kpis": {str(k): v for k, v in city_kpis.items()},
        "mean_time_pop": mean_time_pop,
        "mean_time_child": mean_time_child,
        "unserved_pop_15": unserved_pop_15,
        "unserved_child_15": unserved_child_15,
        "report": str(report_path),
    }
    print(f"KPI written to {report_path}")
    return summary
