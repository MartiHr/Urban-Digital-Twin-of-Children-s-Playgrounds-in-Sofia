import csv

import pytest

from etl.common import NSI_CSV, connect

EXPECTED_COUNTS = {
    "playground": 1839,
    "district": 24,
    "pop_cell": 73846,
    "isochrone": 5517,
    "access": 636564,
    "candidate": 250,
    "candidate_access": 64408,
    "kpi_baseline": 75,
    "dataset_meta": 4,
}

GEOMETRY_TABLES = {
    "playground": "POINT",
    "district": "MULTIPOLYGON",
    "pop_cell": "POINT",
    "isochrone": "MULTIPOLYGON",
    "candidate": "POINT",
}


@pytest.fixture(scope="module")
def conn():
    try:
        connection = connect()
    except Exception as exc:  # pragma: no cover - environment guard
        pytest.skip(f"database not available: {exc}")
    yield connection
    connection.close()


def scalar(conn, sql, params=None):
    with conn.cursor() as cur:
        cur.execute(sql, params)
        row = cur.fetchone()
        return row[0] if row else None


def test_expected_row_counts(conn):
    for table, expected in EXPECTED_COUNTS.items():
        assert scalar(conn, f"SELECT count(*) FROM {table}") == expected, table


def test_geometries_have_epsg32635_and_are_valid(conn):
    for table, expected_type in GEOMETRY_TABLES.items():
        assert (
            scalar(conn, f"SELECT count(*) FROM {table} WHERE ST_SRID(geom) <> 32635")
            == 0
        ), f"{table}: unexpected SRID"
        assert (
            scalar(
                conn,
                f"SELECT count(*) FROM {table} WHERE geom IS NULL OR ST_IsEmpty(geom)",
            )
            == 0
        ), f"{table}: empty geometry"
        assert (
            scalar(conn, f"SELECT count(*) FROM {table} WHERE NOT ST_IsValid(geom)")
            == 0
        ), f"{table}: invalid geometry"
        assert (
            scalar(
                conn,
                f"SELECT count(*) FROM {table} WHERE GeometryType(geom) <> %s",
                (expected_type,),
            )
            == 0
        ), f"{table}: unexpected geometry type"


def test_playgrounds_unique_and_real(conn):
    assert scalar(conn, "SELECT count(DISTINCT source_id) FROM playground") == 1839
    assert (
        scalar(
            conn,
            """
            SELECT count(*) FROM playground
            WHERE source <> 'Sofia Urban Data'
               OR data_origin <> 'real'
               OR district_id IS NULL
               OR source_date <> DATE '2019-04-18'
            """,
        )
        == 0
    )


def test_dataset_metadata(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT source, licence, source_date FROM dataset_meta")
        rows = cur.fetchall()
    assert {row[0] for row in rows} == {
        "Sofia Urban Data",
        "OpenStreetMap",
        "WorldPop",
        "NSI",
    }
    assert all(row[1] and row[2] for row in rows)


def test_population_cells_match_district_totals(conn):
    assert (
        scalar(
            conn,
            """
            SELECT count(*)
            FROM district d
            LEFT JOIN (
                SELECT district_id,
                       round(sum(pop_total))::int AS pop,
                       round(sum(pop_child_0_14))::int AS child
                FROM pop_cell
                GROUP BY district_id
            ) s ON s.district_id = d.id
            WHERE d.pop_total IS DISTINCT FROM s.pop
               OR d.pop_child IS DISTINCT FROM s.child
            """,
        )
        == 0
    )
    total_pop = scalar(conn, "SELECT sum(pop_total) FROM pop_cell")
    with open(NSI_CSV, encoding="utf-8") as handle:
        nsi_total = sum(int(row["population_2021"]) for row in csv.DictReader(handle))
    assert 1.0 < total_pop / nsi_total < 1.15


def test_isochrones_cover_all_playgrounds_and_access_is_contained(conn):
    assert (
        scalar(
            conn,
            """
            SELECT count(*) FROM (
                SELECT p.id
                FROM playground p
                LEFT JOIN isochrone i ON i.playground_id = p.id
                GROUP BY p.id
                HAVING count(i.minutes) <> 3
                    OR count(DISTINCT i.minutes) <> 3
                    OR min(i.minutes) <> 5
                    OR max(i.minutes) <> 15
            ) x
            """,
        )
        == 0
    )
    assert (
        scalar(
            conn,
            """
            SELECT count(*)
            FROM access a
            JOIN pop_cell pc ON pc.id = a.cell_id
            JOIN isochrone i
              ON i.playground_id = a.playground_id
             AND i.minutes = a.minutes
            WHERE NOT ST_Contains(i.geom, pc.geom)
            """,
        )
        == 0
    )


def test_candidates_are_valid_and_away_from_playgrounds(conn):
    assert (
        scalar(
            conn,
            """
            SELECT count(*)
            FROM candidate c
            WHERE EXISTS (
                SELECT 1 FROM playground p
                WHERE ST_DWithin(c.geom, p.geom, 199.9)
            )
            """,
        )
        == 0
    )


def test_kpi_baseline_is_complete_and_consistent(conn):
    assert scalar(conn, "SELECT count(DISTINCT scope) FROM kpi_baseline") == 25
    assert (
        scalar(
            conn,
            """
            SELECT count(*) FROM (
                SELECT scope FROM kpi_baseline GROUP BY scope HAVING count(*) <> 3
            ) x
            """,
        )
        == 0
    )
    assert (
        scalar(
            conn,
            """
            SELECT count(*) FROM kpi_baseline
            WHERE share IS NULL OR share < 0 OR share > 1
               OR covered_pop < 0 OR covered_child < 0
            """,
        )
        == 0
    )
    assert (
        scalar(
            conn,
            """
            SELECT count(*)
            FROM kpi_baseline a
            JOIN kpi_baseline b
              ON a.scope = b.scope AND a.minutes = 5 AND b.minutes = 10
            WHERE a.covered_pop > b.covered_pop + 1e-6
               OR a.covered_child > b.covered_child + 1e-6
            """,
        )
        == 0
    )
    assert (
        scalar(
            conn,
            """
            SELECT count(*)
            FROM kpi_baseline a
            JOIN kpi_baseline b
              ON a.scope = b.scope AND a.minutes = 10 AND b.minutes = 15
            WHERE a.covered_pop > b.covered_pop + 1e-6
               OR a.covered_child > b.covered_child + 1e-6
            """,
        )
        == 0
    )
    with conn.cursor() as cur:
        cur.execute(
            "SELECT minutes, covered_pop FROM kpi_baseline WHERE scope = 'city' ORDER BY minutes"
        )
        city_kpi = {int(row[0]): float(row[1]) for row in cur.fetchall()}
        cur.execute(
            """
            SELECT t.minutes, sum(pc.pop_total)
            FROM pop_cell pc
            JOIN (
                SELECT cell_id, min(minutes) AS minutes
                FROM access
                GROUP BY cell_id
            ) t ON t.cell_id = pc.id
            GROUP BY t.minutes
            """
        )
        by_minimum = {int(row[0]): float(row[1]) for row in cur.fetchall()}
    covered = 0.0
    for threshold in (5, 10, 15):
        covered += by_minimum.get(threshold, 0.0)
        assert abs(city_kpi[threshold] - covered) < 0.01
