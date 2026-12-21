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
    fetch(script.group(1))
    fetch(stylesheet.group(1))
    swagger = fetch_json("/swagger/v1/swagger.json")
    assert "/api/kpi" in swagger["paths"]
    assert "/ogc/collections/{collectionId}/items" in swagger["paths"]
    print("frontend static files and swagger ok")
    print("ALL API CHECKS PASSED")


if __name__ == "__main__":
    main()
