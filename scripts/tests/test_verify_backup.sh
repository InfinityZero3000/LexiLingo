#!/usr/bin/env bash
# verify-backup.sh with a fake docker: it waits for pg_isready, gives up after
# READY_TIMEOUT_SECONDS, and clears only its own failure marker on success.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SCRIPT="${ROOT}/scripts/verify-backup.sh"
pass=0; failn=0
ok()  { pass=$((pass + 1)); echo "ok   $1"; }
bad() { failn=$((failn + 1)); echo "FAIL $1${2:+: $2}"; }

WORK="$(mktemp -d)"
trap 'rm -rf "${WORK}"' EXIT
mkdir -p "${WORK}/bin" "${WORK}/backups" "${WORK}/state"
printf 'select 1;\n' | gzip > "${WORK}/backups/postgres_20261206T000000Z.sql.gz"

cat > "${WORK}/bin/sudo" <<'F'
#!/usr/bin/env bash
exec "$@"
F
cat > "${WORK}/bin/docker" <<'F'
#!/usr/bin/env bash
case "$*" in
  *pg_isready*)
    n="$(cat "${WORK}/ready_calls" 2>/dev/null || echo 0)"; echo $((n + 1)) > "${WORK}/ready_calls"
    (( n + 1 > ${FAIL_READY_TIMES:-0} )) && exit 0; exit 1 ;;
  *"psql -v ON_ERROR_STOP"*) cat >/dev/null ;;
  *"psql -tAU"*) echo 5 ;;
esac
exit 0
F
chmod +x "${WORK}/bin/"*

run() {
  rm -f "${WORK}/ready_calls"
  PATH="${WORK}/bin:${PATH}" WORK="${WORK}" BACKUP_DIR="${WORK}/backups" STATE_DIR="${WORK}/state" \
  MIN_BACKUP_BYTES=1 bash "${SCRIPT}" "$@" 2>&1
}

printf 'failed_unit=lexilingo-backup-verify\ntimestamp_utc=2026-11-29T04:00:19Z\n' > "${WORK}/state/backup-failure.state"
FAIL_READY_TIMES=2 READY_TIMEOUT_SECONDS=10 run >/dev/null; code=$?
[[ ${code} -eq 0 ]] && ok "verify passes once pg_isready turns green after two failures" || bad "verify passes after retries" "exit ${code}"
[[ "$(cat "${WORK}/ready_calls")" -ge 3 ]] && ok "pg_isready was polled until ready" || bad "pg_isready polled" "$(cat "${WORK}/ready_calls")"
[[ ! -e "${WORK}/state/backup-failure.state" ]] && ok "success clears the verify failure marker" || bad "marker cleared"
grep -q '"result":"ok"' "${WORK}/state/verify-last.json" && ok "verify-last.json says ok" || bad "verify-last.json"

printf 'failed_unit=lexilingo-backup\n' > "${WORK}/state/backup-failure.state"
READY_TIMEOUT_SECONDS=5 run >/dev/null
[[ -e "${WORK}/state/backup-failure.state" ]] && ok "success keeps a failed backup's marker" || bad "backup marker kept"

printf 'failed_unit=lexilingo-backup-verify\n' > "${WORK}/state/backup-failure.state"
out="$(FAIL_READY_TIMES=99 READY_TIMEOUT_SECONDS=2 run)"; code=$?
[[ ${code} -ne 0 ]] && ok "never-ready postgres fails the verify" || bad "never ready should fail"
grep -q "never became ready within 2s" <<<"${out}" && ok "timeout is configurable and named" || bad "timeout message" "${out}"
[[ -e "${WORK}/state/backup-failure.state" ]] && ok "failure keeps the marker" || bad "marker kept on failure"
grep -q '"result":"failed"' "${WORK}/state/verify-last.json" && ok "failure recorded" || bad "failure recorded"

echo "verify-backup: ${pass} passed, ${failn} failed"
(( failn == 0 ))
