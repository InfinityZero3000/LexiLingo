#!/usr/bin/env bash
set -euo pipefail

# Restore the newest backup into a disposable container and assert real user
# data came back. An unrestored backup is a hypothesis; this makes it a fact.
# Never touches production — the throwaway container has its own volume and is
# removed on exit.

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${PROJECT_ROOT}"

SCRIPT_NAME="verify-backup"
# shellcheck source=scripts/lib-backup-common.sh
source "${PROJECT_ROOT}/scripts/lib-backup-common.sh"

BACKUP_DIR="${BACKUP_DIR:-${PROJECT_ROOT}/backups}"
PG_IMAGE="${PG_IMAGE:-postgres:16-alpine}"
CONTAINER="lexilingo-verify-$$"
PG_BACKUP="${1:-}"
READY_TIMEOUT_SECONDS="${READY_TIMEOUT_SECONDS:-60}"

# Tables that must exist and be non-empty for the backup to be worth keeping.
REQUIRED_TABLES=(users courses lessons)

# A passing verify only clears the marker a failed verify left; a failed backup's marker stays.
clear_own_failure_marker() {
  local marker="${STATE_DIR}/backup-failure.state"
  if grep -qx 'failed_unit=lexilingo-backup-verify\(\.service\)\{0,1\}' "${marker}" 2>/dev/null; then
    rm -f "${marker}"
  fi
}

cleanup() {
  local code=$?
  sudo docker rm -f "${CONTAINER}" >/dev/null 2>&1 || true
  # Every exit path, including die(), lands here, so a failed verify is recorded too.
  if (( code == 0 )); then
    write_status verify-last.json result=ok at="$(date -u +%Y-%m-%dT%H:%M:%SZ)" backup="$(basename "${PG_BACKUP:-unknown}")"
    clear_own_failure_marker
  else
    write_status verify-last.json result=failed at="$(date -u +%Y-%m-%dT%H:%M:%SZ)" backup="$(basename "${PG_BACKUP:-unknown}")" error="exit ${code}"
  fi
}
trap cleanup EXIT

if [[ -z "${PG_BACKUP}" ]]; then
  PG_BACKUP="$(find "${BACKUP_DIR}" -maxdepth 1 -name 'postgres_*.sql.gz' | sort | tail -1)"
fi
[[ -n "${PG_BACKUP}" ]] || die "no postgres backup found in ${BACKUP_DIR}"

log "Verifying $(basename "${PG_BACKUP}")"
assert_gzip_intact "${PG_BACKUP}" "postgres backup"
verify_against_manifest "${PG_BACKUP}"

log "Starting disposable ${PG_IMAGE} container"
sudo docker run -d --name "${CONTAINER}" \
  -e POSTGRES_PASSWORD=verify -e POSTGRES_USER=verify -e POSTGRES_DB=verify \
  "${PG_IMAGE}" >/dev/null

# Ask over TCP: the image's first-boot init server listens on the socket only,
# answers "ready", then stops to restart, so a socket check raced it (2026-11-29).
for _ in $(seq 1 "${READY_TIMEOUT_SECONDS}"); do
  if sudo docker exec "${CONTAINER}" pg_isready -h 127.0.0.1 -U verify >/dev/null 2>&1; then break; fi
  sleep 1
done
sudo docker exec "${CONTAINER}" pg_isready -h 127.0.0.1 -U verify >/dev/null 2>&1 \
  || die "disposable postgres never became ready within ${READY_TIMEOUT_SECONDS}s"

log "Restoring into the disposable container"
gunzip -c "${PG_BACKUP}" \
  | sudo docker exec -i "${CONTAINER}" psql -v ON_ERROR_STOP=1 -U verify -d verify >/dev/null \
  || die "restore failed — THIS BACKUP IS NOT USABLE"

failures=0
for table in "${REQUIRED_TABLES[@]}"; do
  count="$(sudo docker exec "${CONTAINER}" psql -tAU verify -d verify \
    -c "SELECT count(*) FROM ${table};" 2>/dev/null || echo "ERR")"
  if [[ "${count}" == "ERR" ]]; then
    log "FAIL  ${table}: table missing from backup"
    failures=$((failures + 1))
  elif (( count == 0 )); then
    log "FAIL  ${table}: restored but empty"
    failures=$((failures + 1))
  else
    log "ok    ${table}: ${count} rows"
  fi
done

(( failures == 0 )) || die "${failures} check(s) failed — backup is NOT trustworthy"

log "VERIFIED: $(basename "${PG_BACKUP}") restores cleanly with user data intact"
