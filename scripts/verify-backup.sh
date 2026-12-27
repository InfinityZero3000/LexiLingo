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

# Same for Mongo: the chat history is what the dump exists to protect. Same image as prod, so the
# restore uses the mongorestore that matches the mongodump that wrote the archive.
MONGO_IMAGE="${MONGO_IMAGE:-mongo:7.0}"
MONGO_CONTAINER="lexilingo-verify-mongo-$$"
MONGO_BACKUP="${2:-}"
MONGO_DB="${MONGO_DB:-$(grep -E '^MONGODB_DATABASE=' .env.production 2>/dev/null | tail -n 1 | cut -d '=' -f 2- || true)}"
MONGO_DB="${MONGO_DB:-lexilingo}"
read -r -a REQUIRED_COLLECTIONS <<< "${VERIFY_MONGO_COLLECTIONS:-lexi_sessions lexi_messages}"

# A passing verify only clears the marker a failed verify left; a failed backup's marker stays.
clear_own_failure_marker() {
  local marker="${STATE_DIR}/backup-failure.state"
  if grep -qx 'failed_unit=lexilingo-backup-verify\(\.service\)\{0,1\}' "${marker}" 2>/dev/null; then
    rm -f "${marker}"
  fi
}

cleanup() {
  local code=$?
  sudo docker rm -f -v "${CONTAINER}" "${MONGO_CONTAINER}" >/dev/null 2>&1 || true
  # Every exit path, including die(), lands here, so a failed verify is recorded too.
  if (( code == 0 )); then
    write_status verify-last.json result=ok at="$(date -u +%Y-%m-%dT%H:%M:%SZ)" backup="$(basename "${PG_BACKUP:-unknown}")" mongo="$(basename "${MONGO_BACKUP:-unknown}")"
    clear_own_failure_marker
  else
    write_status verify-last.json result=failed at="$(date -u +%Y-%m-%dT%H:%M:%SZ)" backup="$(basename "${PG_BACKUP:-unknown}")" mongo="$(basename "${MONGO_BACKUP:-unknown}")" error="exit ${code}"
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
log "postgres: $(basename "${PG_BACKUP}") restores cleanly with user data intact"

# ── MongoDB ─────────────────────────────────────────────────────────────────
# The set written together with the postgres dump; the newest archive only if that one is gone.
if [[ -z "${MONGO_BACKUP}" ]]; then
  stamp="$(basename "${PG_BACKUP}" | sed -E 's/^postgres_([0-9TZ]+)\..*/\1/')"
  MONGO_BACKUP="$(dirname "${PG_BACKUP}")/mongodb_${stamp}.archive.gz"
  [[ -f "${MONGO_BACKUP}" ]] || MONGO_BACKUP="$(find "${BACKUP_DIR}" -maxdepth 1 -name 'mongodb_*.archive.gz' | sort | tail -1)"
fi
[[ -n "${MONGO_BACKUP}" ]] || die "no mongodb backup found in ${BACKUP_DIR}"

log "Verifying $(basename "${MONGO_BACKUP}")"
assert_gzip_intact "${MONGO_BACKUP}" "mongo backup"
verify_against_manifest "${MONGO_BACKUP}"

# Capped, because this runs inside the 4 GB box next to production: mongod would otherwise size
# its cache from the host's RAM.
log "Starting disposable ${MONGO_IMAGE} container"
sudo docker run -d --name "${MONGO_CONTAINER}" --memory 512m "${MONGO_IMAGE}" \
  --wiredTigerCacheSizeGB 0.25 >/dev/null

for _ in $(seq 1 "${READY_TIMEOUT_SECONDS}"); do
  [[ "$(sudo docker exec "${MONGO_CONTAINER}" mongosh --quiet --eval 'db.adminCommand({ping: 1}).ok' 2>/dev/null | tr -d '[:space:]')" == 1 ]] && break
  sleep 1
done
[[ "$(sudo docker exec "${MONGO_CONTAINER}" mongosh --quiet --eval 'db.adminCommand({ping: 1}).ok' 2>/dev/null | tr -d '[:space:]')" == 1 ]] \
  || die "disposable mongod never became ready within ${READY_TIMEOUT_SECONDS}s"

log "Restoring into the disposable container"
sudo docker exec -i "${MONGO_CONTAINER}" mongorestore --archive --gzip --quiet < "${MONGO_BACKUP}" \
  || die "mongorestore failed — THIS BACKUP IS NOT USABLE"

failures=0
for coll in "${REQUIRED_COLLECTIONS[@]}"; do
  count="$(sudo docker exec "${MONGO_CONTAINER}" mongosh --quiet --eval \
    "db.getSiblingDB('${MONGO_DB}').getCollection('${coll}').countDocuments({})" 2>/dev/null | tr -d '[:space:]')"
  if [[ ! "${count}" =~ ^[0-9]+$ ]]; then
    log "FAIL  ${MONGO_DB}.${coll}: could not be read from the restore"
    failures=$((failures + 1))
  elif (( count == 0 )); then
    log "FAIL  ${MONGO_DB}.${coll}: restored but empty"
    failures=$((failures + 1))
  else
    log "ok    ${MONGO_DB}.${coll}: ${count} documents"
  fi
done
(( failures == 0 )) || die "${failures} mongo check(s) failed — backup is NOT trustworthy"

log "VERIFIED: $(basename "${PG_BACKUP}") and $(basename "${MONGO_BACKUP}") restore cleanly with user data intact"
