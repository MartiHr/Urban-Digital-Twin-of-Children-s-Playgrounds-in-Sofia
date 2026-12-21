import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW_OSM = ROOT / "data" / "raw" / "osm"
RAW_WORLDPOP = ROOT / "data" / "raw" / "worldpop"
PROCESSED = ROOT / "data" / "processed"

BULGARIA_URL = "https://download.geofabrik.de/europe/bulgaria-latest.osm.pbf"
SOFIA_BBOX = "22.98,42.38,23.76,43.00"

WORLDPOP_BASE = (
    "https://data.worldpop.org/GIS/AgeSex_structures/"
    "Global_2015_2030/R2025A/2023/BGR/v1/100m/constrained/"
)
WORLDPOP_FILES = [
    "bgr_T_F_2023_CN_100m_R2025A_v1.tif",
    "bgr_T_M_2023_CN_100m_R2025A_v1.tif",
    "bgr_f_00_2023_CN_100m_R2025A_v1.tif",
    "bgr_f_01_2023_CN_100m_R2025A_v1.tif",
    "bgr_f_05_2023_CN_100m_R2025A_v1.tif",
    "bgr_f_10_2023_CN_100m_R2025A_v1.tif",
    "bgr_m_00_2023_CN_100m_R2025A_v1.tif",
    "bgr_m_01_2023_CN_100m_R2025A_v1.tif",
    "bgr_m_05_2023_CN_100m_R2025A_v1.tif",
    "bgr_m_10_2023_CN_100m_R2025A_v1.tif",
]


def download(url, destination, skip_existing=True):
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists() and destination.stat().st_size > 0 and skip_existing:
        print(f"skip {destination.relative_to(ROOT)} (exists, {destination.stat().st_size} bytes)")
        return
    print(f"download {url} -> {destination.relative_to(ROOT)}")
    temp = destination.with_suffix(destination.suffix + ".part")
    with urllib.request.urlopen(url, timeout=120) as response, open(temp, "wb") as out:
        total = int(response.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = response.read(1024 * 1024)
            if not chunk:
                break
            out.write(chunk)
            done += len(chunk)
            if total:
                print(f"  {done / 1048576:.1f} / {total / 1048576:.1f} MB", end="\r")
    if total and done != total:
        raise RuntimeError(f"Incomplete download for {url}: {done} != {total}")
    temp.replace(destination)
    print(f"  done ({done} bytes)")


def run(command):
    print("+ " + " ".join(str(part) for part in command))
    subprocess.run(command, check=True)


def fetch_worldpop():
    for name in WORLDPOP_FILES:
        download(WORLDPOP_BASE + name, RAW_WORLDPOP / name)


def fetch_osm(clip=True, districts=True):
    bulgaria = RAW_OSM / "bulgaria-latest.osm.pbf"
    sofia = RAW_OSM / "sofia.osm.pbf"
    download(BULGARIA_URL, bulgaria)

    if not clip:
        return
    if shutil.which("osmium") is None:
        print(
            "osmium not found on host; run this script inside the ETL container:\n"
            "  docker compose run --rm etl python scripts/fetch_data.py",
            file=sys.stderr,
        )
        return
    run(
        [
            "osmium",
            "extract",
            "--bbox",
            SOFIA_BBOX,
            "--strategy",
            "smart",
            "--overwrite",
            "-o",
            str(sofia),
            str(bulgaria),
        ]
    )
    if districts:
        districts_geojson = PROCESSED / "districts.geojson"
        with tempfile.TemporaryDirectory() as tmp:
            admin_pbf = Path(tmp) / "admin.osm.pbf"
            admin_geojson = Path(tmp) / "admin.geojson"
            run(
                [
                    "osmium",
                    "tags-filter",
                    str(sofia),
                    "r/boundary=administrative",
                    "--overwrite",
                    "-o",
                    str(admin_pbf),
                ]
            )
            run(
                [
                    "osmium",
                    "export",
                    str(admin_pbf),
                    "--geometry-types=polygon",
                    "--overwrite",
                    "-o",
                    str(admin_geojson),
                ]
            )
            with open(admin_geojson, encoding="utf-8") as handle:
                exported = json.load(handle)

        features = []
        for feature in exported["features"]:
            properties = feature.get("properties") or {}
            if (
                properties.get("boundary") == "administrative"
                and str(properties.get("admin_level")) == "6"
            ):
                name = properties.get("name", "")
                if name.startswith("Район "):
                    name = name[len("Район ") :]
                properties["name_osm"] = properties.get("name")
                properties["name"] = name
                features.append(feature)

        PROCESSED.mkdir(parents=True, exist_ok=True)
        with open(districts_geojson, "w", encoding="utf-8") as handle:
            json.dump({"type": "FeatureCollection", "features": features}, handle, ensure_ascii=False)
        print(f"districts exported: {len(features)} polygons -> {districts_geojson.relative_to(ROOT)}")


def main():
    parser = argparse.ArgumentParser(description="Download and prepare Stage 1 data sources")
    parser.add_argument("--skip-osm", action="store_true")
    parser.add_argument("--skip-worldpop", action="store_true")
    parser.add_argument("--skip-clip", action="store_true")
    parser.add_argument("--skip-districts", action="store_true")
    args = parser.parse_args()

    if not args.skip_worldpop:
        fetch_worldpop()
    if not args.skip_osm:
        fetch_osm(clip=not args.skip_clip, districts=not args.skip_districts)


if __name__ == "__main__":
    main()
