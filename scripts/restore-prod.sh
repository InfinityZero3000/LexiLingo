#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${PROJECT_ROOT}"

SCRIPT_NAME="restore-prod"
# shellcheck source=scripts/lib-backup-common.sh
source "${PROJECT_ROOT}/scripts/lib-backup-common.sh"

DOCKER_COMPOSE_CMD="sudo docker compose --env-file .env.production --env-file .env.production.secrets -f docker-compose.yml"
SAFETY_DIR="${SAFETY_DIR:-${PROJECT_ROOT}/backups/pre-restore}"
POSTGRES_BACKUP=""
MONGO_BACKUP=""
FORCE=false
SKIP_SAFETY=false
# Everything that writes to the databases. A backend that restarts in the middle of a restore would run its
# migrations on the half-restored schema. In start order; the two workers send mail and pushes.
API_CONTAINERS="lexilingo-ai-service lexilingo-backend-service lexilingo-backend-service-b"
WORKER_CONTAINERS="lexilingo-reminder-worker lexilingo-long-worker"
# Both start stopped containers again on their own.
GUARD_UNITS="lexilingo-sentinel.service lexilingo-auto-deploy.timer"
DEPLOY_LOCK="${DEPLOY_LOCK:-/var/lib/lexilingo/auto-deploy/lock}"
LOCK_WAIT_SEC="${LOCK_WAIT_SEC:-600}"
HEALTH_TIMEOUT_SEC="${HEALTH_TIMEOUT_SEC:-300}"

usage() {
  cat <<'EOF'
Usage: ./scripts/restore-prod.sh [options]

Options:
  --postgres-backup <file>   Restore PostgreSQL from .sql.gz backup
  --mongo-backup <file>      Restore MongoDB from .archive.gz backup
  --force                    Skip destructive action confirmation
  --skip-safety-dump         Do NOT snapshot current data first (discouraged)
  -h, --help                 Show this help message

Every restore verifies the backup and snapshots current production BEFORE
dropping anything, so a bad backup can never leave you with no data at all.

The backend, the workers and ai-service are stopped first. The backend and ai-service start again
after a good restore; after a postgres restore the workers wait for you (see the message at the end).
If the restore stops before anything was overwritten, everything that ran is started again.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --postgres-backup) POSTGRES_BACKUP="$2"; shift 2 ;;
    --mongo-backup) MONGO_BACKUP="$2"; shift 2 ;;
    --force) FORCE=true; shift ;;
    --skip-safety-dump) SKIP_SAFETY=true; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1"; usage; exit 1 ;;
  esac
done

if [[ -z "${POSTGRES_BACKUP}" && -z "${MONGO_BACKUP}" ]]; then
  echo "At least one backup file must be provided."
  usage
  exit 1
fi

# ── Pre-flight: prove the backup is usable BEFORE touching production ────────
# The old version dropped the schema first and only then piped the archive in,
# so a truncated dump destroyed prod with nothing left to restore from.
log "Pre-flight verification (nothing is modified yet)"
if [[ -n "${POSTGRES_BACKUP}" ]]; then
  assert_gzip_intact "${POSTGRES_BACKUP}" "postgres backup"
  verify_against_manifest "${POSTGRES_BACKUP}"
  # head closes the pipe after 4 KB and gunzip dies of SIGPIPE; under pipefail that failed every real dump.
  header="$(gunzip -c "${POSTGRES_BACKUP}" 2>/dev/null | head -c 4096 || true)"
  grep -qiE 'PostgreSQL database dump|CREATE TABLE|SET statement_timeout' <<< "${header}" \
    || die "postgres backup does not look like a pg_dump — refusing to restore"
fi
if [[ -n "${MONGO_BACKUP}" ]]; then
  assert_gzip_intact "${MONGO_BACKUP}" "mongo backup"
  verify_against_manifest "${MONGO_BACKUP}"
fi
log "Pre-flight passed"

if [[ "${FORCE}" != true ]]; then
  echo
  echo "WARNING: This will overwrite live production data."
  [[ -n "${POSTGRES_BACKUP}" ]] && echo "  postgres <- ${POSTGRES_BACKUP}"
  [[ -n "${MONGO_BACKUP}" ]] && echo "  mongodb  <- ${MONGO_BACKUP}"
  read -r -p "Type 'RESTORE NOW' to continue: " confirm
  if [[ "${confirm}" != "RESTORE NOW" ]]; then
    echo "Aborted."
    exit 1
  fi
fi

# ── Stop what writes to the databases ────────────────────────────────────────
STOPPED=""         # containers that were running and that we stopped
PAUSED_UNITS=""
DATA_TOUCHED=false # true from the first statement that overwrites data
RESTORED=false

wait_healthy() {
  local name="$1" waited=0 state
  while (( waited < HEALTH_TIMEOUT_SEC )); do
    state="$(sudo docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "${name}" 2>/dev/null || true)"
    [[ "${state}" == healthy || "${state}" == running ]] && return 0
    sleep 5; waited=$((waited + 5))
  done
  log "WARNING: ${name} is not healthy after ${HEALTH_TIMEOUT_SEC}s (last: ${state:-missing}); see docker logs ${name}"
  return 1
}

# Only what we stopped, one at a time: the first backend migrates, the second must find that done.
start_containers() {
  local name failed=0
  for name in $1; do
    [[ " ${STOPPED} " == *" ${name} "* ]] || continue
    log "Starting ${name}"
    if sudo docker start "${name}" >/dev/null && wait_healthy "${name}"; then
      STOPPED="$(printf '%s\n' ${STOPPED} | grep -vx "${name}" | xargs)"
    else
      failed=1
    fi
  done
  return "${failed}"
}

resume_units() {
  local unit
  for unit in ${PAUSED_UNITS}; do
    sudo systemctl start "${unit}" || log "WARNING: could not start ${unit}; start it by hand"
  done
  PAUSED_UNITS=""
}

# What is still down, and the commands that bring it back.
still_down() {
  [[ -n "${STOPPED}${PAUSED_UNITS}" ]] || return 0
  [[ -z "${STOPPED}" ]] || echo "  sudo docker start ${STOPPED}"
  [[ -z "${PAUSED_UNITS}" ]] || echo "  sudo systemctl start ${PAUSED_UNITS}"
}

stop_app() {
  local unit name running
  # A deploy in progress must finish first, and none may begin.
  if [[ -d "$(dirname "${DEPLOY_LOCK}")" ]] && command -v flock >/dev/null 2>&1; then
    exec 9>>"${DEPLOY_LOCK}" || die "cannot open ${DEPLOY_LOCK}; run this as root"
    flock -w "${LOCK_WAIT_SEC}" 9 || die "a deploy holds ${DEPLOY_LOCK} (waited ${LOCK_WAIT_SEC}s); nothing was changed"
  fi
  if command -v systemctl >/dev/null 2>&1; then
    for unit in ${GUARD_UNITS}; do
      systemctl is-active --quiet "${unit}" || continue
      PAUSED_UNITS="${PAUSED_UNITS:+${PAUSED_UNITS} }${unit}"
      sudo systemctl stop "${unit}"
    done
  fi
  running="$(sudo docker ps --format '{{.Names}}')"
  for name in ${API_CONTAINERS} ${WORKER_CONTAINERS}; do
    if grep -qx "${name}" <<< "${running}"; then STOPPED="${STOPPED:+${STOPPED} }${name}"; fi
  done
  if [[ -n "${STOPPED}" ]]; then
    log "Stopping ${STOPPED}"
    # shellcheck disable=SC2086
    sudo docker stop -t 60 ${STOPPED} >/dev/null
  else
    log "No application container is running"
  fi
}

on_exit() {
  local code=$?
  trap - EXIT
  set +e
  if [[ "${RESTORED}" != true ]]; then
    (( code != 0 )) || code=1
    if [[ "${DATA_TOUCHED}" == true ]]; then
      rollback_hint
    else
      log "Stopped before any data was changed; starting what was running"
      start_containers "${API_CONTAINERS} ${WORKER_CONTAINERS}"
      resume_units
      still_down
    fi
  fi
  exit "${code}"
}
trap on_exit EXIT
trap 'exit 143' TERM
trap 'exit 130' INT
stop_app

# ── Safety snapshot: current prod, so a bad restore is itself reversible ─────
SAFETY_STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
SAFETY_PG="${SAFETY_DIR}/postgres_pre-restore_${SAFETY_STAMP}.sql.gz"
SAFETY_MONGO="${SAFETY_DIR}/mongodb_pre-restore_${SAFETY_STAMP}.archive.gz"

if [[ "${SKIP_SAFETY}" != true ]]; then
  mkdir -p "${SAFETY_DIR}"
  if [[ -n "${POSTGRES_BACKUP}" ]]; then
    log "Snapshotting current PostgreSQL -> ${SAFETY_PG}"
    ${DOCKER_COMPOSE_CMD} exec -T postgres sh -lc \
      'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --no-privileges' \
      | gzip -c > "${SAFETY_PG}"
    # No size floor: on a fresh box the database is empty and its dump is tiny. pipefail already stops a failed dump.
    MIN_BACKUP_BYTES=0 assert_gzip_intact "${SAFETY_PG}" "safety snapshot (postgres)"
  fi
  if [[ -n "${MONGO_BACKUP}" ]]; then
    MONGO_DB="$(grep -E '^MONGODB_DATABASE=' .env.production | tail -n 1 | cut -d '=' -f 2-)"
    MONGO_DB="${MONGO_DB:-lexilingo}"
    log "Snapshotting current MongoDB -> ${SAFETY_MONGO}"
    ${DOCKER_COMPOSE_CMD} exec -T -e MONGO_DB="${MONGO_DB}" mongodb sh -lc \
      'mongodump --uri "mongodb://$MONGO_INITDB_ROOT_USERNAME:$MONGO_INITDB_ROOT_PASSWORD@localhost:27017/?authSource=admin" --archive --gzip --db "$MONGO_DB"' > "${SAFETY_MONGO}"
    MIN_BACKUP_BYTES=0 assert_gzip_intact "${SAFETY_MONGO}" "safety snapshot (mongo)"
  fi
else
  log "WARNING: safety snapshot skipped — this restore is NOT reversible"
fi

rollback_hint() {
  echo
  echo "=============================================================="
  echo "RESTORE FAILED. Current production may be partially written."
  if [[ "${SKIP_SAFETY}" != true ]]; then
    echo "Roll back to the pre-restore snapshot with:"
    [[ -n "${POSTGRES_BACKUP}" ]] && echo "  ./scripts/restore-prod.sh --postgres-backup ${SAFETY_PG} --skip-safety-dump"
    [[ -n "${MONGO_BACKUP}" ]] && echo "  ./scripts/restore-prod.sh --mongo-backup ${SAFETY_MONGO} --skip-safety-dump"
  else
    echo "No safety snapshot was taken (--skip-safety-dump)."
  fi
  if [[ -n "${STOPPED}${PAUSED_UNITS}" ]]; then
    echo "The application stays stopped: on partial data the backend would run its migrations and learners would"
    echo "write to it. Once the data is good again (a rollback starts nothing by itself), start it with:"
    still_down
  fi
  echo "=============================================================="
}
DATA_TOUCHED=true

if [[ -n "${POSTGRES_BACKUP}" ]]; then
  log "Restoring PostgreSQL from ${POSTGRES_BACKUP}"
  ${DOCKER_COMPOSE_CMD} exec -T postgres sh -lc \
    'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "DROP SCHEMA public CASCADE; CREATE SCHEMA public;"'
  gunzip -c "${POSTGRES_BACKUP}" | ${DOCKER_COMPOSE_CMD} exec -T postgres sh -lc \
    'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
  log "PostgreSQL restored"
fi

if [[ -n "${MONGO_BACKUP}" ]]; then
  log "Restoring MongoDB from ${MONGO_BACKUP}"
  ${DOCKER_COMPOSE_CMD} exec -T mongodb sh -lc 'mongorestore --uri "mongodb://$MONGO_INITDB_ROOT_USERNAME:$MONGO_INITDB_ROOT_PASSWORD@localhost:27017/?authSource=admin" --archive --gzip --drop' < "${MONGO_BACKUP}"
  log "MongoDB restored"
fi

RESTORED=true

if [[ "${SKIP_SAFETY}" != true ]]; then
  log "Pre-restore snapshot kept at ${SAFETY_DIR} — delete once the restore is confirmed good"
fi
log "Restore completed"

app_code=0
[[ -n "${STOPPED}" ]] || log "The application was not running before this restore, so nothing is started"
start_containers "${API_CONTAINERS}" || app_code=1
if [[ -z "${POSTGRES_BACKUP}" ]]; then
  start_containers "${WORKER_CONTAINERS}" || app_code=1
fi
if [[ -z "${STOPPED}" ]]; then
  resume_units
else
  echo
  if (( app_code == 0 )); then
    echo "The workers are still stopped. The dump may hold campaigns that already went out as 'scheduled' or 'sending',"
    echo "and a worker would send them again. Set those rows of notification_campaign_jobs to 'cancelled', then run:"
  else
    echo "The data is restored, but a container did not come back healthy. Once it is fixed, run:"
  fi
  still_down
fi
exit "${app_code}"
