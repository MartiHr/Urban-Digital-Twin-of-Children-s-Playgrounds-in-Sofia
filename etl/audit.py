import argparse
import json
from collections import Counter
from datetime import date
from pathlib import Path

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

EQUIPMENT_FIELDS = [
    "new_lulki",
    "new_igrovipanel",
    "new_katerushka",
    "new_klatush_0_3",
    "new_klatushka_3_12",
    "new_kombsaor_0_3",
    "new_kombsaor_3_12",
    "new_pyasachnik",
    "new_parkmebel",
    "new_ograda",
    "new_inftabela",
]

DASH = "―"

DISTRICT_LOOKUP = {name.casefold(): name for name in CANONICAL_DISTRICTS}


def normalize_district(raw):
    key = " ".join(str(raw).split()).casefold()
    key = DISTRICT_ALIASES.get(key, key).casefold()
    return DISTRICT_LOOKUP.get(key)


def is_blank(value):
    return value is None or (isinstance(value, str) and value.strip() in ("", DASH))


def as_int(value):
    if value is None:
        return None
    text = str(value).strip().replace(",", ".")
    if text in ("", DASH):
        return None
    try:
        return int(float(text))
    except ValueError:
        return None


def as_float(value):
    if value is None:
        return None
    text = str(value).strip().replace(",", ".")
    if text in ("", DASH):
        return None
    try:
        return float(text)
    except ValueError:
        return None


def fmt_num(value):
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value)


def table(headers, rows):
    lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join("---" for _ in headers) + " |"]
    for row in rows:
        lines.append("| " + " | ".join(str(cell) for cell in row) + " |")
    return "\n".join(lines)


def audit(data):
    features = data["features"]
    props = [f["properties"] for f in features]
    geometries = [f.get("geometry") for f in features]

    geom_types = Counter(g["type"] if g else None for g in geometries)
    point_counts = Counter(len(g["coordinates"]) if g and g["type"] == "MultiPoint" else 0 for g in geometries)
    coords = []
    for g in geometries:
        if not g:
            continue
        if g["type"] == "MultiPoint":
            coords.extend(tuple(point[:2]) for point in g["coordinates"])
        elif g["type"] == "Point":
            coords.append(tuple(g["coordinates"][:2]))
    lon_min = min(x for x, _ in coords)
    lon_max = max(x for x, _ in coords)
    lat_min = min(y for _, y in coords)
    lat_max = max(y for _, y in coords)
    duplicate_coords = sum(count - 1 for count in Counter(coords).values() if count > 1)

    ids = [p.get("id") for p in props]
    nobekt_new = [p.get("nobekt_new") for p in props]

    district_counts = Counter()
    variant_counts = Counter()
    unmapped = Counter()
    for p in props:
        raw = p.get("raion")
        variant_counts[raw] += 1
        normalized = normalize_district(raw)
        if normalized is None:
            unmapped[raw] += 1
        else:
            district_counts[normalized] += 1

    columns = sorted({key for p in props for key in p})
    attribute_rows = []
    for key in columns:
        values = [p.get(key) for p in props]
        missing = sum(1 for v in values if v is None)
        dash = sum(1 for v in values if isinstance(v, str) and v.strip() == DASH)
        distinct = len({json.dumps(v, ensure_ascii=False, sort_keys=True) for v in values})
        attribute_rows.append([f"`{key}`", missing, dash, distinct])

    equipment_rows = []
    equipment_totals = Counter()
    for key in EQUIPMENT_FIELDS:
        values = [p.get(key) for p in props]
        zero = sum(1 for v in values if as_int(v) == 0)
        one = sum(1 for v in values if as_int(v) == 1)
        more = sum(1 for v in values if (as_int(v) or 0) >= 2)
        dash = sum(1 for v in values if isinstance(v, str) and v.strip() == DASH)
        empty = sum(1 for v in values if v is None)
        other = len(values) - zero - one - more - dash - empty
        equipment_totals["zero"] += zero
        equipment_totals["one"] += one
        equipment_totals["more"] += more
        equipment_totals["dash"] += dash
        equipment_totals["empty"] += empty
        equipment_totals["other"] += other
        equipment_rows.append([f"`{key}`", zero, one, more, dash, empty, other])

    area_values = [p.get("new_plost") for p in props]
    area_numeric = [as_float(v) for v in area_values if as_float(v) is not None]
    area_non_numeric = Counter(
        str(v) for v in area_values if v is not None and as_float(v) is None
    )
    area_zero = sum(1 for v in area_numeric if v == 0)

    age_counts = Counter(
        str(p.get("new_vazrgrupi")) if p.get("new_vazrgrupi") is not None else None for p in props
    )
    ownership_counts = Counter(
        str(p.get("new_vids_kk")) if p.get("new_vids_kk") is not None else None for p in props
    )
    owner_counts = Counter(p.get("stopanin") for p in props)

    hidden_labels = sum(1 for p in props if p.get("new_label") == "не се показват на картата")
    chek_mentions = sum(
        1 for p in props if p.get("chek") and ("грешка" in str(p.get("chek")) or "не се показва" in str(p.get("chek")))
    )
    shadowed = sum(1 for p in props if as_int(p.get("shadows")) == 1)
    changed = sum(1 for p in props if p.get("new_change") in ("да", "ново"))

    summary = {
        "count": len(features),
        "geometry_types": dict(geom_types),
        "points_per_feature": dict(point_counts),
        "coordinate_count": len(coords),
        "bbox": [lon_min, lat_min, lon_max, lat_max],
        "duplicate_coordinates": duplicate_coords,
        "unique_ids": len(set(ids)),
        "unique_nobekt_new": len(set(nobekt_new)),
        "columns": len(columns),
        "districts_normalized": len(district_counts),
        "unmapped_raion": sum(unmapped.values()),
        "area_numeric": len(area_numeric),
        "area_zero": area_zero,
        "hidden_labels": hidden_labels,
        "chek_error_mentions": chek_mentions,
        "shadowed": shadowed,
        "changed": changed,
    }

    lines = []
    lines.append("# Одит на данните за детските площадки в София")
    lines.append("")
    lines.append(f"Дата на одита: {date.today().isoformat()}")
    lines.append("")
    lines.append("Входен файл: `data/detski_ploshtadki_old_new_26_sofpr_20190418.geojson`")
    lines.append("")
    lines.append("## 1. Обобщение")
    lines.append("")
    lines.append(
        f"- Обекти: **{len(features)}** площадки; уникални `id`: **{summary['unique_ids']}**; "
        f"уникални `nobekt_new`: **{summary['unique_nobekt_new']}**."
    )
    lines.append(
        f"- Геометрия: {', '.join(f'{k} × {v}' for k, v in geom_types.items())}; "
        f"точки във всяка площадка: {', '.join(f'{k} × {v}' for k, v in point_counts.items())}."
    )
    lines.append(
        f"- Координати: WGS84/CRS84 (lon, lat), bbox [{lon_min:.6f}, {lat_min:.6f}, {lon_max:.6f}, {lat_max:.6f}], "
        f"обхваща София; дублирани координати: **{duplicate_coords}**."
    )
    lines.append(
        f"- Атрибути: {len(columns)} колони; всички произходни стойности се пазят в `playground.attributes` (jsonb)."
    )
    lines.append(
        f"- Съдържание към: **2019-04-18** (дата от името на файла; датите „актуализиран 2026“ на портала са CKAN метаданни)."
    )
    lines.append(
        "- Лиценз: в записа на портала не е деклариран → политика Level 1 на портала **CC BY 4.0** (изисква атрибуция)."
    )
    lines.append("")
    lines.append("## 2. Класификация по произход")
    lines.append("")
    lines.append(
        table(
            ["Категория", "Съдържание"],
            [
                ["Реални (source)", "позиции и атрибути на площадките от Sofia Urban Data; дата 2019-04-18; източник и лиценз в `dataset_meta`"],
                ["Изчислени (derived)", "брой обекти, разпределения, липсващи стойности, дубликати, bbox, нормализирани райони"],
                ["Допускания (assumed)", "координатите са WGS84/CRS84; `new_plost` е площ в m²; стойностите „―“ и празните са липсващи; `raion` може да се нормализира към 24-те официални района"],
            ],
        )
    )
    lines.append("")
    lines.append("## 3. Геометрия и идентификатори")
    lines.append("")
    lines.append(
        table(
            ["Показател", "Стойност"],
            [
                ["Брой обекти", len(features)],
                ["Типове геометрия", ", ".join(f"{k}: {v}" for k, v in geom_types.items())],
                ["Точки на обект", ", ".join(f"{k}: {v}" for k, v in point_counts.items())],
                ["Уникални `id`", summary["unique_ids"]],
                ["Уникални `nobekt_new`", summary["unique_nobekt_new"]],
                ["Дублирани координати", duplicate_coords],
                ["Bbox (lon, lat)", f"[{lon_min:.6f}, {lat_min:.6f}, {lon_max:.6f}, {lat_max:.6f}]"],
            ],
        )
    )
    lines.append("")
    lines.append("## 4. Райони (`raion`)")
    lines.append("")
    lines.append(
        f"Различни сурови стойности: **{len(variant_counts)}**; разпознати официални района след нормализация: "
        f"**{len(district_counts)} / 24**; неразпознати записи: **{sum(unmapped.values())}**."
    )
    lines.append("")
    variant_rows = []
    for raw, count in variant_counts.most_common():
        normalized = normalize_district(raw)
        if raw != normalized:
            variant_rows.append([f"`{raw}`", fmt_num(count), normalized or "НЕРАЗПОЗНАТ"])
    if variant_rows:
        lines.append("Варианти, изискващи нормализация (регистър, интервали, правопис):")
        lines.append("")
        lines.append(table(["Сурова стойност", "Брой", "Нормализиран район"], variant_rows))
        lines.append("")
    if unmapped:
        lines.append("Неразпознати стойности:")
        lines.append("")
        lines.append(table(["Сурова стойност", "Брой"], [[f"`{k}`", v] for k, v in unmapped.most_common()]))
        lines.append("")
    lines.append("Брой площадки по район след нормализация:")
    lines.append("")
    lines.append(
        table(
            ["Район", "Площадки"],
            [[name, district_counts.get(name, 0)] for name in CANONICAL_DISTRICTS],
        )
    )
    lines.append("")
    lines.append("## 5. Липсващи стойности и различаващи се атрибути")
    lines.append("")
    lines.append(
        table(
            ["Колона", "null", "„―“", "Различни стойности"],
            attribute_rows,
        )
    )
    lines.append("")
    lines.append("## 6. Оборудване (`new_*` полета)")
    lines.append("")
    lines.append(
        "Повечето полета са 0/1, но има и числови стойности > 1 (напр. брой съоръжения) и „―“/празни. "
        "За нормализация: числовите стойности се пазят като брой/флаг, а суровите — в `attributes`."
    )
    lines.append("")
    lines.append(
        table(
            ["Поле", "0", "1", "≥2", "„―“", "null", "друго"],
            equipment_rows,
        )
    )
    lines.append("")
    lines.append(
        f"Общо по полета: 0: {equipment_totals['zero']}, 1: {equipment_totals['one']}, "
        f"≥2: {equipment_totals['more']}, „―“: {equipment_totals['dash']}, null: {equipment_totals['empty']}, "
        f"друго: {equipment_totals['other']}."
    )
    lines.append("")
    lines.append("## 7. Площ, възрастови групи, собственост")
    lines.append("")
    lines.append(
        f"- `new_plost`: {len(area_numeric)} числови стойности (от {len(features)}), от тях **{area_zero}** са 0; "
        f"нечислови/липсващи: "
        + ", ".join(f"`{k}` × {v}" for k, v in area_non_numeric.most_common())
        + "."
    )
    if area_numeric:
        lines.append(
            f"- `new_plost` диапазон (при допускане m²): {fmt_num(min(area_numeric))} – {fmt_num(max(area_numeric))}; "
            f"средна: {round(sum(area_numeric) / len(area_numeric), 1)}."
        )
    lines.append("")
    lines.append("Възрастови групи (`new_vazrgrupi`, топ 12):")
    lines.append("")
    lines.append(table(["Стойност", "Брой"], [[f"`{k}`" if k is not None else "null", v] for k, v in age_counts.most_common(12)]))
    lines.append("")
    lines.append("Собственост (`new_vids_kk`, топ 10):")
    lines.append("")
    lines.append(table(["Стойност", "Брой"], [[f"`{k}`" if k is not None else "null", v] for k, v in ownership_counts.most_common(10)]))
    lines.append("")
    lines.append("Стопанин (`stopanin`):")
    lines.append("")
    lines.append(table(["Стойност", "Брой"], [[k, v] for k, v in owner_counts.most_common()]))
    lines.append("")
    lines.append("## 8. Съмнителни записи и бележки")
    lines.append("")
    lines.append(
        f"- `new_label` = „не се показват на картата“: **{hidden_labels}** обекта; `chek` съдържа „грешка“/„не се показва“: **{chek_mentions}** обекта. "
        "Да се реши изрично в Етап 2 дали се изключват от активния набор или само се маркират."
    )
    lines.append(f"- `shadows` = 1 (сенчести/подлежащи на проверка?): **{shadowed}** обекта.")
    lines.append(f"- `new_change` = „да“/„ново“: **{changed}** обекта.")
    lines.append(
        "- Полетата `*_old` са старият набор; за двойника се използват `new_*` стойностите, но всички оригинали остават в `attributes`."
    )
    lines.append(
        "- Няма поле за настилка; оборудването е непълно и с различен формат — не се използва като задължителен филтър в анализа."
    )
    lines.append("")
    lines.append("## 9. Изводи и правила за нормализация (Етап 2)")
    lines.append("")
    lines.append(
        "1. `raion` → 24 официални района чрез casefold + trim/collapse + правописна карта (`Бнакя` → `Банкя`); "
        "неразпознатите записи се маркират и се преглеждат ръчно."
    )
    lines.append(
        "2. `new_vazrgrupi`, `new_vids_kk` → контролирани речници; суровите низове се пазят в `attributes`."
    )
    lines.append(
        "3. `new_plost` → numeric (m²), „―“/празно → NULL; нулевите площи се пазят като 0 и се отчитат."
    )
    lines.append(
        "4. Оборудване `new_*` → числови стойности (0/1/брой); „―“/празно → NULL; суровите стойности се пазят в `attributes`."
    )
    lines.append(
        "5. Геометрия: `MultiPoint` с 1 точка → `Point` в EPSG:32635; `source='Sofia Urban Data'`, `source_date='2019-04-18'`, `data_origin='real'`."
    )
    lines.append(
        "6. Всяка площадка се свързва към район по `normalized raion`; проверка за площадки извън границите на района — по-късно в Етап 2."
    )
    lines.append("")

    return "\n".join(lines), summary


def main():
    parser = argparse.ArgumentParser(description="Audit Sofia playgrounds GeoJSON")
    parser.add_argument(
        "--input",
        default="data/detski_ploshtadki_old_new_26_sofpr_20190418.geojson",
    )
    parser.add_argument("--report", default="docs/audit_report.md")
    args = parser.parse_args()

    with open(args.input, encoding="utf-8") as handle:
        data = json.load(handle)

    report, summary = audit(data)
    report_path = Path(args.report)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(report, encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"Report written to {report_path}")


if __name__ == "__main__":
    main()
