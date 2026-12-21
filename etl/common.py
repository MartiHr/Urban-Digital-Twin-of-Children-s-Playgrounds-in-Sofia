import os
import re
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
PLAYGROUNDS_GEOJSON = DATA_DIR / "detski_ploshtadki_old_new_26_sofpr_20190418.geojson"
DISTRICTS_GEOJSON = DATA_DIR / "processed" / "districts.geojson"
WORLDPOP_DIR = DATA_DIR / "raw" / "worldpop"
OSM_SOFIA_PBF = DATA_DIR / "raw" / "osm" / "sofia.osm.pbf"
NSI_CSV = ROOT / "etl" / "reference" / "nsi_sofia_population_2021.csv"
DOCS_DIR = ROOT / "docs"

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://twin:twin@db:5432/twin")


def connect():
    return psycopg.connect(DATABASE_URL)

VALHALLA_URL = os.environ.get("VALHALLA_URL", "http://valhalla:8002").rstrip("/")
ISOCHRONE_WORKERS = int(os.environ.get("ISOCHRONE_WORKERS", "6"))
WALKING_SPEED_KMH = float(os.environ.get("WALKING_SPEED_KMH", "4.5"))
ISOCHRONE_MINUTES = (5, 10, 15)

SOURCE_PLAYGROUNDS = "Sofia Urban Data"
SOURCE_PLAYGROUNDS_URL = "https://urbandata.sofia.bg/dataset/playgrounds"
LICENCE_PLAYGROUNDS = "CC BY 4.0 (портативна политика Level 1; не е деклариран в записа)"
SOURCE_DATE_PLAYGROUNDS = "2019-04-18"

CANONICAL_DISTRICTS = [
    "Банкя",
    "Витоша",
    "Връбница",
    "Възраждане",
    "Изгрев",
    "Илинден",
    "Искър",
    "Красно село",
    "Красна поляна",
    "Кремиковци",
    "Лозенец",
    "Люлин",
    "Младост",
    "Надежда",
    "Нови Искър",
    "Оборище",
    "Овча купел",
    "Панчарево",
    "Подуяне",
    "Сердика",
    "Слатина",
    "Средец",
    "Студентски",
    "Триадица",
]

DISTRICT_ALIASES = {
    "бнакя": "Банкя",
}

DISTRICT_LOOKUP = {name.casefold(): name for name in CANONICAL_DISTRICTS}

OWNERSHIP_MAP = {
    "общинска частна": "общинска частна",
    "общинска публична": "общинска публична",
    "публична общинска": "общинска публична",
    "общинска": "общинска",
    "публична": "публична",
    "държавна": "държавна",
    "държавна публична": "държавна публична",
    "държавна частна": "държавна частна",
    "частна": "частна",
    "съсобственост": "съсобственост",
    "общинска и частна": "смесена",
    "частна/общинска частна": "смесена",
    "неустановена": "неустановена",
}

EQUIPMENT_FIELDS = {
    "new_lulki": "lulki",
    "new_igrovipanel": "igrovipanel",
    "new_katerushka": "katerushka",
    "new_klatush_0_3": "klatush_0_3",
    "new_klatushka_3_12": "klatushka_3_12",
    "new_kombsaor_0_3": "kombsaor_0_3",
    "new_kombsaor_3_12": "kombsaor_3_12",
    "new_pyasachnik": "pyasachnik",
    "new_parkmebel": "parkmebel",
    "new_ograda": "ograda",
    "new_inftabela": "inftabela",
}

DASH = "―"


def is_blank(value):
    return value is None or (isinstance(value, str) and value.strip() in ("", DASH))


def normalize_district(raw):
    key = " ".join(str(raw).split()).casefold()
    key = DISTRICT_ALIASES.get(key, key).casefold()
    return DISTRICT_LOOKUP.get(key)


def normalize_ownership(raw):
    if is_blank(raw):
        return None
    key = " ".join(str(raw).split()).casefold()
    return OWNERSHIP_MAP.get(key, key)


def normalize_age_groups(raw):
    if is_blank(raw):
        return None
    tokens = []
    for part in str(raw).split(";"):
        key = " ".join(part.strip().split()).casefold().rstrip(".")
        if not key or key == DASH:
            continue
        match = re.fullmatch(r"(\d+)\s*до\s*(\d+)\s*г?", key)
        token = f"{match.group(1)}-{match.group(2)}" if match else key
        if token not in tokens:
            tokens.append(token)
    return tokens or None


def parse_number(value):
    if is_blank(value):
        return None
    text = str(value).strip().replace(",", ".")
    try:
        return float(text)
    except ValueError:
        return None


def parse_count(value):
    number = parse_number(value)
    if number is None or number < 0 or not float(number).is_integer():
        return None
    return int(number)


def normalize_equipment(properties):
    result = {}
    for raw_key, key in EQUIPMENT_FIELDS.items():
        count = parse_count(properties.get(raw_key))
        result[key] = None if count is None else count > 0
    return result


def normalize_playground(properties):
    return {
        "source_id": str(properties["nobekt_new"]),
        "district": normalize_district(properties.get("raion")),
        "owner": properties.get("stopanin"),
        "ownership": normalize_ownership(properties.get("new_vids_kk")),
        "area_m2": parse_number(properties.get("new_plost")),
        "age_groups": normalize_age_groups(properties.get("new_vazrgrupi")),
        "equipment": normalize_equipment(properties),
    }
