#!/usr/bin/env bash
# backup-prod.sh with fake docker/age/rclone: a partial set goes, a complete local set stays when only the
# off-site copy fails, and a run stopped by systemd's timeout is recorded as failed.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
pass=0; failn=0
ok()  { pass=$((pass + 1)); echo "ok   $1"; }
bad() { failn=$((failn + 1)); echo "FAIL $1${2:+: $2}"; }

WORK="$(mktemp -d)"; export WORK
trap 'rm -rf "${WORK}"' EXIT
mkdir -p "${WORK}/bin" "${WORK}/proj/scripts"
cp "${ROOT}/scripts/backup-prod.sh" "${ROOT}/scripts/lib-backup-common.sh" "${WORK}/proj/scripts/"
echo 'MONGODB_DATABASE=lexilingo' > "${WORK}/proj/.env.production"
printf '#!/usr/bin/env bash\nexec "$@"\n' > "${WORK}/bin/sudo"
cat > "${WORK}/bin/docker" <<'F'
#!/usr/bin/env bash
case "$*" in
  *pg_dump*) head -c 20000 /dev/urandom | base64 ;;
  *mongodump*)
    if [[ -e "${WORK}/mongo_hangs" ]]; then : > "${WORK}/hanging"; exec sleep 30; fi
    [[ ! -e "${WORK}/mongo_fails" ]] || exit 1
    head -c 20000 /dev/urandom | base64 | gzip ;;
esac
F
command -v sha256sum >/dev/null || printf '#!/usr/bin/env bash\nshasum -a 256 "$@"\n' > "${WORK}/bin/sha256sum"  # macOS
cat > "${WORK}/bin/age" <<'F'
#!/usr/bin/env bash
while [[ "$1" != -o ]]; do shift; done
{ echo "age-encryption.org/v1"; cat "$3"; } > "$2"
F
printf '#!/usr/bin/env bash\nexit 1\n' > "${WORK}/bin/rclone"
chmod +x "${WORK}/bin/"*
backup() {
  rm -rf "${WORK}/state"
  PATH="${WORK}/bin:${PATH}" BACKUP_DIR="${WORK}/backups" STATE_DIR="${WORK}/state" AGE_BIN="${WORK}/bin/age" \
    RCLONE_BIN="${WORK}/bin/rclone" exec bash "${WORK}/proj/scripts/backup-prod.sh" < /dev/null
}
files() { ls "${WORK}/backups" 2>/dev/null | sed -E 's/_[0-9TZ]+//' | sort | xargs; }
status() { cat "${WORK}/state/backup-last.json" 2>/dev/null; }
SET="manifest.txt mongodb.archive.gz postgres.sql.gz"

out="$(backup 2>&1)"; rc=$?
[[ $rc -eq 0 && "$(files)" == "${SET}" && "$(status)" == *'"result":"ok"'* ]] && ok "a good run leaves a set and an ok status" || bad "good run" "rc=${rc} $(files) $(status) ${out}"

rm -rf "${WORK}/backups"; : > "${WORK}/mongo_fails"
out="$(backup 2>&1)"; rc=$?; rm "${WORK}/mongo_fails"
[[ $rc -ne 0 && -z "$(files)" && "$(status)" == *'"result":"failed"'* ]] && ok "a failed dump leaves no partial set" || bad "partial set" "rc=${rc} $(files) $(status)"

rm -rf "${WORK}/backups"
out="$(OFFSITE_RCLONE_REMOTE=b2:x AGE_RECIPIENTS=age1x backup 2>&1)"; rc=$?
[[ $rc -ne 0 ]] && ok "a failed off-site copy fails the run" || bad "off-site exit code" "${out}"
[[ "$(files)" == "${SET}" ]] && ok "the verified local set stays, its encrypted copies go" || bad "off-site failure" "$(files)"
[[ "$(status)" == *'"result":"failed"'* && "$(status)" == *"local set is complete"* ]] && ok "the status says which part failed" || bad "status" "$(status)"

rm -rf "${WORK}/backups"; : > "${WORK}/mongo_hangs"; rm -f "${WORK}/hanging"
backup > "${WORK}/hung.log" 2>&1 & pid=$!
for _ in $(seq 1 100); do [[ -e "${WORK}/hanging" ]] && break; sleep 0.1; done
# Like systemd: every process of the unit gets the signal at once.
# shellcheck disable=SC2046
kill -TERM "${pid}" $(pgrep -P "${pid}")
wait "${pid}"; rc=$?
[[ $rc -ne 0 && -z "$(files)" && "$(status)" == *'"result":"failed"'* ]] && ok "a run stopped by the timeout is a failure and leaves no partial set" || bad "timeout" "rc=${rc} $(files) $(status) $(cat "${WORK}/hung.log")"

echo "${pass} passed, ${failn} failed"
(( failn == 0 ))
