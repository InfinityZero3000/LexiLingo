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
mkdir -p "${WORK}/bin"
{ printf -- '--\n-- PostgreSQL database dump\n--\n'; head -c 1500000 /dev/urandom | base64; } | gzip > "${WORK}/postgres_20261227T000000Z.sql.gz"
head -c 150000 /dev/urandom | base64 | gzip > "${WORK}/postgres_20261227T010000Z.sql.gz"
printf '#!/usr/bin/env bash\nexec "$@"\n' > "${WORK}/bin/sudo"
cat > "${WORK}/bin/docker" <<'F'
#!/usr/bin/env bash
echo "$*" >> "${WORK}/docker_calls"
case "$*" in
  *pg_dump*) echo "-- safety dump" ;;
  *"psql -v ON_ERROR_STOP"*) cat >/dev/null ;;
esac
exit 0
F
chmod +x "${WORK}/bin/"*
run() {
  rm -f "${WORK}/docker_calls"
  PATH="${WORK}/bin:${PATH}" SAFETY_DIR="${WORK}/safety" bash "${ROOT}/scripts/restore-prod.sh" --force "$@" 2>&1 < /dev/null
}

out="$(run --postgres-backup "${WORK}/postgres_20261227T000000Z.sql.gz")"; rc=$?
[[ $rc -eq 0 && "${out}" == *"Restore completed"* ]] && ok "a 2 MB dump passes the header check and restores" || bad "large dump" "rc=${rc} ${out}"
grep -q "DROP SCHEMA public CASCADE" "${WORK}/docker_calls" && ok "the schema is replaced" || bad "no DROP SCHEMA call"

out="$(run --postgres-backup "${WORK}/postgres_20261227T010000Z.sql.gz")"; rc=$?
[[ $rc -ne 0 && "${out}" == *"does not look like a pg_dump"* ]] && ok "a file that is not a dump is refused" || bad "non-dump" "rc=${rc} ${out}"
[[ ! -f "${WORK}/docker_calls" ]] && ok "nothing reaches docker when refused" || bad "docker was called" "$(cat "${WORK}/docker_calls")"

echo "${pass} passed, ${failn} failed"
(( failn == 0 ))
