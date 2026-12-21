import csv
import json
import math
from datetime import date

import geopandas as gpd
import numpy as np
import rasterio
import shapely
from pyproj import Transformer
from rasterio.windows import from_bounds, transform as window_transform
from shapely.geometry import MultiPolygon, Polygon

from .common import (
    CANONICAL_DISTRICTS,
    DATA_DIR,
    DISTRICTS_GEOJSON,
    LICENCE_PLAYGROUNDS,
    NSI_CSV,
    PLAYGROUNDS_GEOJSON,
    SOURCE_DATE_PLAYGROUNDS,
    SOURCE_PLAYGROUNDS,
    SOURCE_PLAYGROUNDS_URL,
    WORLDPOP_DIR,
    normalize_playground,
)

TOTAL_FILES = [
    "bgr_T_F_2023_CN_100m_R2025A_v1.tif",
    "bgr_T_M_2023_CN_100m_R2025A_v1.tif",
]
CHILD_FILES = [
    f"bgr_{sex}_{age}_2023_CN_100m_R2025A_v1.tif"
    for sex in ("f", "m")
    for age in ("00", "01", "05", "10")
]


def to_multipolygon(geom):
    geom = shapely.make_valid(geom)
    polygons = []
    if geom.geom_type == "Polygon":
        polygons = [geom]
    elif geom.geom_type == "MultiPolygon":
        polygons = list(geom.geoms)
    elif geom.geom_type == "GeometryCollection":
        for part in geom.geoms:
            if part.geom_type == "Polygon":
                polygons.append(part)
            elif part.geom_type == "MultiPolygon":
                polygons.extend(part.geoms)
    if not polygons:
        raise ValueError("geometry has no polygon parts")
    return MultiPolygon(polygons)


def reset_baseline(conn):
    with conn.cursor() as cur:
        cur.execute(
            """
            TRUNCATE TABLE
                scenario_change, scenario,
                candidate_access, candidate,
                access, isochrone,
                pop_cell, playground, district
            RESTART IDENTITY CASCADE
            """
        )
    conn.commit()
    print("baseline tables truncated")


def upsert_dataset_meta(conn):
    rows = [
        (
            SOURCE_PLAYGROUNDS,
            SOURCE_PLAYGROUNDS_URL,
            LICENCE_PLAYGROUNDS,
            SOURCE_DATE_PLAYGROUNDS,
            "2019-04-18",
        ),
        (
            "OpenStreetMap",
            "https://download.geofabrik.de/europe/bulgaria-latest.osm.pbf",
            "ODbL 1.0 © OpenStreetMap contributors",
            date.today().isoformat(),
            "sofia-buffer extract",
        ),
        (
            "WorldPop",
            "https://data.worldpop.org/GIS/AgeSex_structures/Global_2015_2030/R2025A/2023/BGR/v1/100m/constrained/",
            "CC BY 4.0",
            "2023-01-01",
            "R2025A v1 100m constrained",
        ),
        (
            "NSI",
            "https://www.nsi.bg/sites/default/files/files/pressreleases/Census2021_Population_SOF.pdf",
            "публични данни",
            "2021-09-07",
            "Census 2021 (Sofia districts)",
        ),
    ]
    with conn.cursor() as cur:
        for row in rows:
            cur.execute(
                """
                INSERT INTO dataset_meta (source, url, licence, source_date, version)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (source, version) DO UPDATE
                SET url = EXCLUDED.url,
                    licence = EXCLUDED.licence,
                    source_date = EXCLUDED.source_date,
                    retrieved_at = now()
                """,
                row,
            )
    conn.commit()


def load_districts(conn):
    gdf = gpd.read_file(DISTRICTS_GEOJSON)
    if len(gdf) != len(CANONICAL_DISTRICTS):
        raise ValueError(f"expected {len(CANONICAL_DISTRICTS)} districts, got {len(gdf)}")
    missing = set(CANONICAL_DISTRICTS) - set(gdf["name"])
    if missing:
        raise ValueError(f"missing districts: {sorted(missing)}")
    gdf = gdf.to_crs(32635)
    rows = []
    for name, geom in zip(gdf["name"], gdf.geometry):
        multi = to_multipolygon(geom)
        rows.append((name, multi.wkt))
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO district (name, geom) VALUES (%s, ST_GeomFromText(%s, 32635))",
            rows,
        )
    conn.commit()
    print(f"districts loaded: {len(rows)}")


def load_playgrounds(conn):
    with open(PLAYGROUNDS_GEOJSON, encoding="utf-8") as handle:
        data = json.load(handle)

    with conn.cursor() as cur:
        cur.execute("SELECT name, id FROM district")
        district_ids = dict(cur.fetchall())
    if set(district_ids) != set(CANONICAL_DISTRICTS):
        raise ValueError("district table is not loaded correctly")

    rows = []
    seen = set()
    invalid = 0
    for feature in data["features"]:
        geom = feature.get("geometry")
        if not geom:
            invalid += 1
            continue
        if geom["type"] == "MultiPoint":
            coords = geom["coordinates"]
            if len(coords) != 1:
                raise ValueError(f"unexpected MultiPoint with {len(coords)} points")
            lon, lat = coords[0][:2]
        elif geom["type"] == "Point":
            lon, lat = geom["coordinates"][:2]
        else:
            raise ValueError(f"unexpected geometry type {geom['type']}")
        if not (math.isfinite(lon) and math.isfinite(lat)):
            invalid += 1
            continue
        props = feature["properties"]
        normalized = normalize_playground(props)
        if normalized["district"] is None:
            raise ValueError(f"unmapped district {props.get('raion')!r} for id {props.get('id')}")
        source_id = normalized["source_id"]
        if source_id in seen:
            raise ValueError(f"duplicate source_id {source_id}")
        seen.add(source_id)
        area = normalized["area_m2"]
        if area is not None and area < 0:
            raise ValueError(f"negative area for {source_id}")
        rows.append(
            (
                source_id,
                district_ids[normalized["district"]],
                lon,
                lat,
                json.dumps(props, ensure_ascii=False),
                SOURCE_PLAYGROUNDS,
                SOURCE_DATE_PLAYGROUNDS,
                normalized["owner"],
                normalized["ownership"],
                area,
                normalized["age_groups"],
                json.dumps(normalized["equipment"], ensure_ascii=False),
            )
        )
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO playground (
                source_id, district_id, geom, attributes, source, source_date, data_origin,
                owner, ownership, area_m2, age_groups, equipment
            )
            VALUES (
                %s, %s,
                ST_Transform(ST_SetSRID(ST_MakePoint(%s, %s), 4326), 32635),
                %s::jsonb, %s, %s, 'real',
                %s, %s, %s, %s, %s::jsonb
            )
            """,
            rows,
        )
    conn.commit()
    print(f"playgrounds loaded: {len(rows)} (skipped invalid geometry: {invalid})")


def _read_raster_window(path, reference_transform, window):
    with rasterio.open(path) as src:
        if src.transform != reference_transform:
            raise ValueError(f"raster grid mismatch: {path.name}")
        array = src.read(1, window=window, masked=True)
        return np.ma.filled(array, 0).astype("float64")


def load_population(conn):
    districts = gpd.read_file(DISTRICTS_GEOJSON)
    minx, miny, maxx, maxy = districts.total_bounds
    bbox = (minx - 0.01, miny - 0.01, maxx + 0.01, maxy + 0.01)

    files = TOTAL_FILES + CHILD_FILES
    for name in files:
        if not (WORLDPOP_DIR / name).exists():
            raise FileNotFoundError(f"missing WorldPop file {name}; run scripts/fetch_data.py first")

    with rasterio.open(WORLDPOP_DIR / TOTAL_FILES[0]) as src:
        reference_transform = src.transform
        window = from_bounds(*bbox, transform=src.transform).round_offsets().round_lengths()
        h, w = int(window.height), int(window.width)
        win_transform = window_transform(window, src.transform)

    total = np.zeros((h, w), dtype="float64")
    for name in TOTAL_FILES:
        total += _read_raster_window(WORLDPOP_DIR / name, reference_transform, window)

    child = np.zeros((h, w), dtype="float64")
    for name in CHILD_FILES:
        child += _read_raster_window(WORLDPOP_DIR / name, reference_transform, window)

    cols = np.arange(w)
    rows = np.arange(h)
    xs = win_transform.c + (cols + 0.5) * win_transform.a
    ys = win_transform.f + (rows + 0.5) * win_transform.e
    lon, lat = np.meshgrid(xs, ys)

    geoms = [shapely.make_valid(g) for g in districts.geometry]
    union = shapely.make_valid(shapely.union_all(geoms))
    mask = (total > 0) & shapely.contains_xy(union, lon, lat)
    lon = lon[mask]
    lat = lat[mask]
    total = total[mask]
    child = child[mask]

    with conn.cursor() as cur:
        cur.execute("SELECT name, id FROM district")
        district_ids = dict(cur.fetchall())

    assigned = np.zeros(len(lon), dtype="int64")
    for name, geom in zip(districts["name"], geoms):
        district_id = district_ids[name]
        hit = shapely.contains_xy(geom, lon, lat) & (assigned == 0)
        assigned[hit] = district_id

    unassigned = int((assigned == 0).sum())
    if unassigned:
        keep = assigned != 0
        lon, lat, total, child, assigned = (
            lon[keep],
            lat[keep],
            total[keep],
            child[keep],
            assigned[keep],
        )

    transformer = Transformer.from_crs(4326, 32635, always_xy=True)
    xm, ym = transformer.transform(lon, lat)

    rows_data = [
        (float(x), float(y), float(pop), float(kids), int(district_id), "WorldPop R2025A 100m 2023 (estimate)")
        for x, y, pop, kids, district_id in zip(xm, ym, total, child, assigned)
    ]
    chunk_size = 5000
    with conn.cursor() as cur:
        for start in range(0, len(rows_data), chunk_size):
            cur.executemany(
                """
                INSERT INTO pop_cell (geom, pop_total, pop_child_0_14, district_id, source)
                VALUES (ST_SetSRID(ST_MakePoint(%s, %s), 32635), %s, %s, %s, %s)
                """,
                rows_data[start : start + chunk_size],
            )
    conn.commit()

    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE district d
            SET pop_total = t.total::int,
                pop_child = t.child::int
            FROM (
                SELECT district_id,
                       round(SUM(pop_total)) AS total,
                       round(SUM(pop_child_0_14)) AS child
                FROM pop_cell
                GROUP BY district_id
            ) t
            WHERE t.district_id = d.id
            """
        )
    conn.commit()

    print(
        f"population cells loaded: {len(rows_data)} "
        f"(unassigned dropped: {unassigned}); total pop={total.sum():.0f}, child 0-14={child.sum():.0f}"
    )
    return len(rows_data), float(total.sum()), float(child.sum())


def load_nsi_reference():
    with open(NSI_CSV, encoding="utf-8") as handle:
        return {row["district"]: int(row["population_2021"]) for row in csv.DictReader(handle)}


def load_baseline(conn):
    reset_baseline(conn)
    upsert_dataset_meta(conn)
    load_districts(conn)
    load_playgrounds(conn)
    return load_population(conn)


def data_dir_exists():
    return DATA_DIR.exists()
