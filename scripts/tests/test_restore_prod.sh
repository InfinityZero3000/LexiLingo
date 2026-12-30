#!/usr/bin/env bash
# restore-prod.sh with a fake docker: a real-sized dump passes the header check (head closing the
# pipe used to kill gunzip with SIGPIPE, and pipefail refused every dump over ~64 KB), and a file
# that is not a pg_dump is refused before anything is dropped.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
pass=0; failn=0
ok()  { pass=$((pass + 1)); echo "ok   $1"; }
bad() { failn=$((failn + 1)); echo "FAIL $1${2:+: $2}"; }

WORK="$(mktemp -d)"; export WORK
trap 'rm -rf "${WORK}"' EXIT
mkdir -p "${WORK}/bin" "${WORK}/proj/scripts"
cp "${ROOT}/scripts/restore-prod.sh" "${ROOT}/scripts/lib-backup-common.sh" "${WORK}/proj/scripts/"
echo 'MONGODB_DATABASE=lexilingo' > "${WORK}/proj/.env.production"
{ printf -- '--\n-- PostgreSQL database dump\n--\n'; head -c 1500000 /dev/urandom | base64; } | gzip > "${WORK}/postgres_20261227T000000Z.sql.gz"
head -c 150000 /dev/urandom | base64 | gzip > "${WORK}/postgres_20261227T010000Z.sql.gz"
printf '#!/usr/bin/env bash\nexec "$@"\n' > "${WORK}/bin/sudo"
cat > "${WORK}/bin/docker" <<'F'
#!/usr/bin/env bash
echo "$*" >> "${WORK}/docker_calls"
case "$*" in
  *pg_dump*) [[ ! -e "${WORK}/dump_fails" ]] || exit 1; echo "-- safety dump" ;;
  *mongodump*) echo "mongo safety dump" | gzip ;;
  "ps "*) cat "${WORK}/running" 2>/dev/null ;;
  "inspect "*) echo healthy ;;
  *"DROP SCHEMA"*) [[ ! -e "${WORK}/drop_fails" ]] || exit 1 ;;
  *"psql -v ON_ERROR_STOP"*) cat >/dev/null ;;
esac
exit 0
F
cat > "${WORK}/bin/systemctl" <<'F'
#!/usr/bin/env bash
case "$1" in is-active) grep -qx "${*: -1}" "${WORK}/active_units" 2>/dev/null ;; *) echo "systemctl $*" >> "${WORK}/docker_calls" ;; esac
F
chmod +x "${WORK}/bin/"*
run() {
  rm -f "${WORK}/docker_calls"
  PATH="${WORK}/bin:${PATH}" SAFETY_DIR="${WORK}/safety" DEPLOY_LOCK="${WORK}/no-such-dir/lock" bash "${WORK}/proj/scripts/restore-prod.sh" --force "$@" 2>&1 < /dev/null
}

out="$(run --postgres-backup "${WORK}/postgres_20261227T000000Z.sql.gz")"; rc=$?
[[ $rc -eq 0 && "${out}" == *"Restore completed"* ]] && ok "a 2 MB dump passes the header check and restores" || bad "large dump" "rc=${rc} ${out}"
grep -q "DROP SCHEMA public CASCADE" "${WORK}/docker_calls" && ok "the schema is replaced" || bad "no DROP SCHEMA call"

out="$(run --postgres-backup "${WORK}/postgres_20261227T010000Z.sql.gz")"; rc=$?
[[ $rc -ne 0 && "${out}" == *"does not look like a pg_dump"* ]] && ok "a file that is not a dump is refused" || bad "non-dump" "rc=${rc} ${out}"
[[ ! -f "${WORK}/docker_calls" ]] && ok "nothing reaches docker when refused" || bad "docker was called" "$(cat "${WORK}/docker_calls")"

# ---- the application around a restore
GOOD="${WORK}/postgres_20261227T000000Z.sql.gz"
head -c 60000 /dev/urandom | base64 | gzip > "${WORK}/mongodb_20261227T000000Z.archive.gz"
printf 'lexilingo-postgres\nlexilingo-gateway\nlexilingo-long-worker\nlexilingo-reminder-worker\nlexilingo-backend-service\nlexilingo-backend-service-b\nlexilingo-ai-service\n' > "${WORK}/running"
printf 'lexilingo-sentinel.service\nlexilingo-auto-deploy.timer\n' > "${WORK}/active_units"
ALL="lexilingo-ai-service lexilingo-backend-service lexilingo-backend-service-b lexilingo-reminder-worker lexilingo-long-worker"
starts() { sed -n 's/^start //p' "${WORK}/docker_calls" | xargs; }
line_of() { grep -nF -- "$1" "${WORK}/docker_calls" | head -n 1 | cut -d: -f1; }

out="$(run --postgres-backup "${GOOD}")"; rc=$?
[[ $rc -eq 0 ]] && ok "restore under a running application succeeds" || bad "restore with app" "rc=${rc} ${out}"
s="$(line_of "stop -t 60 ${ALL}")"; g="$(line_of "systemctl stop lexilingo-sentinel.service")"; d="$(line_of "pg_dump")"; x="$(line_of "DROP SCHEMA")"
[[ -n "${s}" && -n "${g}" && ${g} -lt ${s} && ${s} -lt ${d} && ${d} -lt ${x} ]] \
  && ok "sentinel paused, application stopped, snapshot, then the schema" || bad "order" "$(cat "${WORK}/docker_calls")"
[[ "$(starts)" == "lexilingo-ai-service lexilingo-backend-service lexilingo-backend-service-b" ]] \
  && ok "the API starts again, the first backend before the second" || bad "starts" "$(starts)"
[[ "${out}" == *"notification_campaign_jobs"* && "${out}" == *"docker start lexilingo-reminder-worker lexilingo-long-worker"* \
  && "${out}" == *"systemctl start lexilingo-sentinel.service lexilingo-auto-deploy.timer"* ]] \
  && ok "the workers wait for the operator, with the commands" || bad "worker message" "${out}"
grep -q "systemctl start" "${WORK}/docker_calls" && bad "the sentinel would restart the workers" || ok "the sentinel stays paused while they wait"

out="$(run --mongo-backup "${WORK}/mongodb_20261227T000000Z.archive.gz")"; rc=$?
[[ $rc -eq 0 && "$(starts)" == "${ALL}" ]] && ok "a mongo restore starts the workers too" || bad "mongo" "rc=${rc} $(starts) ${out}"
grep -q "systemctl start lexilingo-sentinel.service" "${WORK}/docker_calls" && ok "and resumes the sentinel" || bad "sentinel not resumed"

: > "${WORK}/dump_fails"; out="$(run --postgres-backup "${GOOD}")"; rc=$?; rm "${WORK}/dump_fails"
[[ $rc -ne 0 && "$(starts)" == "${ALL}" && "${out}" != *"RESTORE FAILED"* ]] \
  && ok "a failure before the first change starts everything again" || bad "early failure" "rc=${rc} $(starts) ${out}"
grep -q "DROP SCHEMA" "${WORK}/docker_calls" && bad "schema dropped without a snapshot" || ok "nothing was dropped"

: > "${WORK}/drop_fails"; out="$(run --postgres-backup "${GOOD}")"; rc=$?; rm "${WORK}/drop_fails"
[[ $rc -ne 0 && -z "$(starts)" && "${out}" == *"RESTORE FAILED"* && "${out}" == *"docker start ${ALL}"* ]] \
  && ok "after a failed overwrite the application stays down, with the commands" || bad "late failure" "rc=${rc} $(starts) ${out}"

printf 'lexilingo-postgres\nlexilingo-mongodb\n' > "${WORK}/running"; : > "${WORK}/active_units"
out="$(run --postgres-backup "${GOOD}")"; rc=$?
[[ $rc -eq 0 && -z "$(starts)" ]] && ok "on a new server with no application nothing is started" || bad "new server" "rc=${rc} ${out}"

echo "${pass} passed, ${failn} failed"
(( failn == 0 ))
