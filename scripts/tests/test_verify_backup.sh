#!/usr/bin/env bash
# verify-backup.sh with a fake docker: it waits for pg_isready, gives up after
# READY_TIMEOUT_SECONDS, clears only its own failure marker on success, and restores the Mongo
# archive too (empty collection, failed mongorestore and a missing archive each fail the verify).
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
printf 'archive\n' | gzip > "${WORK}/backups/mongodb_20261206T000000Z.archive.gz"

cat > "${WORK}/bin/sudo" <<'F'
#!/usr/bin/env bash
exec "$@"
F
cat > "${WORK}/bin/docker" <<'F'
#!/usr/bin/env bash
case "$*" in
  "rm "*) echo "$*" >> "${WORK}/docker_rm" ;;
  *pg_isready*)
    n="$(cat "${WORK}/ready_calls" 2>/dev/null || echo 0)"; echo $((n + 1)) > "${WORK}/ready_calls"
    (( n + 1 > ${FAIL_READY_TIMES:-0} )) && exit 0; exit 1 ;;
  *"psql -v ON_ERROR_STOP"*) cat >/dev/null ;;
  *"psql -tAU"*) echo 5 ;;
  *mongosh*ping*)
    n="$(cat "${WORK}/mongo_ping_calls" 2>/dev/null || echo 0)"; echo $((n + 1)) > "${WORK}/mongo_ping_calls"
    (( n + 1 > ${FAIL_MONGO_PING_TIMES:-0} )) && echo 1 || echo 0 ;;
  *mongorestore*) cat >/dev/null; [[ -n "${FAIL_MONGORESTORE:-}" ]] && exit 1 ;;
  *countDocuments*) echo "${MONGO_COUNT:-7}" ;;
esac
exit 0
F
chmod +x "${WORK}/bin/"*

run() {
  rm -f "${WORK}/ready_calls" "${WORK}/mongo_ping_calls"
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

# Mongo: the newest dump is restored too, not just checked for gzip integrity.
out="$(FAIL_MONGO_PING_TIMES=2 READY_TIMEOUT_SECONDS=10 run)"; code=$?
[[ ${code} -eq 0 ]] && ok "mongo restore passes once mongod answers ping" || bad "mongo restore passes" "${out}"
[[ "$(cat "${WORK}/mongo_ping_calls")" -ge 3 ]] && ok "mongod was pinged until ready" || bad "mongod pinged"
grep -q "lexi_messages: 7 documents" <<<"${out}" && ok "required collections are counted" || bad "collections counted" "${out}"
grep -q '"mongo":"mongodb_20261206T000000Z.archive.gz"' "${WORK}/state/verify-last.json" && ok "verify-last.json names the mongo archive" || bad "mongo named in status"

out="$(MONGO_COUNT=0 run)"; code=$?
[[ ${code} -ne 0 ]] && grep -q "restored but empty" <<<"${out}" && ok "an empty restored collection fails the verify" || bad "empty collection" "${out}"

out="$(FAIL_MONGORESTORE=1 run)"; code=$?
[[ ${code} -ne 0 ]] && grep -q "mongorestore failed" <<<"${out}" && ok "a failed mongorestore fails the verify" || bad "mongorestore failure" "${out}"

out="$(FAIL_MONGO_PING_TIMES=99 READY_TIMEOUT_SECONDS=2 run)"; code=$?
[[ ${code} -ne 0 ]] && grep -q "mongod never became ready within 2s" <<<"${out}" && ok "never-ready mongod fails the verify" || bad "mongod never ready" "${out}"

mv "${WORK}/backups/mongodb_20261206T000000Z.archive.gz" "${WORK}/mongo.hold"
out="$(run)"; code=$?
[[ ${code} -ne 0 ]] && grep -q "no mongodb backup found" <<<"${out}" && ok "a set without a mongo archive fails the verify" || bad "missing mongo archive" "${out}"
mv "${WORK}/mongo.hold" "${WORK}/backups/mongodb_20261206T000000Z.archive.gz"

# The images declare a VOLUME: without -v each run leaves a restored copy of the database on disk.
total="$(wc -l < "${WORK}/docker_rm")"; with_v="$(grep -cE '^rm (-f -v|-v -f|-fv|-vf) ' "${WORK}/docker_rm")"
(( total > 0 && total == with_v )) && ok "the restored copies' volumes are deleted, on success and failure" || bad "volumes deleted" "${with_v} of ${total}"

echo "verify-backup: ${pass} passed, ${failn} failed"
(( failn == 0 ))
