#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${PROJECT_ROOT}"

SCRIPT_NAME="backup-prod"
# shellcheck source=scripts/lib-backup-common.sh
source "${PROJECT_ROOT}/scripts/lib-backup-common.sh"

DOCKER_COMPOSE_CMD="sudo docker compose --env-file .env.production --env-file .env.production.secrets -f docker-compose.yml"
BACKUP_DIR="${BACKUP_DIR:-${PROJECT_ROOT}/backups}"
RETENTION_DAYS="${RETENTION_DAYS:-14}"
KEEP_ALL_HOURS="${KEEP_ALL_HOURS:-48}"
# The newest this many sets are never pruned, however old they are — a
# long outage must not silently age out the last good copy.
MIN_KEEP_SETS="${MIN_KEEP_SETS:-28}"
# Optional off-site push, e.g. OFFSITE_RCLONE_REMOTE=b2:lexilingo-backups
OFFSITE_RCLONE_REMOTE="${OFFSITE_RCLONE_REMOTE:-}"

TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
MONGO_DB="$(grep -E '^MONGODB_DATABASE=' .env.production | tail -n 1 | cut -d '=' -f 2-)"
MONGO_DB="${MONGO_DB:-lexilingo}"

mkdir -p "${BACKUP_DIR}"

PG_FILE="${BACKUP_DIR}/postgres_${TIMESTAMP}.sql.gz"
MONGO_FILE="${BACKUP_DIR}/mongodb_${TIMESTAMP}.archive.gz"
MANIFEST_FILE="${BACKUP_DIR}/manifest_${TIMESTAMP}.txt"

# A half-written dump left on disk looks like a valid backup to every later
# reader, so remove the partial set if we abort anywhere below.
# Once the manifest is written the local set is complete and stays, whatever happens to the off-site copy.
OFFSITE_OK=false
LOCAL_COMPLETE=false
FINISHED=false
prune_sets() {
  local pruned
  pruned="$(prune_backup_sets "${BACKUP_DIR}" "${KEEP_ALL_HOURS}" "${RETENTION_DAYS}" "${MIN_KEEP_SETS}" | wc -l | tr -d '[:space:]')"
  log "Pruned ${pruned} set(s): all kept for ${KEEP_ALL_HOURS}h, then 4 a day for ${RETENTION_DAYS} days, never fewer than ${MIN_KEEP_SETS}"
}
cleanup_partial() {
  local code=$?
  [[ "${FINISHED}" == true ]] && exit "${code}"
  (( code != 0 )) || code=1
  if [[ "${LOCAL_COMPLETE}" == true ]]; then
    log "FAILED (exit ${code}) after the local set ${TIMESTAMP} was complete — keeping it, removing its encrypted copies"
    rm -f "${PG_FILE}.age" "${MONGO_FILE}.age" "${MANIFEST_FILE}.age"
    prune_sets
    write_status backup-last.json result=failed at="$(date -u +%Y-%m-%dT%H:%M:%SZ)" set="${TIMESTAMP}" \
      error="off-site copy failed (exit ${code}); the local set is complete"
  else
    log "FAILED (exit ${code}) — removing partial backup set ${TIMESTAMP}"
    rm -f "${PG_FILE}" "${MONGO_FILE}" "${MANIFEST_FILE}"
    write_status backup-last.json result=failed at="$(date -u +%Y-%m-%dT%H:%M:%SZ)" error="exit ${code}"
  fi
  exit "${code}"
}
trap cleanup_partial EXIT
trap 'exit 143' TERM
trap 'exit 130' INT

log "Creating PostgreSQL backup -> ${PG_FILE}"
${DOCKER_COMPOSE_CMD} exec -T postgres sh -lc \
  'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --no-privileges' | gzip -c > "${PG_FILE}"
assert_gzip_intact "${PG_FILE}" "postgres backup"
assert_not_shrunk "${PG_FILE}" "postgres backup"

log "Creating MongoDB backup (${MONGO_DB}) -> ${MONGO_FILE}"
${DOCKER_COMPOSE_CMD} exec -T -e MONGO_DB="${MONGO_DB}" mongodb sh -lc \
  'mongodump --uri "mongodb://$MONGO_INITDB_ROOT_USERNAME:$MONGO_INITDB_ROOT_PASSWORD@localhost:27017/?authSource=admin" --archive --gzip --db "$MONGO_DB"' > "${MONGO_FILE}"
assert_gzip_intact "${MONGO_FILE}" "mongo backup"
assert_not_shrunk "${MONGO_FILE}" "mongo backup"

sha256sum "${PG_FILE}" "${MONGO_FILE}" > "${MANIFEST_FILE}"
LOCAL_COMPLETE=true
log "Backup manifest -> ${MANIFEST_FILE}"

# ── Off-site copy ───────────────────────────────────────────────────────────
# Backups on the same disk as the database die with the disk. This is opt-in
# because it needs a configured rclone remote; when unset we say so loudly
# rather than implying the data is safe.
AGE_BIN="${AGE_BIN:-/usr/local/bin/age}"
RCLONE_BIN="${RCLONE_BIN:-/usr/local/bin/rclone}"

# Encrypt to public keys before anything leaves the host. Asymmetric on
# purpose: this box holds only recipient public keys, so a compromise cannot
# decrypt historical backups, and multiple recipients mean losing one private
# key is survivable. AGE_RECIPIENTS is a space-separated list of age1... keys.
encrypt_for_offsite() {
  local plain="$1" out="${1}.age"
  local -a recipient_args=()
  for r in ${AGE_RECIPIENTS}; do recipient_args+=(-r "${r}"); done
  "${AGE_BIN}" "${recipient_args[@]}" -o "${out}" "${plain}" \
    || die "age encryption failed for $(basename "${plain}")"
  # Refuse to ship something we cannot prove is a real age file.
  head -c 22 "${out}" | grep -q 'age-encryption.org' \
    || die "$(basename "${out}") is not a valid age file"
  printf '%s' "${out}"
}

if [[ -n "${OFFSITE_RCLONE_REMOTE}" && -z "${AGE_RECIPIENTS:-}" ]]; then
  die "OFFSITE_RCLONE_REMOTE is set but AGE_RECIPIENTS is empty — refusing to upload unencrypted user data"
fi

if [[ -n "${OFFSITE_RCLONE_REMOTE}" ]]; then
  if [[ -x "${RCLONE_BIN}" ]] || RCLONE_BIN="$(command -v rclone 2>/dev/null)"; then
    [[ -x "${AGE_BIN}" ]] || die "age not found at ${AGE_BIN} — cannot encrypt off-site copy"
    log "Encrypting backup set for $(wc -w <<< "${AGE_RECIPIENTS}") recipient(s)"
    ENC_FILES=()
    for f in "${PG_FILE}" "${MONGO_FILE}" "${MANIFEST_FILE}"; do
      ENC_FILES+=( "$(encrypt_for_offsite "${f}")" )
    done

    log "Copying encrypted set off-site -> ${OFFSITE_RCLONE_REMOTE}"
    for f in "${ENC_FILES[@]}"; do
      "${RCLONE_BIN}" copy "${f}" "${OFFSITE_RCLONE_REMOTE}" --no-traverse \
        || die "off-site copy of $(basename "${f}") failed"
    done
    # An exit code of 0 is not proof the bytes landed. Compare the remote size
    # against local for each file before calling the backup protected.
    for f in "${ENC_FILES[@]}"; do
      remote_size="$("${RCLONE_BIN}" size "${OFFSITE_RCLONE_REMOTE}/$(basename "${f}")" \
        --json 2>/dev/null | sed -E 's/.*"bytes":([0-9]+).*/\1/')"
      local_size="$(file_size "${f}")"
      [[ "${remote_size}" == "${local_size}" ]] \
        || die "off-site verify failed for $(basename "${f}"): remote=${remote_size:-missing} local=${local_size}"
    done
    rm -f "${ENC_FILES[@]}"
    OFFSITE_OK=true
    log "Off-site copy verified (encrypted, sizes match remote)"
  else
    log "WARNING: OFFSITE_RCLONE_REMOTE set but rclone is not installed — backup is LOCAL ONLY"
  fi
else
  log "WARNING: no OFFSITE_RCLONE_REMOTE configured — backup is LOCAL ONLY (same disk as the database)"
fi

# ── Retention ───────────────────────────────────────────────────────────────
prune_sets

log "Done"

write_status backup-last.json result=ok at="$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
  set="${TIMESTAMP}" postgres_bytes="$(file_size "${PG_FILE}")" mongo_bytes="$(file_size "${MONGO_FILE}")" \
  sets_kept="$(find "${BACKUP_DIR}" -maxdepth 1 -name 'manifest_*.txt' | wc -l | tr -d '[:space:]')" \
  offsite="${OFFSITE_OK}"
FINISHED=true
