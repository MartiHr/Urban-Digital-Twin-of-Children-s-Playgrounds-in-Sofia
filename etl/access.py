import json
import math
import os
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import shapely
from pyproj import Transformer
from shapely.geometry import shape
from shapely.strtree import STRtree

from .common import (
    DATA_DIR,
    ISOCHRONE_WORKERS,
    ISOCHRONE_MINUTES,
    OSM_SOFIA_PBF,
    VALHALLA_URL,
)
from .valhalla import batch_isochrones, locate_nearest

MIN_CANDIDATE_DISTANCE_M = 200.0
MIN_CANDIDATE_SPACING_M = 200.0
MAX_CANDIDATES = int(os.environ.get("MAX_CANDIDATES", "250"))
CANDIDATE_POOL_LIMIT = 20000

UNSUITABLE_LANDUSE = {
    "industrial",
    "forest",
    "quarry",
    "landfill",
    "military",
    "railway",
    "reservoir",
    "basin",
    "port",
}
UNSUITABLE_NATURAL = {"wood", "water", "wetland"}

ISOCHRONE_INSERT_SQL = """
INSERT INTO isochrone (playground_id, minutes, geom)
SELECT %s, %s, g.geom
FROM (
    SELECT ST_Multi(
        ST_CollectionExtract(
            ST_MakeValid(
                ST_Transform(
                    ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326),
                    32635
                )
            ),
            3
        )
    ) AS geom
) g
WHERE NOT ST_IsEmpty(g.geom)
"""


def _write_failures(name, failures):
    if not failures:
        return
    path = DATA_DIR / "processed" / f"failures_{name}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(failures, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{name}: failures written to {path}")


def build_isochrones(conn):
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id,
                   ST_X(ST_Transform(geom, 4326)),
                   ST_Y(ST_Transform(geom, 4326))
            FROM playground
            ORDER BY id
            """
        )
        playgrounds = cur.fetchall()
        cur.execute("TRUNCATE TABLE isochrone")
    conn.commit()

    locations = [(pid, lat, lon) for pid, lon, lat in playgrounds]
    results, failures = batch_isochrones(locations, workers=ISOCHRONE_WORKERS, label="playground isochrones")
    rows = []
    for pid, contours in results.items():
        for minutes in ISOCHRONE_MINUTES:
            rows.append((pid, minutes, json.dumps(contours[minutes], ensure_ascii=False)))
    with conn.cursor() as cur:
        cur.executemany(ISOCHRONE_INSERT_SQL, rows)
    conn.commit()
    _write_failures("playground_isochrones", failures)

    with conn.cursor() as cur:
        cur.execute("SELECT count(*), count(DISTINCT playground_id) FROM isochrone")
        iso_count, iso_playgrounds = cur.fetchone()
    print(
        f"playground isochrones: {iso_count} polygons for {iso_playgrounds} playgrounds; "
        f"failures: {len(failures)}"
    )
    return {
        "isochrones": iso_count,
        "playgrounds_with_isochrones": iso_playgrounds,
        "failures": failures,
    }


def build_access(conn):
    started = time.time()
    with conn.cursor() as cur:
        cur.execute("TRUNCATE TABLE access")
        cur.execute("ANALYZE pop_cell")
        cur.execute("ANALYZE isochrone")
        cur.execute(
            """
            INSERT INTO access (cell_id, playground_id, minutes)
            SELECT c.id, i.playground_id, MIN(i.minutes)
            FROM isochrone i
            JOIN pop_cell c
              ON c.geom && i.geom
             AND ST_Contains(i.geom, c.geom)
            GROUP BY c.id, i.playground_id
            """
        )
        cur.execute("ANALYZE access")
    conn.commit()

    stats = {}
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM access")
        stats["access_rows"] = cur.fetchone()[0]
        for minutes in ISOCHRONE_MINUTES:
            cur.execute(
                "SELECT count(DISTINCT cell_id) FROM access WHERE minutes <= %s",
                (minutes,),
            )
            stats[f"cells_within_{minutes}"] = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM pop_cell")
        stats["pop_cells"] = cur.fetchone()[0]
    print(
        f"access table: {stats['access_rows']} cell-playground pairs "
        f"(cells covered 5/10/15 min: "
        f"{stats['cells_within_5']}/{stats['cells_within_10']}/{stats['cells_within_15']} "
        f"of {stats['pop_cells']}) in {time.time() - started:.1f}s"
    )
    return stats


def _load_unsuitable_polygons():
    if not OSM_SOFIA_PBF.exists():
        print("candidates: OSM extract missing, skipping land-use filter")
        return None
    started = time.time()
    with tempfile.TemporaryDirectory() as tmp:
        pbf = Path(tmp) / "landuse.pbf"
        geojson = Path(tmp) / "landuse.geojson"
        subprocess.run(
            [
                "osmium",
                "tags-filter",
                str(OSM_SOFIA_PBF),
                "w/landuse",
                "r/landuse",
                "w/natural",
                "r/natural",
                "--overwrite",
                "-o",
                str(pbf),
            ],
            check=True,
        )
        subprocess.run(
            [
                "osmium",
                "export",
                str(pbf),
                "--geometry-types=polygon",
                "--overwrite",
                "-o",
                str(geojson),
            ],
            check=True,
        )
        with open(geojson, encoding="utf-8") as handle:
            data = json.load(handle)
    polygons = []
    for feature in data["features"]:
        props = feature.get("properties") or {}
        landuse = str(props.get("landuse") or "").casefold()
        natural = str(props.get("natural") or "").casefold()
        if landuse in UNSUITABLE_LANDUSE or natural in UNSUITABLE_NATURAL:
            geom = shape(feature["geometry"])
            if not geom.is_empty:
                polygons.append(geom)
    tree = STRtree(polygons)
    print(
        f"candidates: loaded {len(polygons)} unsuitable land-use polygons "
        f"in {time.time() - started:.1f}s"
    )
    return tree


def _nearest_playground_distance(conn, x, y):
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT ST_Distance(
                p.geom,
                ST_SetSRID(ST_MakePoint(%s, %s), 32635)
            )
            FROM playground p
            ORDER BY p.geom <-> ST_SetSRID(ST_MakePoint(%s, %s), 32635)
            LIMIT 1
            """,
            (x, y, x, y),
        )
        row = cur.fetchone()
    return float(row[0]) if row else math.inf


def build_candidates(conn):
    started = time.time()
    to_utm = Transformer.from_crs(4326, 32635, always_xy=True)
    to_wgs = Transformer.from_crs(32635, 4326, always_xy=True)

    with conn.cursor() as cur:
        cur.execute("TRUNCATE TABLE candidate_access, candidate RESTART IDENTITY CASCADE")
        cur.execute("ANALYZE pop_cell")
        cur.execute("ANALYZE access")
        cur.execute("ANALYZE playground")
        cur.execute(
            """
            SELECT c.id, ST_X(c.geom), ST_Y(c.geom), c.pop_total, c.pop_child_0_14,
                   c.district_id, d.name
            FROM pop_cell c
            JOIN district d ON d.id = c.district_id
            WHERE NOT EXISTS (
                SELECT 1 FROM access a
                WHERE a.cell_id = c.id AND a.minutes <= 10
            )
              AND NOT EXISTS (
                SELECT 1 FROM playground p
                WHERE ST_DWithin(p.geom, c.geom, %s)
            )
            ORDER BY c.pop_child_0_14 DESC, c.pop_total DESC, c.id
            LIMIT %s
            """,
            (MIN_CANDIDATE_DISTANCE_M, CANDIDATE_POOL_LIMIT),
        )
        pool = cur.fetchall()
    conn.commit()

    target_batch = min(MAX_CANDIDATES * 2, len(pool))
    picked = []
    picked_xy = []
    for row in pool:
        if len(picked) >= target_batch:
            break
        x, y = row[1], row[2]
        if any(math.hypot(x - sx, y - sy) < MIN_CANDIDATE_SPACING_M for sx, sy in picked_xy):
            continue
        picked.append(row)
        picked_xy.append((x, y))

    print(f"candidates: {len(pool)} unserved cells in pool, snapping {len(picked)} candidates")

    locate_inputs = []
    for row in picked:
        cell_id, x, y, pop, child, district_id, district_name = row
        lon, lat = to_wgs.transform(x, y)
        locate_inputs.append((cell_id, lat, lon))

    snapped = {}
    locate_failures = []
    with ThreadPoolExecutor(max_workers=ISOCHRONE_WORKERS) as pool_executor:
        futures = {
            pool_executor.submit(locate_nearest, lat, lon): cell_id
            for cell_id, lat, lon in locate_inputs
        }
        for future, cell_id in futures.items():
            result, error = future.result()
            if error:
                locate_failures.append({"cell_id": cell_id, "error": error})
            else:
                snapped[cell_id] = result

    unsuitability_tree = _load_unsuitable_polygons()
    accepted = []
    rejected_playground = 0
    rejected_landuse = 0
    for row in picked:
        if len(accepted) >= MAX_CANDIDATES:
            break
        cell_id, x, y, pop, child, district_id, district_name = row
        snap = snapped.get(cell_id)
        if snap:
            lon2, lat2 = snap["lon"], snap["lat"]
            snap_distance = snap["distance_m"]
        else:
            lon2, lat2 = to_wgs.transform(x, y)
            snap_distance = None
        x2, y2 = to_utm.transform(lon2, lat2)
        nearest_m = _nearest_playground_distance(conn, x2, y2)
        if nearest_m < MIN_CANDIDATE_DISTANCE_M:
            rejected_playground += 1
            continue
        if unsuitability_tree is not None:
            point = shapely.Point(lon2, lat2)
            if len(unsuitability_tree.query(point, predicate="intersects")) > 0:
                rejected_landuse += 1
                continue
        accepted.append(
            {
                "cell_id": cell_id,
                "x": x2,
                "y": y2,
                "lon": lon2,
                "lat": lat2,
                "pop": pop,
                "child": child,
                "district_id": district_id,
                "district_name": district_name,
                "nearest_playground_m": nearest_m,
                "snap_distance_m": snap_distance,
            }
        )

    candidate_rows = []
    with conn.cursor() as cur:
        for item in accepted:
            attributes = {
                "source_cell_id": item["cell_id"],
                "unserved_pop": round(float(item["pop"]), 3),
                "unserved_child": round(float(item["child"]), 3),
                "district_id": item["district_id"],
                "district_name": item["district_name"],
                "nearest_playground_m": round(item["nearest_playground_m"], 1),
                "snap_distance_m": None
                if item["snap_distance_m"] is None
                else round(item["snap_distance_m"], 1),
            }
            cur.execute(
                """
                INSERT INTO candidate (geom, origin, attributes)
                VALUES (ST_SetSRID(ST_MakePoint(%s, %s), 32635), 'derived', %s::jsonb)
                RETURNING id
                """,
                (item["x"], item["y"], json.dumps(attributes, ensure_ascii=False)),
            )
            candidate_id = cur.fetchone()[0]
            candidate_rows.append(
                {
                    "id": candidate_id,
                    "lat": item["lat"],
                    "lon": item["lon"],
                }
            )
    conn.commit()

    results, iso_failures = batch_isochrones(
        [(row["id"], row["lat"], row["lon"]) for row in candidate_rows],
        workers=ISOCHRONE_WORKERS,
        label="candidate isochrones",
    )
    rows = []
    for candidate_id, contours in results.items():
        for minutes in ISOCHRONE_MINUTES:
            rows.append((candidate_id, minutes, json.dumps(contours[minutes], ensure_ascii=False)))

    with conn.cursor() as cur:
        cur.execute(
            """
            CREATE TEMP TABLE tmp_candidate_iso (
                candidate_id bigint NOT NULL,
                minutes smallint NOT NULL,
                geom geometry(MultiPolygon, 32635) NOT NULL
            ) ON COMMIT DROP
            """
        )
        cur.executemany(
            """
            INSERT INTO tmp_candidate_iso (candidate_id, minutes, geom)
            SELECT %s, %s, g.geom
            FROM (
                SELECT ST_Multi(
                    ST_CollectionExtract(
                        ST_MakeValid(
                            ST_Transform(
                                ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326),
                                32635
                            )
                        ),
                        3
                    )
                ) AS geom
            ) g
            WHERE NOT ST_IsEmpty(g.geom)
            """,
            rows,
        )
        cur.execute("CREATE INDEX ON tmp_candidate_iso USING GIST (geom)")
        cur.execute("ANALYZE tmp_candidate_iso")
        cur.execute(
            """
            INSERT INTO candidate_access (candidate_id, cell_id, minutes)
            SELECT ci.candidate_id, c.id, MIN(ci.minutes)
            FROM tmp_candidate_iso ci
            JOIN pop_cell c
              ON c.geom && ci.geom
             AND ST_Contains(ci.geom, c.geom)
            GROUP BY ci.candidate_id, c.id
            """
        )
        cur.execute("ANALYZE candidate_access")
    conn.commit()

    _write_failures("candidate_locate", locate_failures)
    _write_failures("candidate_isochrones", iso_failures)

    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM candidate")
        candidate_count = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM candidate_access")
        candidate_access_rows = cur.fetchone()[0]
        cur.execute("SELECT count(DISTINCT candidate_id) FROM candidate_access")
        candidates_with_access = cur.fetchone()[0]

    stats = {
        "candidates": candidate_count,
        "candidates_with_access": candidates_with_access,
        "candidate_access_rows": candidate_access_rows,
        "locate_failures": len(locate_failures),
        "isochrone_failures": len(iso_failures),
        "rejected_playground": rejected_playground,
        "rejected_landuse": rejected_landuse,
    }
    print(
        f"candidates: {candidate_count} kept ({candidates_with_access} with isochrones), "
        f"{candidate_access_rows} candidate_access rows; "
        f"rejected: {rejected_playground} near playground, {rejected_landuse} land use; "
        f"locate failures: {len(locate_failures)}, isochrone failures: {len(iso_failures)} "
        f"({time.time() - started:.0f}s)"
    )
    return stats
