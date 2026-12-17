#!/usr/bin/env bash
# Shared by the staging-*.sh scripts. Refuses to run anywhere but the staging LXD container:
# it has the same checkout layout as prod, and these scripts drop databases.
set -euo pipefail

STG_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${STG_ROOT}"

if [[ ! -f /etc/lexilingo-stg ]]; then
  echo "refusing to run: /etc/lexilingo-stg is missing, this is not the staging container" >&2
  exit 1
fi

STG_STATE_DIR="${STG_STATE_DIR:-/var/lib/lexilingo-stg}"
STG_TAGS_FILE="${STG_STATE_DIR}/image-tags.env"
STG_MODE_FILE="${STG_STATE_DIR}/monitoring"
STG_BASELINE="${STG_STATE_DIR}/baseline.sql.gz"
mkdir -p "${STG_STATE_DIR}"

compose() {
  local files=(-f docker-compose.yml -f docker-compose.images.yml -f docker-compose.staging.yml)
  local profiles=()
  if [[ "$(cat "${STG_MODE_FILE}" 2>/dev/null || echo off)" == on ]]; then
    files+=(-f docker-compose.observability.yml)
    profiles=(--profile monitoring)
  fi
  docker compose --project-name lexilingo-stg \
    --env-file .env.staging --env-file .env.staging.secrets --env-file "${STG_TAGS_FILE}" \
    "${files[@]}" "${profiles[@]}" "$@"
}

psql_stg() {
  compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 "$@"' sh "$@"
}

wait_healthy() {
  local service="$1" timeout="${2:-300}" waited=0 state
  while (( waited < timeout )); do
    state="$(docker inspect -f '{{.State.Health.Status}}' "$(compose ps -q "$service")" 2>/dev/null || true)"
    [[ "$state" == healthy ]] && return 0
    sleep 5; waited=$((waited + 5))
  done
  echo "$service not healthy after ${timeout}s" >&2
  return 1
}
