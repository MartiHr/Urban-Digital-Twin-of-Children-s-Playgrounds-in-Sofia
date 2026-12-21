import csv

from etl.common import (
    CANONICAL_DISTRICTS,
    NSI_CSV,
    normalize_age_groups,
    normalize_district,
    normalize_equipment,
    normalize_ownership,
    normalize_playground,
    parse_number,
)


def test_district_aliases():
    assert normalize_district("  Нови искър ") == "Нови Искър"
    assert normalize_district("Бнакя") == "Банкя"
    assert normalize_district("красно село") == "Красно село"
    assert normalize_district("Лозенец ") == "Лозенец"
    assert normalize_district("Овча Купел") == "Овча купел"
    assert normalize_district(None) is None
    assert normalize_district("непознат") is None


def test_all_canonical_districts_normalize_to_themselves():
    for name in CANONICAL_DISTRICTS:
        assert normalize_district(name) == name


def test_ownership_vocabulary():
    assert normalize_ownership("общинска частна") == "общинска частна"
    assert normalize_ownership("публична общинска") == "общинска публична"
    assert normalize_ownership("частна/общинска частна") == "смесена"
    assert normalize_ownership("―") is None
    assert normalize_ownership(None) is None


def test_age_groups():
    assert normalize_age_groups("3 до 12") == ["3-12"]
    assert normalize_age_groups("0 до 3; 3 до 12") == ["0-3", "3-12"]
    assert normalize_age_groups("3 до 12г.") == ["3-12"]
    assert normalize_age_groups(" 3 до 12 ") == ["3-12"]
    assert normalize_age_groups("12 до 18") == ["12-18"]
    assert normalize_age_groups("комбиниран") == ["комбиниран"]
    assert normalize_age_groups("―") is None
    assert normalize_age_groups(None) is None


def test_equipment_and_area():
    props = {
        "new_lulki": "1",
        "new_parkmebel": "6",
        "new_ograda": "0",
        "new_inftabela": "―",
        "new_igrovipanel": None,
        "new_plost": "150",
        "new_vids_kk": "общинска частна",
        "new_vazrgrupi": "3 до 12",
        "stopanin": "РА",
        "raion": "Младост",
        "nobekt_new": "06.129",
    }
    normalized = normalize_playground(props)
    assert normalized["source_id"] == "06.129"
    assert normalized["district"] == "Младост"
    assert normalized["owner"] == "РА"
    assert normalized["ownership"] == "общинска частна"
    assert normalized["area_m2"] == 150.0
    assert normalized["age_groups"] == ["3-12"]
    equipment = normalize_equipment(props)
    assert equipment["lulki"] is True
    assert equipment["parkmebel"] is True
    assert equipment["ograda"] is False
    assert equipment["inftabela"] is None
    assert equipment["igrovipanel"] is None
    assert parse_number("―") is None
    assert parse_number("0") == 0.0


def test_nsi_reference():
    with open(NSI_CSV, encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 24
    assert {row["district"] for row in rows} == set(CANONICAL_DISTRICTS)
    assert sum(int(row["population_2021"]) for row in rows) == 1274290
