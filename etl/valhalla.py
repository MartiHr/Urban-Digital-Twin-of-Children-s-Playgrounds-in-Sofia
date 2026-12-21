import math
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

from .common import ISOCHRONE_MINUTES, ISOCHRONE_WORKERS, VALHALLA_URL, WALKING_SPEED_KMH

CONTOUR_COLORS = {5: "ff0000", 10: "00ff00", 15: "0000ff"}


def _isochrone_payload(lat, lon):
    return {
        "locations": [{"lat": lat, "lon": lon}],
        "costing": "pedestrian",
        "costing_options": {"pedestrian": {"walking_speed": WALKING_SPEED_KMH}},
        "contours": [
            {"time": minutes, "color": CONTOUR_COLORS[minutes]}
            for minutes in ISOCHRONE_MINUTES
        ],
        "polygons": True,
    }


def fetch_isochrone(lat, lon, timeout=120):
    last_error = None
    for attempt in range(3):
        try:
            response = requests.post(
                f"{VALHALLA_URL}/isochrone",
                json=_isochrone_payload(lat, lon),
                timeout=timeout,
            )
        except requests.RequestException as exc:
            last_error = f"request error: {exc}"
            time.sleep(1 + attempt)
            continue
        if response.status_code == 200:
            try:
                body = response.json()
            except ValueError as exc:
                return None, f"invalid JSON: {exc}"
            features = body.get("features") if isinstance(body, dict) else None
            if not features:
                return None, f"no features in response: {str(body)[:200]}"
            contours = {}
            for feature in features:
                props = feature.get("properties") or {}
                raw = props.get("contour")
                try:
                    minutes = int(round(float(raw)))
                except (TypeError, ValueError):
                    continue
                geometry = feature.get("geometry")
                if geometry:
                    contours[minutes] = geometry
            if not contours:
                return None, "no valid contours in response"
            missing = [m for m in ISOCHRONE_MINUTES if m not in contours]
            if missing:
                return None, f"missing contours {missing}"
            return contours, None
        if response.status_code >= 500:
            last_error = f"HTTP {response.status_code}: {response.text[:200]}"
            time.sleep(1 + attempt)
            continue
        return None, f"HTTP {response.status_code}: {response.text[:300]}"
    return None, last_error or "unknown error"


def batch_isochrones(locations, workers=None, label="isochrones"):
    workers = workers or ISOCHRONE_WORKERS
    results = {}
    failures = []
    total = len(locations)
    started = time.time()
    done = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(fetch_isochrone, lat, lon): (key, lat, lon)
            for key, lat, lon in locations
        }
        for future in as_completed(futures):
            key, lat, lon = futures[future]
            try:
                contours, error = future.result()
            except Exception as exc:
                contours, error = None, f"worker error: {exc}"
            if error:
                failures.append({"key": key, "lat": lat, "lon": lon, "error": error})
            else:
                results[key] = contours
            done += 1
            if done % 200 == 0 or done == total:
                elapsed = time.time() - started
                print(
                    f"{label}: {done}/{total} done, {len(failures)} failed ({elapsed:.0f}s)",
                    flush=True,
                )
    return results, failures


def _haversine_m(lat1, lon1, lat2, lon2):
    radius = 6371000.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * radius * math.asin(min(1.0, math.sqrt(a)))


def locate_nearest(lat, lon, timeout=30):
    payload = {
        "locations": [{"lat": lat, "lon": lon}],
        "costing": "pedestrian",
        "costing_options": {"pedestrian": {"walking_speed": WALKING_SPEED_KMH}},
    }
    try:
        response = requests.post(f"{VALHALLA_URL}/locate", json=payload, timeout=timeout)
    except requests.RequestException as exc:
        return None, f"request error: {exc}"
    if response.status_code != 200:
        return None, f"HTTP {response.status_code}: {response.text[:200]}"
    try:
        body = response.json()
    except ValueError as exc:
        return None, f"invalid JSON: {exc}"
    if not body or not isinstance(body, list):
        return None, "empty locate response"
    edges = body[0].get("edges") or []
    best = None
    for edge in edges:
        edge_lat = edge.get("correlated_lat")
        edge_lon = edge.get("correlated_lon")
        if edge_lat is None or edge_lon is None:
            continue
        distance = _haversine_m(lat, lon, edge_lat, edge_lon)
        if best is None or distance < best[2]:
            best = (edge_lat, edge_lon, distance)
    if best is None:
        return None, "no edges in locate response"
    return {"lat": best[0], "lon": best[1], "distance_m": best[2]}, None
