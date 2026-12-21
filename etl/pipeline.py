import argparse
import json
import time

from .access import build_access, build_candidates, build_isochrones
from .common import ISOCHRONE_MINUTES, connect
from .kpis import build_kpis
from .load import (
    load_baseline,
    load_districts,
    load_playgrounds,
    load_population,
    reset_baseline,
    upsert_dataset_meta,
)


def step_load(conn):
    started = time.time()
    reset_baseline(conn)
    upsert_dataset_meta(conn)
    load_districts(conn)
    load_playgrounds(conn)
    load_population(conn)
    print(f"load finished in {time.time() - started:.1f}s")


def step_isochrones(conn):
    started = time.time()
    stats = build_isochrones(conn)
    print(f"isochrones finished in {time.time() - started:.1f}s {json.dumps({k: v for k, v in stats.items() if k != 'failures'})}")


def step_access(conn):
    started = time.time()
    build_access(conn)
    print(f"access finished in {time.time() - started:.1f}s")


def step_candidates(conn):
    started = time.time()
    stats = build_candidates(conn)
    print(f"candidates finished in {time.time() - started:.1f}s {json.dumps(stats)}")


def step_kpis(conn):
    started = time.time()
    summary = build_kpis(conn)
    print(f"kpis finished in {time.time() - started:.1f}s {json.dumps(summary, ensure_ascii=False, default=str)}")


def verify(conn):
    errors = []
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM district")
        if cur.fetchone()[0] != 24:
            errors.append("district count != 24")
        cur.execute("SELECT count(*) FROM playground")
        playground_count = cur.fetchone()[0]
        if playground_count != 1839:
            errors.append(f"playground count = {playground_count}, expected 1839")
        cur.execute("SELECT count(*) FROM playground WHERE district_id IS NULL OR NOT ST_IsValid(geom)")
        if cur.fetchone()[0] != 0:
            errors.append("playgrounds with null district or invalid geometry")
        cur.execute("SELECT count(*) FROM pop_cell WHERE pop_total < 0 OR pop_child_0_14 < 0")
        if cur.fetchone()[0] != 0:
            errors.append("negative population in pop_cell")
        cur.execute("SELECT count(*) FROM pop_cell WHERE district_id IS NULL")
        if cur.fetchone()[0] != 0:
            errors.append("pop_cell rows without district")
        cur.execute("SELECT count(*) FROM isochrone WHERE NOT ST_IsValid(geom)")
        invalid_iso = cur.fetchone()[0]
        if invalid_iso:
            errors.append(f"{invalid_iso} invalid isochrones")
        cur.execute("SELECT count(*) FROM isochrone")
        iso_count = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM access")
        access_count = cur.fetchone()[0]
        if access_count == 0:
            errors.append("access table is empty")
        cur.execute(
            """
            WITH cell_min AS (
                SELECT cell_id, MIN(minutes) AS minutes FROM access GROUP BY cell_id
            )
            SELECT t.minutes, SUM(c.pop_total)
            FROM pop_cell c
            JOIN cell_min cm ON cm.cell_id = c.id
            CROSS JOIN (VALUES (5), (10), (15)) AS t(minutes)
            WHERE cm.minutes <= t.minutes
            GROUP BY t.minutes
            ORDER BY t.minutes
            """
        )
        computed = {int(minutes): float(pop) for minutes, pop in cur.fetchall()}
        cur.execute("SELECT minutes, covered_pop, share FROM kpi_baseline WHERE scope = 'city' ORDER BY minutes")
        kpi_rows = cur.fetchall()
        kpi = {int(minutes): (float(pop), float(share)) for minutes, pop, share in kpi_rows}
        for minutes in ISOCHRONE_MINUTES:
            computed_pop = computed.get(minutes, 0.0)
            kpi_pop = kpi.get(minutes, (None, None))[0]
            if kpi_pop is None:
                errors.append(f"missing city KPI for {minutes} min")
                continue
            if abs(computed_pop - kpi_pop) > 0.5:
                errors.append(f"KPI mismatch at {minutes} min: {kpi_pop} vs {computed_pop}")
            for delta in (5, 10):
                next_minutes = minutes + delta
                if next_minutes in kpi and kpi[next_minutes][0] < kpi_pop - 0.5:
                    errors.append(f"KPI not monotonic: {minutes} -> {next_minutes}")
        cur.execute("SELECT count(*) FROM kpi_baseline WHERE share < 0 OR share > 1.000001")
        if cur.fetchone()[0] != 0:
            errors.append("KPI share outside [0,1]")
        cur.execute("SELECT count(*) FROM kpi_baseline")
        kpi_count = cur.fetchone()[0]
    print(
        f"verify: playgrounds={playground_count}, isochrones={iso_count}, access={access_count}, kpi_rows={kpi_count}"
    )
    if errors:
        for error in errors:
            print(f"VERIFY ERROR: {error}")
        raise SystemExit(1)
    print("verify: OK")


STEPS = {
    "load": step_load,
    "isochrones": step_isochrones,
    "access": step_access,
    "candidates": step_candidates,
    "kpis": step_kpis,
    "verify": lambda conn: verify(conn),
}


def main():
    parser = argparse.ArgumentParser(description="Sofia playground digital twin ETL pipeline")
    parser.add_argument(
        "step",
        choices=list(STEPS) + ["all"],
        help="pipeline step to run",
    )
    args = parser.parse_args()

    conn = connect()
    try:
        if args.step == "all":
            for name in ("load", "isochrones", "access", "candidates", "kpis"):
                print(f"=== {name} ===", flush=True)
                STEPS[name](conn)
            print("=== verify ===", flush=True)
            verify(conn)
        else:
            STEPS[args.step](conn)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
