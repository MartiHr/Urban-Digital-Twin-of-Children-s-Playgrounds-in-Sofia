#!/usr/bin/env python3
import json
import os
import re
import urllib.error
import urllib.request

BASE_URL = os.environ.get("API_BASE_URL", "http://localhost:8080").rstrip("/")
EXPECTED_COUNTS = {
    "playgrounds": 1839,
    "districts": 24,
    "underserved-cells": 42793,
}


def fetch(path, expected_status=200):
    url = BASE_URL + path
    try:
        with urllib.request.urlopen(url) as response:
            body = response.read()
            status = response.status
            content_type = response.headers.get("content-type", "")
    except urllib.error.HTTPError as error:
        body = error.read()
        status = error.code
        content_type = error.headers.get("content-type", "")
    if status != expected_status:
        raise AssertionError(
            f"{path}: expected HTTP {expected_status}, got {status}: {body[:300]!r}"
        )
    return body, content_type


def fetch_json(path, expected_status=200):
    body, _ = fetch(path, expected_status)
    return json.loads(body)


def post_json(path, payload, expected_status=200):
    request = urllib.request.Request(
        BASE_URL + path,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request) as response:
            body = response.read()
            status = response.status
    except urllib.error.HTTPError as error:
        body = error.read()
        status = error.code
    if status != expected_status:
        raise AssertionError(
            f"POST {path}: expected HTTP {expected_status}, got {status}: {body[:300]!r}"
        )
    return json.loads(body)


def main():
    health = fetch_json("/api/health")
    assert health["status"] == "ok" and health["database"] == "ok"
    print("health ok")

    kpi = fetch_json("/api/kpi")
    assert len(kpi["districts"]) == 24
    assert set(kpi["city"]["minutes"]) == {"5", "10", "15"}
    assert 0.78 < kpi["city"]["minutes"]["10"]["share"] < 0.79
    print("kpi ok", round(kpi["city"]["minutes"]["10"]["share"], 4))

    first_playground = fetch_json(
        "/ogc/collections/playgrounds/items?limit=1"
    )["features"][0]
    detail = fetch_json(f"/api/playgrounds/{first_playground['id']}")
    assert detail["geometry"]["type"] == "Point"
    assert set(detail["computed"]["access"]) == {"5", "10", "15"}
    assert all(
        key in detail["normalized"]
        for key in ("owner", "ownership", "areaM2", "ageGroups", "equipment")
    )
    fetch("/api/playgrounds/999999999", 404)
    fetch("/api/playgrounds/abc", 400)
    fetch("/api/playgrounds/0", 400)
    print("playground detail and validation ok")

    baseline10 = kpi["city"]["minutes"]["10"]["coveredPop"]
    removed = post_json(
        "/api/scenarios/simulate",
        {"name": "smoke-remove", "changes": [{"changeType": "remove", "playgroundId": 1831}]},
    )
    assert removed["name"] == "smoke-remove"
    assert removed["newIsochrones"] is None
    assert len(removed["diffs"]) == 25
    assert any(diff["scope"] == "city" for diff in removed["diffs"])
    scenario10 = removed["scenario"]["city"]["minutes"]["10"]["coveredPop"]
    assert scenario10 <= baseline10 + 1e-6
    city_diff = next(diff for diff in removed["diffs"] if diff["scope"] == "city")
    assert city_diff["thresholds"]["10"]["lostPop"] > 0
    assert abs((baseline10 - scenario10) - city_diff["thresholds"]["10"]["lostPop"]) < 1e-3
    closed = post_json(
        "/api/scenarios/simulate",
        {"changes": [{"changeType": "close", "playgroundId": 1831}]},
    )
    assert closed["changes"][0]["changeType"] == "close"
    assert closed["scenario"] == removed["scenario"] and closed["diffs"] == removed["diffs"]
    print("scenario remove/close ok")

    added = post_json(
        "/api/scenarios/simulate",
        {
            "changes": [
                {"changeType": "add", "lon": 23.407916, "lat": 42.63875, "label": "smoke-add"}
            ]
        },
    )
    assert added["newIsochrones"]["type"] == "FeatureCollection"
    assert len(added["newIsochrones"]["features"]) == 3
    scenario10 = added["scenario"]["city"]["minutes"]["10"]["coveredPop"]
    assert scenario10 >= baseline10 - 1e-6
    assert any(diff["thresholds"]["10"]["gainedPop"] > 0 for diff in added["diffs"])
    print("scenario add ok")

    post_json("/api/scenarios/simulate", {"changes": []}, 400)
    post_json("/api/scenarios/simulate", {"changes": [{"changeType": "add"}]}, 400)
    post_json("/api/scenarios/simulate", {"changes": [{"changeType": "remove"}]}, 400)
    post_json(
        "/api/scenarios/simulate",
        {"changes": [{"changeType": "remove", "playgroundId": 999999999}]},
        404,
    )
    print("scenario validation ok")

    recommendations = post_json("/api/recommendations", {})
    assert recommendations["meta"]["count"] == 5
    assert recommendations["meta"]["weights"] == {
        "deltaPop": 0.5,
        "deltaTime": 0.2,
        "equity": 0.3,
    }
    recs = recommendations["recommendations"]
    assert len(recs) == 5
    assert len({rec["id"] for rec in recs}) == 5
    assert recommendations["warning"]
    assert len({rec["explanation"] for rec in recs}) == 5
    assert all(
        rec["deltaPop"] > 0
        and rec["deltaChild"] > 0
        and rec["deltaTime"] >= 0
        and 0 <= rec["equity"] <= 1
        and 0 <= rec["score"] <= 1
        and "не са проверени" in recommendations["warning"]
        for rec in recs
    )
    assert all(
        rec["distanceToNearestExistingPlaygroundM"] is None
        or rec["distanceToNearestExistingPlaygroundM"] >= 200
        for rec in recs
    )
    assert post_json("/api/recommendations", {"count": 5}) == recommendations
    custom = post_json(
        "/api/recommendations",
        {"count": 2, "weights": {"deltaPop": 0.7, "deltaTime": 0.2, "equity": 0.1}},
    )
    assert len(custom["recommendations"]) == 2
    assert custom["meta"]["weights"] == {"deltaPop": 0.7, "deltaTime": 0.2, "equity": 0.1}
    print("recommendations ok", [rec["id"] for rec in recs])

    post_json("/api/recommendations", {"count": 0}, 400)
    post_json("/api/recommendations", {"count": 21}, 400)
    post_json(
        "/api/recommendations",
        {"weights": {"deltaPop": 0, "deltaTime": 0, "equity": 0}},
        400,
    )
    post_json(
        "/api/recommendations",
        {"weights": {"deltaPop": -1, "deltaTime": 0.2, "equity": 0.3}},
        400,
    )
    print("recommendation validation ok")

    landing = fetch_json("/ogc")
    assert any(link["rel"] == "service-desc" for link in landing["links"])
    conformance = fetch_json("/ogc/conformance")
    assert len(conformance["conformsTo"]) == 3
    collections = fetch_json("/ogc/collections")
    assert [item["id"] for item in collections["collections"]] == list(
        EXPECTED_COUNTS
    )
    print("ogc landing, conformance, collections ok")

    for collection_id, expected_count in EXPECTED_COUNTS.items():
        page = fetch_json(
            f"/ogc/collections/{collection_id}/items?limit=2&offset=1"
        )
        assert page["type"] == "FeatureCollection"
        assert page["numberMatched"] == expected_count
        assert page["numberReturned"] == 2
        assert len(page["features"]) == 2
        links = {link["rel"]: link["href"] for link in page["links"]}
        assert "self" in links and "next" in links
        feature = page["features"][0]
        item = fetch_json(
            f"/ogc/collections/{collection_id}/items/{feature['id']}"
        )
        assert str(item["id"]) == str(feature["id"])
        assert item["geometry"]["type"] == feature["geometry"]["type"]
        print(collection_id, "count", expected_count, "ok")

    fetch("/ogc/collections/unknown/items", 404)
    fetch("/ogc/collections/playgrounds/items/999999999", 404)
    fetch("/ogc/collections/playgrounds/items?limit=0", 400)
    fetch("/ogc/collections/playgrounds/items?limit=50001", 400)
    fetch("/ogc/collections/playgrounds/items?offset=-1", 400)
    fetch("/ogc/collections/playgrounds/items?bbox=1,2,3", 400)
    fetch("/ogc/collections/playgrounds/items?f=xml", 400)

    for bbox in (
        "23.3,42.68,23.35,42.72",
        "23.3,42.68,0,23.35,42.72,0",
    ):
        filtered = fetch_json(
            f"/ogc/collections/playgrounds/items?bbox={bbox}&limit=100"
        )
        assert filtered["numberMatched"] > 0
        assert all(
            23.3 <= feature["geometry"]["coordinates"][0] <= 23.35
            and 42.68 <= feature["geometry"]["coordinates"][1] <= 42.72
            for feature in filtered["features"]
        )
    _, content_type = fetch(
        "/ogc/collections/districts/items/1?f=application/geo%2Bjson"
    )
    assert "geo+json" in content_type
    print("ogc parameters, bbox and formats ok")

    html, _ = fetch("/")
    script = re.search(r'src="(/assets/[^"]+\.js)"', html.decode())
    stylesheet = re.search(r'href="(/assets/[^"]+\.css)"', html.decode())
    assert script and stylesheet
    script_body, _ = fetch(script.group(1))
    fetch(stylesheet.group(1))
    assert b"tile.openstreetmap.org" in script_body
    assert b"/api/recommendations" in script_body
    assert "Сценарий (what-if)".encode() in script_body
    swagger = fetch_json("/swagger/v1/swagger.json")
    assert "/api/kpi" in swagger["paths"]
    assert "/api/scenarios/simulate" in swagger["paths"]
    assert "/api/recommendations" in swagger["paths"]
    assert "/ogc/collections/{collectionId}/items" in swagger["paths"]
    print("frontend static files and swagger ok")
    print("ALL API CHECKS PASSED")


if __name__ == "__main__":
    main()
