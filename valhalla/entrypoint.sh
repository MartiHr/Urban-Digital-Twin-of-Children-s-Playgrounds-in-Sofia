#!/usr/bin/env bash
set -euo pipefail

OSM_FILE="${OSM_FILE:-/data/osm/sofia.osm.pbf}"
TILE_DIR="${TILE_DIR:-/tiles}"
CONFIG="${CONFIG:-/tmp/valhalla.json}"

if [ ! -f "$OSM_FILE" ]; then
  echo "Valhalla: missing OSM extract at $OSM_FILE (run the data fetch step first)" >&2
  exit 1
fi

mkdir -p "$TILE_DIR"

valhalla_build_config \
  --mjolnir-tile-dir "$TILE_DIR" \
  --mjolnir-tile-extract "" \
  --mjolnir-concurrency "${BUILD_CONCURRENCY:-4}" \
  --loki-service-defaults-radius 200 \
  > "$CONFIG"

if [ ! -f "$TILE_DIR/.tiles_built" ]; then
  echo "Valhalla: building tiles from $OSM_FILE"
  find "$TILE_DIR" -mindepth 1 -maxdepth 1 ! -name '.tiles_built' -exec rm -rf {} +
  valhalla_build_tiles -c "$CONFIG" "$OSM_FILE"
  touch "$TILE_DIR/.tiles_built"
  echo "Valhalla: tiles ready"
fi

exec valhalla_service "$CONFIG" "${SERVER_THREADS:-4}"
