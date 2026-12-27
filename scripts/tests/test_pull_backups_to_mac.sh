#!/usr/bin/env bash
# pull-backups-to-mac.sh against a fake server (ssh and rsync read a local directory tree):
# the dumps arrive before the server state, an optional file missing on the server is a warning,
# a missing env file fails the run after the dumps landed, and old state history is pruned.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
pass=0; failn=0
ok()  { pass=$((pass + 1)); echo "ok   $1"; }
bad() { failn=$((failn + 1)); echo "FAIL $1${2:+: $2}"; }

WORK="$(mktemp -d)"; export WORK
trap 'rm -rf "${WORK}"' EXIT
mkdir -p "${WORK}/bin"

cat > "${WORK}/bin/ssh" <<'F'
#!/usr/bin/env bash
while [[ "$1" == -o ]]; do shift 2; done
shift   # host
cmd="$*"
case "${cmd}" in
  true) exit 0 ;;
  *"for p in"*)
    for p in ${cmd##*\' sh }; do [[ -e "${WORK}/remote${p}" ]] && echo "${p}"; done; exit 0 ;;
  *" find "*)
    paths="${cmd#*-- find }"; paths="${paths%% -printf*}"
    for p in ${paths}; do echo "1000:1000 600 ${p}"; done ;;
  *"test -d "*) [[ -d "${WORK}/remote${cmd##*test -d }" ]] ;;
  *"lxc config show"*) echo "config: {}" ;;
  *) echo "fake ssh: unexpected ${cmd}" >&2; exit 2 ;;
esac
F
cat > "${WORK}/bin/rsync" <<'F'
#!/usr/bin/env bash
files_from=""; args=()
for a in "$@"; do
  case "$a" in
    --files-from=*) files_from="${a#--files-from=}" ;;
    -*) ;;
    *) args+=("$a") ;;
  esac
done
src="${args[${#args[@]}-2]}"; dest="${args[${#args[@]}-1]}"
echo "rsync ${src}" >> "${WORK}/calls"
src="${WORK}/remote${src#*:}"
mkdir -p "${dest}"
if [[ -n "${files_from}" ]]; then
  while read -r f; do
    [[ -e "${src}/${f}" ]] || exit 23
    mkdir -p "$(dirname "${dest}/${f}")" && cp "${src}/${f}" "${dest}/${f}"
  done < "${files_from}"
  exit 0
fi
[[ -d "${src}" ]] || exit 23
cp -R "${src}/." "${dest}/"
F
# The script is written for macOS date (-v); translate it where date is GNU.
cat > "${WORK}/bin/date" <<'F'
#!/usr/bin/env bash
if /bin/date -v-1H >/dev/null 2>&1; then exec /bin/date "$@"; fi
out=()
for a in "$@"; do
  if [[ "$a" =~ ^-v-([0-9]+)([Hd])$ ]]; then
    unit=hours; [[ "${BASH_REMATCH[2]}" == d ]] && unit=days
    out+=(-d "${BASH_REMATCH[1]} ${unit} ago")
  else out+=("$a"); fi
done
exec /bin/date "${out[@]}"
F
printf '#!/bin/sh\nexit 0\n' > "${WORK}/bin/sleep"
printf '#!/bin/sh\nexit 0\n' > "${WORK}/bin/osascript"
chmod +x "${WORK}/bin/"*

server() {
  rm -rf "${WORK}/remote" "${WORK}/dest" "${WORK}/calls"
  local r="${WORK}/remote/opt/lexilingo" stamp
  stamp="$(date -u +%Y%m%dT%H0000Z)"
  mkdir -p "${r}/backups" "${r}/backend-service/data/media" "${r}/ai-service/data" "${r}/.deploy" \
    "${WORK}/remote/var/lib/lexilingo/auto-deploy" "${WORK}/remote/etc/lexilingo-alerts" \
    "${WORK}/remote/home/ubuntu/workplace/gateway/conf.d/lexilingo"
  echo dump > "${r}/backups/postgres_${stamp}.sql.gz"
  echo dump > "${r}/backups/mongodb_${stamp}.archive.gz"
  (cd "${r}/backups" && for f in postgres_* mongodb_*; do
    echo "$(shasum -a 256 "$f" | cut -d' ' -f1)  /opt/lexilingo/backups/$f"; done > "manifest_${stamp}.txt")
  for f in .env.production .env.production.secrets backend-service/firebase-service-account.json \
    backend-service/.env ai-service/.env; do echo "KEY=1" > "${r}/${f}"; done
  echo tags > "${WORK}/remote/var/lib/lexilingo/auto-deploy/image-tags.env"
  echo hook > "${WORK}/remote/etc/lexilingo-alerts/capacity-watch.env"
  echo vhost > "${WORK}/remote/home/ubuntu/workplace/gateway/conf.d/lexilingo/site.conf"
}
run() {
  PATH="${WORK}/bin:${PATH}" LEXILINGO_BACKUP_DEST="${WORK}/dest" bash "${ROOT}/scripts/pull-backups-to-mac.sh" 2>&1 < /dev/null
}
D="${WORK}/dest"

server
out="$(run)"; rc=$?
[[ $rc -eq 0 ]] && grep -q '^status=ok' "${D}/LAST_RUN" && ok "a full server pulls cleanly" || bad "full pull" "rc=${rc} ${out}"
first_db="$(grep -n '/backups/' "${WORK}/calls" | head -1 | cut -d: -f1)"
first_state="$(grep -n 'rsync ovh-vps:/opt/lexilingo/$' "${WORK}/calls" | head -1 | cut -d: -f1)"
[[ -n "${first_db}" && -n "${first_state}" && "${first_db}" -lt "${first_state}" ]] \
  && ok "the dumps are pulled before the server state" || bad "order" "$(cat "${WORK}/calls")"
[[ -f "${D}/server-state/checkout/.env.production.secrets" && -f "${D}/server-state/var-lib-lexilingo/auto-deploy/image-tags.env" \
  && -f "${D}/server-state/host/edge-vhost/site.conf" ]] && ok "env, deploy state and edge vhost are copied" || bad "state files"
grep -q ' /opt/lexilingo/ai-service/.env$' "${D}/server-state/ownership.txt" && ok "ownership lists the copied paths" \
  || bad "ownership" "$(cat "${D}/server-state/ownership.txt" 2>/dev/null)"

server
rm "${WORK}/remote/opt/lexilingo/backend-service/.env" "${WORK}/remote/opt/lexilingo/ai-service/.env"
rm -r "${WORK}/remote/etc/lexilingo-alerts" "${WORK}/remote/opt/lexilingo/.deploy"
out="$(run)"; rc=$?
[[ $rc -eq 0 ]] && grep -q '^status=ok' "${D}/LAST_RUN" && ok "optional files missing on the server do not fail the pull" \
  || bad "optional missing" "rc=${rc} ${out}"
[[ "${out}" == *"WARNING: /opt/lexilingo/ai-service/.env is not on the server"* ]] && ok "each missing path is named" || bad "no warning" "${out}"
! grep -q 'ai-service/.env' "${D}/server-state/ownership.txt" && ok "ownership skips missing paths" || bad "ownership lists a missing path"

server
rm "${WORK}/remote/opt/lexilingo/.env.production.secrets"
out="$(run)"; rc=$?
[[ $rc -ne 0 ]] && grep -q '^status=failed' "${D}/LAST_RUN" && ok "a missing env file fails the run" || bad "secrets missing" "rc=${rc} ${out}"
[[ -n "$(grep '^manifest_' "${D}/db/.verified" 2>/dev/null)" ]] && ok "the dumps still landed and were verified" || bad "no verified set"

server
mkdir -p "${D}/server-state-history/20200101T000000Z/checkout" "${D}/server-state-history/$(date -u +%Y%m%dT000000Z)/checkout"
out="$(run)"; rc=$?
[[ ! -d "${D}/server-state-history/20200101T000000Z" && -d "${D}/server-state-history/$(date -u +%Y%m%dT000000Z)" ]] \
  && ok "state history older than KEEP_DAYS is pruned, recent kept" || bad "history prune" "$(ls "${D}/server-state-history")"

echo "${pass} passed, ${failn} failed"
(( failn == 0 ))
