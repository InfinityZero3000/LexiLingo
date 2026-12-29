#!/usr/bin/env bash
# capacity-watch.sh against fake docker/df/vmstat/log inputs: each breach, dedup,
# recovery, and that --report sends nothing. Runs on GNU and BSD userland.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
SCRIPT="${ROOT}/scripts/capacity-watch.sh"
pass=0; failn=0
ok()  { pass=$((pass + 1)); echo "ok   $1"; }
bad() { failn=$((failn + 1)); echo "FAIL $1${2:+: $2}"; }
expect_contains() { if grep -qF -- "$3" <<<"$2"; then ok "$1"; else bad "$1" "missing '$3' in: $2"; fi; }
expect_lacks()    { if grep -qF -- "$3" <<<"$2"; then bad "$1" "unexpected '$3' in: $2"; else ok "$1"; fi; }

WORK="$(mktemp -d)"
trap 'rm -rf "${WORK}"' EXIT
FIX="${WORK}/fix"; STATE="${WORK}/state"; OUT="${WORK}/out"
mkdir -p "${FIX}" "${STATE}" "${OUT}" "${WORK}/bin"

NOW=1796533000
iso_of() { date -u -d "@$1" +%Y-%m-%dT%H:%M:%S 2>/dev/null || date -u -r "$1" +%Y-%m-%dT%H:%M:%S; }

# ---- fakes: they read their answers from ${FIX}
cat > "${WORK}/bin/docker" <<'E'
#!/usr/bin/env bash
case "$1" in
  stats)   cat "${FIX}/stats" ;;
  ps)      case "$*" in *Names*) printf 'lexilingo-backend-service\nlexilingo-grafana\n' ;; *) echo "id1 id2" ;; esac ;;
  logs)    for name; do :; done; if [[ -e "${FIX}/logs.${name}" ]]; then cat "${FIX}/logs.${name}" >&2; fi ;;
  volume)  [[ -e "${FIX}/volumes" ]] || exit 1; cat "${FIX}/volumes" ;;
  inspect) case "$*" in *Health*) cat "${FIX}/health" ;; *) cat "${FIX}/inspect" ;; esac ;;
  exec)    case "$*" in *redis-cli*) printf 'expired_keys:9\r\nevicted_keys:%s\r\n' "$(cat "${FIX}/evicted")" ;; *send_ops_alert*) [[ "$3" == "$(cat "${FIX}/mail_from")" ]] || exit 1; echo "from $3" >> "${OUT}/mail"; cat >> "${OUT}/mail" ;; *python*) cat > "${OUT}/ops_body"; echo 200 ;; esac ;;
esac
E
cat > "${WORK}/bin/df" <<'E'
#!/usr/bin/env bash
echo "Filesystem 1024-blocks Used Available Capacity Mounted on"
echo "/dev/loop3 $(cut -d' ' -f1 "${FIX}/df") $(cut -d' ' -f2 "${FIX}/df") 0 0% /"
E
cat > "${WORK}/bin/psql" <<'E'
#!/usr/bin/env bash
cat "${FIX}/pg"
E
cat > "${WORK}/bin/logger" <<'E'
#!/usr/bin/env bash
echo "$*" >> "${OUT}/logger"
E
cat > "${WORK}/bin/curl" <<'E'
#!/usr/bin/env bash
echo "$*" >> "${OUT}/curl"
E
cat > "${WORK}/bin/opspush" <<'E'
#!/usr/bin/env bash
cat >> "${OUT}/ops_body"
E
chmod +x "${WORK}"/bin/*

healthy() {
  echo "35651584 12000000" > "${FIX}/df"                 # ~66% free
  printf 'lexilingo-backend-service 23.2%%\nlexilingo-postgres 33.5%%\n' > "${FIX}/stats"
  printf '/lexilingo-backend-service 0 false\n/lexilingo-postgres 0 false\n' > "${FIX}/inspect"
  printf '/lexilingo-backend-service running healthy unless-stopped\n/lexilingo-reminder-worker running healthy unless-stopped\n/lexilingo-verify-1 exited none no\n' > "${FIX}/health"
  echo lexilingo-backend-service > "${FIX}/mail_from"
  rm -f "${FIX}"/logs.*
  echo "38 100" > "${FIX}/pg"
  printf 'v1\nv2\n' > "${FIX}/volumes"
  echo 0 > "${FIX}/evicted"
  printf 'pswpin 1000\npswpout 5\n' > "${FIX}/vmstat"
  : > "${OUT}/logger"; : > "${OUT}/curl"; : > "${OUT}/ops_body"; : > "${OUT}/mail"
}
# Gateway log: $1 requests at NOW-60s, of which $2 are 502, plus old lines that must be ignored.
write_log() {
  local total="$1" errs="$2" t i st old
  t="$(iso_of $((NOW - 60)))+00:00"; old="$(iso_of $((NOW - 3600)))+00:00"
  : > "${FIX}/access.log"
  for ((i = 0; i < 40; i++)); do
    echo "{\"time\":\"${old}\",\"method\":\"GET\",\"uri\":\"/x\",\"status\":502,\"request_time\":0.1}" >> "${FIX}/access.log"
  done
  for ((i = 0; i < total; i++)); do
    st=200; ((i < errs)) && st=502
    echo "{\"time\":\"${t}\",\"method\":\"GET\",\"uri\":\"/x\",\"status\":${st},\"request_time\":0.1,\"user_agent\":\"a \\\"status\\\":500\"}" >> "${FIX}/access.log"
  done
}

run() {
  FIX="${FIX}" OUT="${OUT}" STATE_DIR="${STATE}" NOW_EPOCH="${NOW}" \
  DOCKER="${WORK}/bin/docker" DF="${WORK}/bin/df" PSQL_CMD="${WORK}/bin/psql" \
  LOGGER="${WORK}/bin/logger" CURL="${WORK}/bin/curl" OPS_PUSH_CMD="${WORK}/bin/opspush" \
  VMSTAT_FILE="${FIX}/vmstat" GATEWAY_LOG="${FIX}/access.log" ALERT_WEBHOOK_URL="${ALERT_WEBHOOK_URL-http://hook.invalid/x}" \
  "$@"
}
reset() { rm -rf "${STATE}"; mkdir -p "${STATE}"; healthy; write_log 100 0; }

# ---- 1. healthy: baseline run alerts nothing
reset
out="$(run bash "${SCRIPT}")"
expect_contains "healthy run reports no change" "${out}" "no change"
[[ ! -s "${OUT}/logger" ]] && ok "healthy run logs nothing" || bad "healthy run logs nothing" "$(cat "${OUT}/logger")"
[[ ! -e "${STATE}/capacity-alert.state" ]] && ok "no marker while healthy" || bad "no marker while healthy"
[[ -s "${STATE}/capacity-watch.state" ]] && ok "state file written" || bad "state file written"

# ---- 2. disk: warn, crit, quota override
reset; echo "35651584 28500000" > "${FIX}/df"            # ~20.1% free: ok
run bash "${SCRIPT}" >/dev/null; [[ ! -s "${OUT}/logger" ]] && ok "disk at 20.1% free is ok" || bad "disk at 20.1% free is ok"
reset; echo "35651584 30000000" > "${FIX}/df"            # 15.9% free: warn
out="$(run bash "${SCRIPT}")"
expect_contains "disk warn alerts" "$(cat "${OUT}/logger")" "BREACH [warn] disk"
expect_contains "disk warn reaches webhook" "$(cat "${OUT}/curl")" "BREACH [warn] disk"
expect_contains "disk warn reaches ops pipeline" "$(cat "${OUT}/ops_body")" '"route":"/capacity/disk"'
expect_contains "ops event is a 503 for service capacity-watch" "$(cat "${OUT}/ops_body")" '"service":"capacity-watch"'
expect_contains "ops event status" "$(cat "${OUT}/ops_body")" '"status":503'
[[ -s "${STATE}/capacity-alert.state" ]] && ok "marker written on breach" || bad "marker written on breach"
reset; echo "35651584 33000000" > "${FIX}/df"            # 7.4% free: crit
run bash "${SCRIPT}" >/dev/null
expect_contains "disk crit alerts" "$(cat "${OUT}/logger")" "BREACH [crit] disk"
reset; echo "35651584 26000000" > "${FIX}/df"            # 27% free by df, 19.4% against a 30 GiB quota
DISK_QUOTA_GIB=30 run bash "${SCRIPT}" >/dev/null
expect_contains "disk quota override is applied" "$(cat "${OUT}/logger")" "BREACH [warn] disk"
expect_contains "disk detail shows the quota total" "$(cat "${OUT}/logger")" "total 30 GiB"

# ---- 2b. VPS disk, written into the container by a timer on the VPS
reset; echo "$((NOW - 60)) 75076664 60909972" > "${STATE}/host-disk"   # 18.9% free
run bash "${SCRIPT}" >/dev/null; [[ ! -s "${OUT}/logger" ]] && ok "VPS disk at 18.9% free is ok" || bad "VPS disk at 18.9% free is ok"
reset; echo "$((NOW - 60)) 75076664 66000000" > "${STATE}/host-disk"   # 12.1% free
run bash "${SCRIPT}" >/dev/null
expect_contains "VPS disk warn alerts" "$(cat "${OUT}/logger")" "BREACH [warn] hostdisk"
reset; echo "$((NOW - 7200)) 75076664 60909972" > "${STATE}/host-disk"
run bash "${SCRIPT}" >/dev/null
expect_contains "a VPS disk reading that stopped alerts" "$(cat "${OUT}/logger")" "120 minutes old"
reset; expect_contains "no VPS disk reading is a skip" "$(run bash "${SCRIPT}" --report)" "SKIP  hostdisk"

# ---- 2c. redis evictions: a rising counter, not its total
reset; echo 500 > "${FIX}/evicted"; run bash "${SCRIPT}" >/dev/null
[[ ! -s "${OUT}/logger" ]] && ok "old evictions are the baseline" || bad "old evictions are the baseline"
echo 512 > "${FIX}/evicted"; run bash "${SCRIPT}" >/dev/null
expect_contains "new evictions alert" "$(cat "${OUT}/logger")" "evicted 12 keys"

# ---- 3. swap: needs two consecutive runs over the limit
reset; run bash "${SCRIPT}" >/dev/null                    # baseline pswpin=1000 at NOW
export NOW_SAVE="${NOW}"
NOW=$((NOW_SAVE + 300)); printf 'pswpin 61000\n' > "${FIX}/vmstat"   # 200 pages/s
run bash "${SCRIPT}" >/dev/null
[[ ! -s "${OUT}/logger" ]] && ok "one run over the swap limit alerts nothing" || bad "one run over the swap limit alerts nothing"
NOW=$((NOW_SAVE + 600)); printf 'pswpin 121000\n' > "${FIX}/vmstat"
run bash "${SCRIPT}" >/dev/null
expect_contains "two consecutive runs over the swap limit alert" "$(cat "${OUT}/logger")" "BREACH [warn] swap"
: > "${OUT}/logger"
NOW=$((NOW_SAVE + 900)); printf 'pswpin 181000\n' > "${FIX}/vmstat"
run bash "${SCRIPT}" >/dev/null
[[ ! -s "${OUT}/logger" ]] && ok "swap breach is not repeated" || bad "swap breach is not repeated" "$(cat "${OUT}/logger")"
NOW=$((NOW_SAVE + 1200)); printf 'pswpin 181010\n' > "${FIX}/vmstat"
run bash "${SCRIPT}" >/dev/null
expect_contains "swap recovery is announced" "$(cat "${OUT}/logger")" "RECOVERED swap"
NOW="${NOW_SAVE}"

# ---- 3b. swap: not judged right after a deploy
reset; run bash "${SCRIPT}" >/dev/null
mkdir -p "${STATE}/auto-deploy"; : > "${STATE}/auto-deploy/image-tags.env"
deployed="$(date -r "${STATE}/auto-deploy/image-tags.env" +%s)"
NOW=$((deployed + 300)); printf 'pswpin 999999999\n' > "${FIX}/vmstat"
run bash "${SCRIPT}" >/dev/null
NOW=$((deployed + 600)); printf 'pswpin 1999999999\n' > "${FIX}/vmstat"
run bash "${SCRIPT}" >/dev/null
[[ ! -s "${OUT}/logger" ]] && ok "swap during the deploy grace alerts nothing" || bad "swap during the deploy grace alerts nothing" "$(cat "${OUT}/logger")"
NOW=$((deployed + 900)); printf 'pswpin 2000999999\n' > "${FIX}/vmstat"
run bash "${SCRIPT}" >/dev/null
[[ ! -s "${OUT}/logger" ]] && ok "the first run after the grace is only the first hit" || bad "the first run after the grace is only the first hit"
NOW=$((deployed + 1200)); printf 'pswpin 2001999999\n' > "${FIX}/vmstat"
run bash "${SCRIPT}" >/dev/null
expect_contains "swap that outlasts the grace still alerts" "$(cat "${OUT}/logger")" "BREACH [warn] swap"
NOW="${NOW_SAVE}"

# ---- 4. memory
reset; printf 'lexilingo-backend-service 94.1%%\nlexilingo-postgres 33.5%%\n' > "${FIX}/stats"
run bash "${SCRIPT}" >/dev/null
expect_contains "container over 90% of its limit alerts" "$(cat "${OUT}/logger")" "BREACH [warn] mem.lexilingo-backend-service"
expect_lacks "healthy container is not named" "$(cat "${OUT}/logger")" "mem.lexilingo-postgres"

# ---- 5. restart count and OOM are events relative to the previous run
reset; run bash "${SCRIPT}" >/dev/null
printf '/lexilingo-backend-service 2 false\n/lexilingo-postgres 0 false\n' > "${FIX}/inspect"
run bash "${SCRIPT}" >/dev/null
expect_contains "restart count increase alerts" "$(cat "${OUT}/logger")" "RestartCount 0 -> 2"
: > "${OUT}/logger"; run bash "${SCRIPT}" >/dev/null
[[ ! -s "${OUT}/logger" ]] && ok "restart alert is not repeated" || bad "restart alert is not repeated"
printf '/lexilingo-backend-service 2 false\n/lexilingo-postgres 0 true\n' > "${FIX}/inspect"
run bash "${SCRIPT}" >/dev/null
expect_contains "OOMKilled flipping to true alerts" "$(cat "${OUT}/logger")" "OOMKilled"
printf '/lexilingo-backend-service 0 false\n/lexilingo-postgres 0 false\n' > "${FIX}/inspect"
: > "${OUT}/logger"; run bash "${SCRIPT}" >/dev/null
[[ ! -s "${OUT}/logger" ]] && ok "a recreated container (count drops) is not an alert" || bad "recreated container alerts"

# ---- 5b. a container that stays unhealthy or stopped: crit on the second run, mailed without beat
sick() { printf '/lexilingo-backend-service running healthy unless-stopped\n/lexilingo-reminder-worker %s unless-stopped\n/lexilingo-verify-1 exited none no\n' "$1" > "${FIX}/health"; }
reset; sick "running unhealthy"; run bash "${SCRIPT}" >/dev/null
[[ ! -s "${OUT}/logger" && ! -s "${OUT}/mail" ]] && ok "one unhealthy run alerts nothing" || bad "one unhealthy run alerts nothing"
run bash "${SCRIPT}" >/dev/null
expect_contains "unhealthy twice is crit" "$(cat "${OUT}/logger")" "BREACH [crit] health.lexilingo-reminder-worker"
expect_contains "it is mailed directly" "$(cat "${OUT}/mail")" "lexilingo-reminder-worker is running/unhealthy"
expect_lacks "a finished one-off container is not a breach" "$(cat "${OUT}/logger")" "lexilingo-verify-1"
: > "${OUT}/mail"; run bash "${SCRIPT}" >/dev/null
[[ ! -s "${OUT}/mail" ]] && ok "the mail is not repeated" || bad "the mail is not repeated"
sick "running healthy"; run bash "${SCRIPT}" >/dev/null
expect_contains "health recovery is logged" "$(cat "${OUT}/logger")" "RECOVERED health.lexilingo-reminder-worker"
[[ ! -s "${OUT}/mail" ]] && ok "recovery is not mailed" || bad "recovery is not mailed"
reset; sick "exited unhealthy"; echo lexilingo-reminder-worker > "${FIX}/mail_from"
run bash "${SCRIPT}" >/dev/null; run bash "${SCRIPT}" >/dev/null
expect_contains "the next container mails when the first cannot" "$(cat "${OUT}/mail")" "from lexilingo-reminder-worker"
reset; sick "exited none"; echo nobody > "${FIX}/mail_from"
run bash "${SCRIPT}" >/dev/null
expect_contains "a mail nobody can send is said out loud" "$(run bash "${SCRIPT}")" "no container could send"
reset; echo "35651584 33000000" > "${FIX}/df"; run bash "${SCRIPT}" >/dev/null
[[ ! -s "${OUT}/mail" ]] && ok "other breaches keep to the ops pipeline" || bad "other breaches keep to the ops pipeline"

# ---- 6. postgres connections
reset; echo "85 100" > "${FIX}/pg"; run bash "${SCRIPT}" >/dev/null
expect_contains "pg over 80% alerts" "$(cat "${OUT}/logger")" "BREACH [warn] postgres"
reset; echo "95 100" > "${FIX}/pg"; run bash "${SCRIPT}" >/dev/null
expect_contains "pg over 90% is crit" "$(cat "${OUT}/logger")" "BREACH [crit] postgres"

# ---- 7. 5xx share, with the minimum request count and the window
reset; write_log 100 5; run bash "${SCRIPT}" >/dev/null
expect_contains "5% 5xx alerts as warn" "$(cat "${OUT}/logger")" "BREACH [warn] http5xx"
expect_contains "old lines are outside the window" "$(cat "${OUT}/logger")" "5/100"
reset; write_log 100 20; run bash "${SCRIPT}" >/dev/null
expect_contains "20% 5xx is crit" "$(cat "${OUT}/logger")" "BREACH [crit] http5xx"
reset; write_log 10 10; run bash "${SCRIPT}" >/dev/null
[[ ! -s "${OUT}/logger" ]] && ok "10 requests is under the minimum, no share computed" || bad "minimum requests"
reset; write_log 100 0; : > "${FIX}/access.log"; run bash "${SCRIPT}" >/dev/null
[[ ! -s "${OUT}/logger" ]] && ok "empty gateway log alerts nothing" || bad "empty gateway log"

# ---- 8. dedup and recovery
reset; echo "35651584 33000000" > "${FIX}/df"; run bash "${SCRIPT}" >/dev/null
: > "${OUT}/logger"; : > "${OUT}/curl"; : > "${OUT}/ops_body"
out="$(run bash "${SCRIPT}")"
expect_contains "second run in breach says no change" "${out}" "no change"
[[ ! -s "${OUT}/logger" && ! -s "${OUT}/curl" && ! -s "${OUT}/ops_body" ]] && ok "second run in breach sends nothing" || bad "dedup" "$(cat "${OUT}/logger")"
[[ -s "${STATE}/capacity-alert.state" ]] && ok "marker stays while in breach" || bad "marker stays while in breach"
echo "35651584 12000000" > "${FIX}/df"
run bash "${SCRIPT}" >/dev/null
expect_contains "recovery is logged" "$(cat "${OUT}/logger")" "RECOVERED disk"
expect_contains "recovery reaches the webhook" "$(cat "${OUT}/curl")" "RECOVERED disk"
expect_lacks "recovery is not pushed as an error" "$(cat "${OUT}/ops_body")" "capacity/disk"
[[ ! -e "${STATE}/capacity-alert.state" ]] && ok "marker removed on recovery" || bad "marker removed on recovery"

# ---- 9. a skipped input does not read as recovery
reset; echo "35651584 33000000" > "${FIX}/df"; run bash "${SCRIPT}" >/dev/null
: > "${OUT}/logger"; rm -f "${FIX}/df"; echo "" > "${WORK}/bin/df"; printf '#!/usr/bin/env bash\nexit 0\n' > "${WORK}/bin/df"
run bash "${SCRIPT}" >/dev/null
expect_lacks "unreadable df is not a recovery" "$(cat "${OUT}/logger")" "RECOVERED disk"
grep -q '^lvl.disk=crit' "${STATE}/capacity-watch.state" && ok "last level kept while df is unreadable" || bad "last level kept"

# ---- 10. --report prints every check and sends/writes nothing
reset; echo "35651584 33000000" > "${FIX}/df"
cat > "${WORK}/bin/df" <<'E'
#!/usr/bin/env bash
echo "Filesystem 1024-blocks Used Available Capacity Mounted on"
echo "/dev/loop3 $(cut -d' ' -f1 "${FIX}/df") $(cut -d' ' -f2 "${FIX}/df") 0 0% /"
E
rm -rf "${STATE}"; mkdir -p "${STATE}"
out="$(run bash "${SCRIPT}" --report)"
for name in disk hostdisk redis swap mem.lexilingo-backend-service restarts.lexilingo-postgres health.lexilingo-reminder-worker logerrors.lexilingo-grafana volumes postgres http5xx; do
  expect_contains "report lists ${name}" "${out}" "${name}"
done
expect_contains "report shows the breach level" "${out}" "CRIT"
[[ ! -s "${OUT}/logger" && ! -s "${OUT}/curl" && ! -s "${OUT}/ops_body" ]] && ok "--report sends nothing" || bad "--report sends nothing"
[[ -z "$(ls -A "${STATE}")" ]] && ok "--report writes no state" || bad "--report writes no state" "$(ls -A "${STATE}")"

# ---- 11. --test-alert uses every channel; OPS_PUSH=0 turns the pipeline off
reset; out="$(run bash "${SCRIPT}" --test-alert)"
expect_contains "test alert is logged" "$(cat "${OUT}/logger")" "selftest"
expect_contains "test alert reaches the webhook" "$(cat "${OUT}/curl")" "selftest"
expect_contains "test alert reaches the ops pipeline" "$(cat "${OUT}/ops_body")" "/capacity/selftest"
reset; OPS_PUSH=0 run bash "${SCRIPT}" --test-alert >/dev/null
[[ ! -s "${OUT}/ops_body" ]] && ok "OPS_PUSH=0 skips the ops pipeline" || bad "OPS_PUSH=0"

# ---- 12. without a webhook it still logs and says so
reset; echo "35651584 33000000" > "${FIX}/df"
out="$(ALERT_WEBHOOK_URL= run bash "${SCRIPT}")"
expect_contains "no webhook still logs" "$(cat "${OUT}/logger")" "BREACH [crit] disk"
expect_contains "no webhook is said out loud" "${out}" "ALERT_WEBHOOK_URL unset"

# ---- 13. volumes nobody uses: a leaked backup check warns, one stray does not
reset; printf 'v1\nv2\nv3\n' > "${FIX}/volumes"
run bash "${SCRIPT}" >/dev/null
expect_contains "three unused volumes warn" "$(cat "${OUT}/logger")" "BREACH [warn] volumes"
reset; : > "${FIX}/volumes"
expect_contains "no unused volume counts as 0" "$(run bash "${SCRIPT}" --report)" "0 docker volumes belong to no container"
reset; rm -f "${FIX}/volumes"
expect_contains "a docker failure is skipped, not read as 0" "$(run bash "${SCRIPT}" --report)" "docker did not list volumes"

# ---- 14. a healthy container that keeps writing errors (Grafana, 5 to 29 December 2026)
repeat() { local i; for ((i = 0; i < $2; i++)); do echo "$1"; done; }
GRAFANA_LINE='logger=provisioning.dashboard t=2026-12-29 level=error msg="Cannot read directory"'
reset; repeat "${GRAFANA_LINE}" 90 > "${FIX}/logs.lexilingo-grafana"
run bash "${SCRIPT}" >/dev/null
[[ ! -s "${OUT}/logger" ]] && ok "one noisy window alerts nothing" || bad "one noisy window alerts nothing"
run bash "${SCRIPT}" >/dev/null
expect_contains "errors that go on alert" "$(cat "${OUT}/logger")" "BREACH [warn] logerrors.lexilingo-grafana: lexilingo-grafana wrote 90 error lines"
expect_lacks "a quiet container is not named" "$(cat "${OUT}/logger")" "logerrors.lexilingo-backend-service"
: > "${OUT}/logger"; run bash "${SCRIPT}" >/dev/null
[[ ! -s "${OUT}/logger" ]] && ok "the log alert is not repeated" || bad "the log alert is not repeated"
rm -f "${FIX}/logs.lexilingo-grafana"; run bash "${SCRIPT}" >/dev/null
expect_contains "the end of the errors is announced" "$(cat "${OUT}/logger")" "RECOVERED logerrors.lexilingo-grafana"
while IFS= read -r line; do
  reset; repeat "${line}" 20 > "${FIX}/logs.lexilingo-backend-service"
  expect_contains "counted: ${line:0:45}" "$(run bash "${SCRIPT}" --report)" "lexilingo-backend-service wrote 20 error lines"
done <<'LINES'
2026-12-29 07:00:00 - app.main - ERROR - boom
[2026-12-29 07:00:00,1: ERROR/MainProcess] Task failed
2026-12-29 07:00:00 UTC [9] ERROR:  relation "x" does not exist
{"t":{"$date":"2026-12-29"},"s":"E",  "c":"STORAGE"}
Traceback (most recent call last):
LINES
reset; repeat '[INFO/MainProcess] Task succeeded: {"errors": 0} level=info error=""' 200 > "${FIX}/logs.lexilingo-backend-service"
expect_contains "a line that only mentions errors is not one" "$(run bash "${SCRIPT}" --report)" "lexilingo-backend-service wrote 0 error lines"

echo
echo "capacity-watch: ${pass} passed, ${failn} failed"
(( failn == 0 ))
