#!/usr/bin/env bash
# Verify that the committed HEAD can be configured, built and started from a clean copy.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORK_DIR="$(mktemp -d)"
PROJECT="clean-copy-check-$$"
API_PORT="${CLEAN_CHECK_API_PORT:-18080}"
DB_PORT="${CLEAN_CHECK_DB_PORT:-15432}"

cleanup() {
  if [ -d "$WORK_DIR/repo" ]; then
    (
      cd "$WORK_DIR/repo" &&
        docker compose -p "$PROJECT" down -v --remove-orphans >/dev/null 2>&1
    ) || true
  fi
  rm -rf "$WORK_DIR" 2>/dev/null || true
}
trap cleanup EXIT

if [ -z "${DOCKER_CONFIG:-}" ] && [ -f "$HOME/.docker/config.json" ] &&
  grep -q '"credsStore"' "$HOME/.docker/config.json"; then
  export DOCKER_CONFIG="$WORK_DIR/docker-config"
  mkdir -p "$DOCKER_CONFIG"
  printf '{"auths":{}}\n' >"$DOCKER_CONFIG/config.json"
  echo "Using a temporary Docker config without credsStore (public images only)."
fi

echo "Cloning committed HEAD into $WORK_DIR/repo ..."
git clone --quiet --no-hardlinks "$REPO_ROOT" "$WORK_DIR/repo"
cd "$WORK_DIR/repo"
echo "Clean copy at commit $(git rev-parse --short HEAD)"
test -f docker-compose.yml
test ! -e data

echo "Checking Docker Compose configuration ..."
docker compose -p "$PROJECT" config -q

echo "Building etl image and running normalization tests from clean copy ..."
docker compose -p "$PROJECT" build etl
docker compose -p "$PROJECT" run --rm --no-deps etl \
  python -m pytest -q -p no:cacheprovider etl/tests/test_normalize.py

echo "Building and starting db + api from clean copy (API_PORT=$API_PORT) ..."
API_PORT="$API_PORT" DB_PORT="$DB_PORT" \
  docker compose -p "$PROJECT" up -d --build db api

healthy=0
for _ in $(seq 1 90); do
  if python3 - "$API_PORT" <<'PY'
import json
import sys
import urllib.request

port = sys.argv[1]
try:
    with urllib.request.urlopen(f"http://localhost:{port}/api/health", timeout=5) as response:
        payload = json.loads(response.read().decode())
    sys.exit(0 if response.status == 200 and payload.get("status") == "ok" else 1)
except Exception:
    sys.exit(1)
PY
  then
    healthy=1
    break
  fi
  sleep 2
done

if [ "$healthy" != "1" ]; then
  docker compose -p "$PROJECT" logs api || true
  echo "Clean-copy API did not become healthy." >&2
  exit 1
fi

python3 - "$API_PORT" <<'PY'
import json
import sys
import urllib.request

base = f"http://localhost:{sys.argv[1]}"
with urllib.request.urlopen(base + "/", timeout=10) as response:
    html = response.read().decode()
    assert response.status == 200
    assert "/assets/" in html
with urllib.request.urlopen(base + "/swagger/v1/swagger.json", timeout=10) as response:
    swagger = json.loads(response.read().decode())
    assert "/api/scenarios/simulate" in swagger["paths"]
    assert "/api/recommendations" in swagger["paths"]
with urllib.request.urlopen(base + "/ogc", timeout=10) as response:
    assert response.status == 200
print("Clean-copy UI, Swagger and OGC landing reachable.")
PY

table_count="$(
  docker compose -p "$PROJECT" exec -T db \
    psql -U twin -d twin -tAc "SELECT count(*) FROM playground"
)"
if [ "$table_count" != "0" ]; then
  echo "Expected a fresh, empty playground table, got '$table_count'." >&2
  exit 1
fi
echo "Fresh database schema initialized (playground rows: $table_count)."
echo "Clean-copy check passed (UI/API started from committed HEAD; populate data with fetch_data.py + ETL for full analytics)."
