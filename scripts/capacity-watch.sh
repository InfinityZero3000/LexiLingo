#!/usr/bin/env bash
set -uo pipefail

# Read-only capacity checks, run inside the `lexilingo` LXD container every 5 min
# (deploy/systemd/lexilingo-capacity-watch.timer). Prometheus has rules but no
# Alertmanager target, so nothing told anyone about disk, swap, OOM or 5xx.
#
# Alerts fire on a state CHANGE only (ok -> warn/crit, and back), so a disk that
# stays full does not page every 5 minutes.
#
#   capacity-watch.sh            run the checks, alert on changes
#   capacity-watch.sh --report   print every check and value; sends/writes nothing
#   capacity-watch.sh --test-alert   push one synthetic breach through every channel
#
# Every external command and path is overridable through the environment so the
# tests can feed fakes (see scripts/tests/test_capacity_watch.sh).

STATE_DIR="${STATE_DIR:-/var/lib/lexilingo}"
STATE_FILE="${STATE_FILE:-${STATE_DIR}/capacity-watch.state}"
MARKER="${MARKER:-${STATE_DIR}/capacity-alert.state}"
# Alerts no channel has accepted yet; sent again by the next run.
PENDING_FILE="${PENDING_FILE:-${STATE_DIR}/capacity-watch.pending}"
PENDING_MAX_LINES="${PENDING_MAX_LINES:-60}"
WEBHOOK="${ALERT_WEBHOOK_URL:-}"

DOCKER="${DOCKER:-docker}"
DF="${DF:-df}"
CURL="${CURL:-curl}"
LOGGER="${LOGGER:-logger}"
VMSTAT_FILE="${VMSTAT_FILE:-/proc/vmstat}"
GATEWAY_LOG="${GATEWAY_LOG:-/opt/lexilingo/gateway/nginx/logs/access.log}"
PSQL_CMD="${PSQL_CMD:-}"
OPS_PUSH_CMD="${OPS_PUSH_CMD:-}"
OPS_PUSH="${OPS_PUSH:-1}"
OPS_MAIL="${OPS_MAIL:-1}"
PG_CONTAINER="${PG_CONTAINER:-lexilingo-postgres}"
PG_USER="${PG_USER:-lexilingo}"
PG_DB="${PG_DB:-lexilingo}"
BACKEND_CONTAINER="${BACKEND_CONTAINER:-lexilingo-backend-service}"
# Containers whose image can send mail, first one that answers.
MAIL_CONTAINERS="${MAIL_CONTAINERS:-lexilingo-backend-service lexilingo-backend-service-b lexilingo-reminder-worker lexilingo-long-worker}"
HEALTH_CONSECUTIVE="${HEALTH_CONSECUTIVE:-2}"
EXPECTED_CONTAINERS_FILE="${EXPECTED_CONTAINERS_FILE:-$(dirname "${BASH_SOURCE[0]}")/expected-containers.txt}"
BACKUP_DIR="${BACKUP_DIR:-/opt/lexilingo/backups}"
# The backup timer fires every hour.
BACKUP_MAX_AGE_SECONDS="${BACKUP_MAX_AGE_SECONDS:-10800}"
# Phase-2 triggers (docs/operations/CAPACITY.md). CPU is a share of one core, which is all one API process can use.
BACKEND_CPU_WARN_PCT="${BACKEND_CPU_WARN_PCT:-70}"
BACKEND_CPU_CONSECUTIVE="${BACKEND_CPU_CONSECUTIVE:-3}"
P95_WARN_MS="${P95_WARN_MS:-1500}"
P95_CONSECUTIVE="${P95_CONSECUTIVE:-2}"
# A healthy container writes 0 error lines; Grafana without its dashboards folder wrote 90 in 5 minutes for 24 days.
LOG_ERRORS_WINDOW_SECONDS="${LOG_ERRORS_WINDOW_SECONDS:-300}"
LOG_ERRORS_WARN="${LOG_ERRORS_WARN:-20}"
LOG_ERRORS_CONSECUTIVE="${LOG_ERRORS_CONSECUTIVE:-2}"
LOG_ERRORS_PATTERN='level=(error|crit)|"s":"[EF]"| (ERROR|CRITICAL|FATAL|PANIC)[: ]|\[ ?(ERROR|CRITICAL)/|: (ERROR|CRITICAL)/|Traceback \(most recent'
# Volumes no container uses. One leaked backup check leaves three.
VOLUMES_WARN_COUNT="${VOLUMES_WARN_COUNT:-3}"
NOW_EPOCH="${NOW_EPOCH:-}"

DISK_PATH="${DISK_PATH:-/}"
# The LXD root disk has a btrfs quota (40 GiB on prod since 2026-12-06) below what `df` shows
# (34 GiB loop device). The quota is what returns "disk quota exceeded", so set
# it here or the free percentage is read against the wrong total.
DISK_QUOTA_GIB="${DISK_QUOTA_GIB:-}"
DISK_WARN_FREE_PCT="${DISK_WARN_FREE_PCT:-20}"
DISK_CRIT_FREE_PCT="${DISK_CRIT_FREE_PCT:-10}"
# The LXD disk is a sparse file on the VPS disk, so the VPS can fill up while `df` in here looks fine.
# lexilingo-host-disk.timer on the VPS writes this file; without it the check is skipped.
HOST_DISK_FILE="${HOST_DISK_FILE:-${STATE_DIR}/host-disk}"
HOST_DISK_STALE_SECONDS="${HOST_DISK_STALE_SECONDS:-3600}"
HOST_DISK_WARN_FREE_PCT="${HOST_DISK_WARN_FREE_PCT:-15}"
HOST_DISK_CRIT_FREE_PCT="${HOST_DISK_CRIT_FREE_PCT:-8}"
REDIS_CONTAINER="${REDIS_CONTAINER:-lexilingo-redis}"
SWAPIN_PAGES_PER_SEC="${SWAPIN_PAGES_PER_SEC:-100}"
SWAPIN_CONSECUTIVE="${SWAPIN_CONSECUTIVE:-2}"
SWAPIN_DEPLOY_GRACE_SECONDS="${SWAPIN_DEPLOY_GRACE_SECONDS:-900}"
# auto-deploy writes this as a deploy starts (and `mv` keeps that mtime when it succeeds).
DEPLOY_MARKER="${DEPLOY_MARKER:-${STATE_DIR}/auto-deploy/image-tags.env}"
MEM_WARN_PCT="${MEM_WARN_PCT:-90}"
PG_WARN_PCT="${PG_WARN_PCT:-80}"
PG_CRIT_PCT="${PG_CRIT_PCT:-90}"
HTTP5XX_WINDOW_SECONDS="${HTTP5XX_WINDOW_SECONDS:-300}"
HTTP5XX_MIN_REQUESTS="${HTTP5XX_MIN_REQUESTS:-50}"
HTTP5XX_WARN_PCT="${HTTP5XX_WARN_PCT:-2}"
HTTP5XX_CRIT_PCT="${HTTP5XX_CRIT_PCT:-10}"
HTTP5XX_TAIL_LINES="${HTTP5XX_TAIL_LINES:-60000}"

MODE=run
case "${1:-}" in
  "") ;;
  --report) MODE=report ;;
  --test-alert) MODE="test" ;;
  -h|--help) sed -n 3,14p "$0"; exit 0 ;;
  *) echo "usage: $0 [--report|--test-alert]" >&2; exit 2 ;;
esac

now() { [[ -n "${NOW_EPOCH}" ]] && echo "${NOW_EPOCH}" || date +%s; }
NOW="$(now)"
iso_of() { date -u -d "@$1" +%Y-%m-%dT%H:%M:%S 2>/dev/null || date -u -r "$1" +%Y-%m-%dT%H:%M:%S; }
STAMP="$(iso_of "${NOW}")Z"

# ---- state: key=value lines, read from the previous run, rewritten at the end
state_get() {
  [[ -f "${STATE_FILE}" ]] || return 0
  awk -F= -v k="$1" '$1==k{print substr($0,length(k)+2); exit}' "${STATE_FILE}"
}
NEW_STATE=""
state_put() { NEW_STATE+="$1=$2"$'\n'; }

# ---- results: "name|level|detail"
RESULTS=()
EVENTS=()
record() { RESULTS+=("$1|$2|$3"); }

# awk comparison helpers keep this free of bash float handling
level_high() { awk -v v="$1" -v w="$2" -v c="${3:-}" 'BEGIN{ if (c!="" && v>=c) print "crit"; else if (v>=w) print "warn"; else print "ok" }'; }
level_low()  { awk -v v="$1" -v w="$2" -v c="$3" 'BEGIN{ if (v<c) print "crit"; else if (v<w) print "warn"; else print "ok" }'; }

check_disk() {
  local line total used pct
  line="$($DF -Pk "${DISK_PATH}" 2>/dev/null | awk 'NR==2{print $2, $3}')"
  if [[ -z "${line}" ]]; then record disk skip "df gave no answer"; return; fi
  total="${line% *}"; used="${line#* }"
  if [[ -n "${DISK_QUOTA_GIB}" ]]; then
    total="$(awk -v t="${total}" -v q="${DISK_QUOTA_GIB}" 'BEGIN{ qk=q*1048576; print (qk<t)?qk:t }')"
  fi
  pct="$(awk -v t="${total}" -v u="${used}" 'BEGIN{ printf "%.1f", (t-u)*100/t }')"
  record disk "$(level_low "${pct}" "${DISK_WARN_FREE_PCT}" "${DISK_CRIT_FREE_PCT}")" \
    "root fs ${pct}% free (warn < ${DISK_WARN_FREE_PCT}%, crit < ${DISK_CRIT_FREE_PCT}%; total $((total / 1048576)) GiB)"
}

# "<epoch> <total KiB> <used KiB>"
check_host_disk() {
  local at total used pct
  if [[ ! -r "${HOST_DISK_FILE}" ]]; then record hostdisk skip "no ${HOST_DISK_FILE}; is lexilingo-host-disk.timer installed on the VPS?"; return; fi
  read -r at total used < "${HOST_DISK_FILE}"
  if ! [[ "${at}" =~ ^[0-9]+$ && "${total}" =~ ^[1-9][0-9]*$ && "${used}" =~ ^[0-9]+$ ]]; then
    record hostdisk skip "unreadable ${HOST_DISK_FILE}"; return
  fi
  if (( NOW - at > HOST_DISK_STALE_SECONDS )); then
    record hostdisk warn "last VPS disk reading is $(( (NOW - at) / 60 )) minutes old; lexilingo-host-disk.timer stopped"
    return
  fi
  pct="$(awk -v t="${total}" -v u="${used}" 'BEGIN{ printf "%.1f", (t-u)*100/t }')"
  record hostdisk "$(level_low "${pct}" "${HOST_DISK_WARN_FREE_PCT}" "${HOST_DISK_CRIT_FREE_PCT}")" \
    "VPS disk ${pct}% free (warn < ${HOST_DISK_WARN_FREE_PCT}%, crit < ${HOST_DISK_CRIT_FREE_PCT}%; total $((total / 1048576)) GiB)"
}

# Redis also carries the Celery queues, so a key evicted for memory can be a lost job.
check_redis() {
  local cur prev
  # shellcheck disable=SC2016
  cur="$($DOCKER exec "${REDIS_CONTAINER}" sh -c 'REDISCLI_AUTH="$REDIS_PASSWORD" redis-cli info stats' 2>/dev/null \
    | tr -d '\r' | awk -F: '$1=="evicted_keys"{print $2}')"
  if ! [[ "${cur}" =~ ^[0-9]+$ ]]; then record redis skip "redis gave no evicted_keys"; return; fi
  prev="$(state_get redis.evicted)"; state_put redis.evicted "${cur}"
  if [[ -n "${prev}" ]] && (( cur > prev )); then
    record redis warn "redis evicted $((cur - prev)) keys since the last run (maxmemory reached)"
  else
    record redis ok "redis evicted_keys=${cur}"
  fi
}

# /proc/vmstat inside the LXD container is the HOST's counter (lxcfs does not
# virtualise it), so this is swap-in of the whole VPS, other tenants included.
check_swap() {
  local cur prev prevts prevhits hits=0 dt rate level=ok note deployed
  cur="$(awk '$1=="pswpin"{print $2}' "${VMSTAT_FILE}" 2>/dev/null)"
  if [[ -z "${cur}" ]]; then record swap skip "no pswpin in ${VMSTAT_FILE}"; return; fi
  prev="$(state_get swap.pages)"; prevts="$(state_get swap.ts)"; prevhits="$(state_get swap.hits)"
  state_put swap.pages "${cur}"; state_put swap.ts "${NOW}"
  # A restarting ai-service loads its models while the container is at its memory cap, so idle
  # pages of other services go to swap and come back. Expected, not a capacity problem.
  deployed="$(date -r "${DEPLOY_MARKER}" +%s 2>/dev/null)"
  if [[ -n "${deployed}" ]] && (( NOW - deployed < SWAPIN_DEPLOY_GRACE_SECONDS )); then
    state_put swap.hits 0
    record swap skip "deployed $((NOW - deployed))s ago; swap-in not judged for ${SWAPIN_DEPLOY_GRACE_SECONDS}s"
    return
  fi
  if [[ -z "${prev}" || -z "${prevts}" ]] || (( cur < prev )) || (( NOW <= prevts )); then
    state_put swap.hits 0
    record swap ok "swap-in baseline recorded (${cur} pages)"
    return
  fi
  dt=$((NOW - prevts))
  rate="$(awk -v c="${cur}" -v p="${prev}" -v d="${dt}" 'BEGIN{ printf "%.1f", (c-p)/d }')"
  if awk -v r="${rate}" -v t="${SWAPIN_PAGES_PER_SEC}" 'BEGIN{ exit !(r>t) }'; then
    hits=$(( ${prevhits:-0} + 1 ))
  fi
  state_put swap.hits "${hits}"
  (( hits >= SWAPIN_CONSECUTIVE )) && level=warn
  note="${hits}/${SWAPIN_CONSECUTIVE} consecutive runs over the limit"
  record swap "${level}" "host swap-in ${rate} pages/s over ${dt}s (limit ${SWAPIN_PAGES_PER_SEC}; ${note})"
}

check_memory() {
  local out name pct cpu
  out="$($DOCKER stats --no-stream --format '{{.Name}} {{.MemPerc}} {{.CPUPerc}}' 2>/dev/null)"
  if [[ -z "${out}" ]]; then record memory skip "docker stats gave no answer"; return; fi
  while read -r name pct cpu; do
    [[ -n "${name}" ]] || continue
    case "${name}" in "${BACKEND_CONTAINER}"|"${BACKEND_CONTAINER}-b") check_backend_cpu "${name}" "${cpu%\%}" ;; esac
    pct="${pct%\%}"
    record "mem.${name}" "$(level_high "${pct}" "${MEM_WARN_PCT}")" "${name} uses ${pct}% of its memory limit (warn >= ${MEM_WARN_PCT}%)"
  done <<< "${out}"
}

# One sample a run, so a busy moment is one hit; three in a row is over 10 minutes.
check_backend_cpu() {
  local name="$1" cpu="$2" hits=0 level=ok
  if ! [[ "${cpu}" =~ ^[0-9]+(\.[0-9]+)?$ ]]; then record "cpu.${name}" skip "docker stats gave no CPU share"; return; fi
  if [[ "$(level_high "${cpu}" "${BACKEND_CPU_WARN_PCT}")" != ok ]]; then
    hits="$(state_get "cpu.${name}")"; hits=$(( ${hits:-0} + 1 ))
  fi
  state_put "cpu.${name}" "${hits}"
  (( hits >= BACKEND_CPU_CONSECUTIVE )) && level=warn
  record "cpu.${name}" "${level}" "${name} uses ${cpu}% of one core (warn >= ${BACKEND_CPU_WARN_PCT}%; ${hits}/${BACKEND_CPU_CONSECUTIVE} runs in a row)"
}

# Restarts and OOM kills are events, not levels: a counter that went up is
# reported once, the next run compares against the new count.
check_restarts() {
  local ids out name rc oom prc poom
  ids="$($DOCKER ps -aq 2>/dev/null)"
  [[ -n "${ids}" ]] || { record restarts skip "no containers listed"; return; }
  # shellcheck disable=SC2086
  out="$($DOCKER inspect --format '{{.Name}} {{.RestartCount}} {{.State.OOMKilled}}' ${ids} 2>/dev/null)"
  while read -r name rc oom; do
    [[ -n "${name}" ]] || continue
    name="${name#/}"
    prc="$(state_get "rc.${name}")"; poom="$(state_get "oom.${name}")"
    state_put "rc.${name}" "${rc}"; state_put "oom.${name}" "${oom}"
    if [[ -z "${prc}" ]]; then
      record "restarts.${name}" ok "${name} restarts=${rc} oom=${oom} (baseline)"
      continue
    fi
    if (( rc > prc )); then EVENTS+=("${name}|restarted: RestartCount ${prc} -> ${rc}"); fi
    if [[ "${oom}" == "true" && "${poom}" != "true" ]]; then EVENTS+=("${name}|OOMKilled by the kernel"); fi
    record "restarts.${name}" ok "${name} restarts=${rc} oom=${oom} (was ${prc}/${poom})"
  done <<< "${out}"
}

expected_containers() { grep -vE '^[[:space:]]*(#|$)' "${EXPECTED_CONTAINERS_FILE}" 2>/dev/null; }

# A container that is meant to stay up (it has a restart policy) but is stopped, failing its healthcheck,
# or not there at all: docker lists nothing for a container that was removed, so that needs our own list.
check_health() {
  local ids out="" name status health policy hits level expected
  ids="$($DOCKER ps -aq 2>/dev/null)" || { record health skip "docker did not list containers"; return; }
  # shellcheck disable=SC2086
  [[ -z "${ids}" ]] || \
  out="$($DOCKER inspect --format '{{.Name}} {{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}} {{.HostConfig.RestartPolicy.Name}}' ${ids} 2>/dev/null)"
  if [[ -n "${ids}" && -z "${out}" ]]; then record health skip "docker inspect gave no answer"; return; fi
  while read -r name status health policy; do
    [[ -n "${policy}" && "${policy}" != "no" ]] || continue
    name="${name#/}"; hits=0; level=ok
    if [[ "${status}" != "running" || "${health}" == "unhealthy" ]]; then
      hits="$(state_get "health.${name}")"; hits=$(( ${hits:-0} + 1 ))
    fi
    state_put "health.${name}" "${hits}"
    (( hits >= HEALTH_CONSECUTIVE )) && level=crit
    record "health.${name}" "${level}" "${name} is ${status}/${health} (${hits}/${HEALTH_CONSECUTIVE} runs in a row)"
  done <<< "${out}"
  expected="$(expected_containers)"
  if [[ -z "${expected}" ]]; then record expected warn "no container names in ${EXPECTED_CONTAINERS_FILE}; a missing container would go unnoticed"; return; fi
  record expected ok "$(grep -c . <<< "${expected}") containers expected"
  while read -r name; do
    if grep -q "^/${name} " <<< "${out}"; then continue; fi
    level=ok; hits="$(state_get "health.${name}")"; hits=$(( ${hits:-0} + 1 ))
    state_put "health.${name}" "${hits}"
    (( hits >= HEALTH_CONSECUTIVE )) && level=crit
    record "health.${name}" "${level}" "${name} is missing: docker has no such container (${hits}/${HEALTH_CONSECUTIVE} runs in a row)"
  done <<< "${expected}"
}

# A backup that fails raises its own alert (OnFailure). One that hangs, or a timer that stopped, raises nothing,
# so look at the newest set: the manifest is written only after both dumps have passed their checks.
check_backup() {
  local newest cutoff
  newest="$(find "${BACKUP_DIR}" -maxdepth 1 -name 'manifest_*.txt' 2>/dev/null \
    | sed -E 's/.*manifest_([0-9TZ]+)\.txt$/\1/' | sort | tail -n 1)"
  cutoff="$(iso_of $((NOW - BACKUP_MAX_AGE_SECONDS)) | tr -d ':-')Z"
  if [[ -z "${newest}" ]]; then
    record backup warn "no complete backup set in ${BACKUP_DIR}"
  elif [[ "${newest}" < "${cutoff}" ]]; then
    record backup warn "newest backup set is ${newest}, older than $((BACKUP_MAX_AGE_SECONDS / 3600)) h; check lexilingo-backup.timer and .service"
  else
    record backup ok "newest backup set is ${newest}"
  fi
}

# A container can stay healthy while it fails at something every few seconds. The gateway logs to files, not here.
check_log_errors() {
  local names name count hits level
  names="$($DOCKER ps --format '{{.Names}}' 2>/dev/null)"
  [[ -n "${names}" ]] || { record logerrors skip "no containers listed"; return; }
  while read -r name; do
    count="$($DOCKER logs --since "${LOG_ERRORS_WINDOW_SECONDS}s" "${name}" 2>&1 </dev/null | grep -cE "${LOG_ERRORS_PATTERN}")"
    hits=0; level=ok
    if (( count >= LOG_ERRORS_WARN )); then
      hits="$(state_get "logerr.${name}")"; hits=$(( ${hits:-0} + 1 ))
    fi
    state_put "logerr.${name}" "${hits}"
    (( hits >= LOG_ERRORS_CONSECUTIVE )) && level=warn
    record "logerrors.${name}" "${level}" "${name} wrote ${count} error lines in ${LOG_ERRORS_WINDOW_SECONDS}s (warn >= ${LOG_ERRORS_WARN}; ${hits}/${LOG_ERRORS_CONSECUTIVE} runs in a row)"
  done <<< "${names}"
}

check_volumes() {
  local ids count
  ids="$($DOCKER volume ls -q --filter dangling=true 2>/dev/null)" || { record volumes skip "docker did not list volumes"; return; }
  count="$(grep -c . <<< "${ids}")"
  if (( count >= VOLUMES_WARN_COUNT )); then
    record volumes warn "${count} docker volumes belong to no container (they can hold copies of the databases)"
  else
    record volumes ok "${count} docker volumes belong to no container (warn >= ${VOLUMES_WARN_COUNT})"
  fi
}
check_pg() {
  local out used max pct
  if [[ -n "${PSQL_CMD}" ]]; then
    out="$($PSQL_CMD 2>/dev/null)"
  else
    out="$($DOCKER exec "${PG_CONTAINER}" psql -U "${PG_USER}" -d "${PG_DB}" -tAc \
      "SELECT count(*) || ' ' || current_setting('max_connections') FROM pg_stat_activity WHERE backend_type = 'client backend'" 2>/dev/null)"
  fi
  used="${out%% *}"; max="${out##* }"
  if ! [[ "${used}" =~ ^[0-9]+$ && "${max}" =~ ^[0-9]+$ ]] || (( max == 0 )); then
    record postgres skip "could not read connections (got '${out}')"; return
  fi
  pct="$(awk -v u="${used}" -v m="${max}" 'BEGIN{ printf "%.1f", u*100/m }')"
  record postgres "$(level_high "${pct}" "${PG_WARN_PCT}" "${PG_CRIT_PCT}")" \
    "postgres ${used}/${max} client connections = ${pct}% (warn >= ${PG_WARN_PCT}%, crit >= ${PG_CRIT_PCT}%)"
}

# Time field is `$time_iso8601`; the container runs in UTC, so a string compare
# of the first 19 characters against a UTC cutoff selects the window.
check_5xx() {
  local cutoff stats total five pct
  if [[ ! -r "${GATEWAY_LOG}" ]]; then record http5xx skip "gateway log not readable: ${GATEWAY_LOG}"; return; fi
  cutoff="$(iso_of $((NOW - HTTP5XX_WINDOW_SECONDS)))"
  stats="$(tail -n "${HTTP5XX_TAIL_LINES}" "${GATEWAY_LOG}" | awk -v c="${cutoff}" '
    { i = index($0, "\"time\":\""); if (!i) next
      t = substr($0, i + 8, 19); if (t < c) next
      if (!match($0, /"status":[0-9]+/)) next
      s = substr($0, RSTART + 9, RLENGTH - 9)
      total++; if (s ~ /^5/) five++ }
    END { print total + 0, five + 0 }')"
  total="${stats% *}"; five="${stats#* }"
  if (( total < HTTP5XX_MIN_REQUESTS )); then
    record http5xx ok "${five}/${total} 5xx in the last ${HTTP5XX_WINDOW_SECONDS}s (under ${HTTP5XX_MIN_REQUESTS} requests, share not computed)"
    return
  fi
  pct="$(awk -v f="${five}" -v t="${total}" 'BEGIN{ printf "%.1f", f*100/t }')"
  record http5xx "$(level_high "${pct}" "${HTTP5XX_WARN_PCT}" "${HTTP5XX_CRIT_PCT}")" \
    "${five}/${total} requests were 5xx = ${pct}% in the last ${HTTP5XX_WINDOW_SECONDS}s (warn >= ${HTTP5XX_WARN_PCT}%, crit >= ${HTTP5XX_CRIT_PCT}%)"
}

# Reads learners wait for: GET under /api/v1, without admin pages and without the AI, chat and voice routes,
# which take seconds by design.
check_p95() {
  local cutoff stats total ms hits=0 level=ok
  if [[ ! -r "${GATEWAY_LOG}" ]]; then record p95 skip "gateway log not readable: ${GATEWAY_LOG}"; return; fi
  cutoff="$(iso_of $((NOW - HTTP5XX_WINDOW_SECONDS)))"
  stats="$(tail -n "${HTTP5XX_TAIL_LINES}" "${GATEWAY_LOG}" | awk -v c="${cutoff}" '
    { i = index($0, "\"time\":\""); if (!i) next
      if (substr($0, i + 8, 19) < c) next
      if (!match($0, /"method":"GET","uri":"\/api\/v1\/[^"]*"/)) next
      uri = substr($0, RSTART + 30, RLENGTH - 31)
      if (uri ~ /^(admin|ai|ai-admin|chat|lexi|stt|topics|tts|voice)\//) next
      if (!match($0, /"request_time":[0-9.]+/)) next
      print substr($0, RSTART + 15, RLENGTH - 15) }' | sort -n | awk '
    { v[NR] = $1 } END { k = int(NR * 0.95); if (k < NR * 0.95) k++; printf "%d %d", NR, (NR ? v[k] * 1000 : 0) }')"
  total="${stats% *}"; ms="${stats#* }"
  if (( total < HTTP5XX_MIN_REQUESTS )); then
    state_put p95.hits 0
    record p95 ok "${total} API reads in the last ${HTTP5XX_WINDOW_SECONDS}s (under ${HTTP5XX_MIN_REQUESTS}, p95 not computed)"
    return
  fi
  if (( ms > P95_WARN_MS )); then hits="$(state_get p95.hits)"; hits=$(( ${hits:-0} + 1 )); fi
  state_put p95.hits "${hits}"
  (( hits >= P95_CONSECUTIVE )) && level=warn
  record p95 "${level}" "API reads p95 ${ms} ms over ${total} requests in ${HTTP5XX_WINDOW_SECONDS}s (warn > ${P95_WARN_MS}; ${hits}/${P95_CONSECUTIVE} runs in a row)"
}

json_escape() { printf '%s' "$1" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g'; }

OPS_PY='import os,sys,urllib.request
r=urllib.request.Request("http://127.0.0.1:8000/api/v1/internal/ops/errors:batch",data=sys.stdin.buffer.read(),headers={"Content-Type":"application/json","X-LexiLingo-Service-Token":os.environ["LEARNER_STATE_INTERNAL_TOKEN"],"X-LexiLingo-Audience":os.environ["LEARNER_STATE_INTERNAL_AUDIENCE"]})
print(urllib.request.urlopen(r,timeout=10).status)'

# The channels return 0 when they accepted the alert or had nothing to send, 1 when they failed.
# Goes through the backend container so the service token never leaves its own env.
ops_push() {
  local events="$1" body
  [[ "${OPS_PUSH}" == "1" && -n "${events}" ]] || return 0
  body="{\"service\":\"capacity-watch\",\"dropped\":0,\"events\":[${events}]}"
  if [[ -n "${OPS_PUSH_CMD}" ]]; then
    printf '%s' "${body}" | $OPS_PUSH_CMD >/dev/null 2>&1 && return 0
  else
    printf '%s' "${body}" | "${DOCKER}" exec -i "${BACKEND_CONTAINER}" python -c "${OPS_PY}" >/dev/null 2>&1 && return 0
  fi
  echo "WARNING: ops pipeline push failed"
  return 1
}

# The ops pipeline mails from a beat task, so a dead worker, beat or redis would silence it. This mails directly.
mail_now() {
  local text="$1" c
  [[ "${OPS_MAIL}" == "1" && -n "${text}" ]] || return 0
  for c in ${MAIL_CONTAINERS}; do
    if printf '%s\n%s\n' "$(hostname) at ${STAMP}" "${text}" \
      | "${DOCKER}" exec -i "${c}" timeout 60 python scripts/send_ops_alert.py "LexiLingo: a container is down" >/dev/null 2>&1; then
      return 0
    fi
  done
  echo "WARNING: no container could send the alert mail"
  return 1
}

# check, level, text -> ops event (status 503 so it groups as an error and is mailed)
ops_event() {
  local check="$1" level="$2" text="$3"
  printf '{"method":"CHECK","route":"/capacity/%s","status":503,"error_type":"Capacity%s","location":"capacity-watch.sh:%s","message":"%s"}' \
    "$(json_escape "${check}")" "${level}" "$(json_escape "${check%%.*}")" "$(json_escape "${text}")"
}

journal() {
  local breaches="$1" recoveries="$2" line
  while IFS= read -r line; do
    [[ -n "${line}" ]] && $LOGGER -p user.crit -t lexilingo-capacity "CAPACITY ${line}"
  done <<< "${breaches}"
  while IFS= read -r line; do
    [[ -n "${line}" ]] && $LOGGER -p user.notice -t lexilingo-capacity "CAPACITY ${line}"
  done <<< "${recoveries}"
}

# 0 once a channel that carries this alert accepted it, or when no channel carries it at all.
notify() {
  local breaches="$1" recoveries="$2" events="$3" text health tried=0 accepted=0
  text="LexiLingo capacity on $(hostname) at ${STAMP}"
  [[ -n "${breaches}" ]] && text+=$'\n'"${breaches}"
  [[ -n "${recoveries}" ]] && text+=$'\n'"${recoveries}"
  if [[ -n "${WEBHOOK}" ]]; then
    tried=1
    if $CURL -fsS -m 15 -X POST -H 'Content-Type: application/json' \
      -d "{\"text\":\"$(json_escape "${text}" | awk '{printf "%s%s", sep, $0; sep="\\n"}')\"}" \
      "${WEBHOOK}" >/dev/null 2>&1; then accepted=1; else echo "WARNING: webhook post failed"; fi
  else
    echo "WARNING: ALERT_WEBHOOK_URL unset - no push for this alert"
  fi
  if [[ "${OPS_PUSH}" == "1" && -n "${events}" ]]; then tried=1; ops_push "${events}" && accepted=1; fi
  health="$(grep -F '] health.' <<<"${breaches}")"
  if [[ "${OPS_MAIL}" == "1" && -n "${health}" ]]; then tried=1; mail_now "${health}" && accepted=1; fi
  (( accepted || ! tried ))
}

run_checks() {
  check_disk; check_host_disk; check_redis; check_swap; check_memory; check_restarts; check_health; check_log_errors; check_volumes; check_backup; check_pg; check_5xx; check_p95
}

if [[ "${MODE}" == "test" ]]; then
  selftest="BREACH [crit] selftest: synthetic alert from capacity-watch.sh --test-alert"
  journal "${selftest}" ""
  notify "${selftest}" "" "$(ops_event selftest crit "synthetic alert from capacity-watch.sh --test-alert")"
  echo "test alert sent through logger, webhook (if set) and the ops pipeline (if on)"
  exit 0
fi

run_checks

if [[ "${MODE}" == "report" ]]; then
  prev_file_note="state ${STATE_FILE}"
  [[ -f "${STATE_FILE}" ]] || prev_file_note="no previous state (${STATE_FILE})"
  echo "capacity-watch report at ${STAMP} (${prev_file_note}); nothing is sent or written"
  for r in "${RESULTS[@]}"; do
    name="${r%%|*}"; rest="${r#*|}"; level="${rest%%|*}"; detail="${rest#*|}"
    prev="$(state_get "lvl.${name}")"
    printf '%-4s  %-28s %s  [previous: %s]\n' "$(echo "${level}" | tr '[:lower:]' '[:upper:]')" "${name}" "${detail}" "${prev:-none}"
  done
  for e in ${EVENTS[@]+"${EVENTS[@]}"}; do echo "EVENT ${e%%|*}: ${e#*|} (would alert)"; done
  exit 0
fi

BREACHES=""; RECOVERIES=""; OPS_EVENTS=""; ACTIVE=""
add_ops() { OPS_EVENTS+="$1"$'\n'; }

for r in "${RESULTS[@]}"; do
  name="${r%%|*}"; rest="${r#*|}"; level="${rest%%|*}"; detail="${rest#*|}"
  [[ "${level}" == "skip" ]] && continue
  prev="$(state_get "lvl.${name}")"; prev="${prev:-ok}"
  state_put "lvl.${name}" "${level}"
  [[ "${level}" != "ok" ]] && ACTIVE+="${name}: [${level}] ${detail}"$'\n'
  [[ "${level}" == "${prev}" ]] && continue
  if [[ "${level}" == "ok" ]]; then
    RECOVERIES+="RECOVERED ${name}: ${detail}"$'\n'
  else
    BREACHES+="BREACH [${level}] ${name}: ${detail}"$'\n'
    add_ops "$(ops_event "${name}" "${level}" "${detail}")"
  fi
done
for e in ${EVENTS[@]+"${EVENTS[@]}"}; do
  BREACHES+="EVENT ${e%%|*}: ${e#*|}"$'\n'
  ACTIVE+="${e%%|*}: ${e#*|}"$'\n'
  add_ops "$(ops_event "restarts.${e%%|*}" crit "${e%%|*} ${e#*|}")"
done
# skipped checks keep their last level so a missing input does not read as recovery
for k in $(awk -F= '/^lvl\./{print $1}' "${STATE_FILE}" 2>/dev/null); do
  case "${NEW_STATE}" in *"${k}="*) ;; *) state_put "${k}" "$(state_get "${k}")" ;; esac
done

mkdir -p "${STATE_DIR}" "$(dirname "${STATE_FILE}")"
printf '%s' "${NEW_STATE}" > "${STATE_FILE}.tmp" && mv "${STATE_FILE}.tmp" "${STATE_FILE}"

if [[ -n "${ACTIVE}" ]]; then
  { echo "timestamp_utc=${STAMP}"; echo "host=$(hostname)"; printf '%s' "${ACTIVE}"; } > "${MARKER}"
else
  rm -f "${MARKER}"
fi

# One line each: B breach, R recovery, O ops event. Written before sending, so a run that is killed half-way loses nothing.
pending_of() { sed -n "s/^$1 //p" "${PENDING_FILE}" 2>/dev/null; }
tagged() { sed -e '/^$/d' -e "s/^/$1 /" -e "s|\$|$3|" <<< "$2"; }
journal "${BREACHES%$'\n'}" "${RECOVERIES%$'\n'}"
if [[ -n "${BREACHES}${RECOVERIES}" || -s "${PENDING_FILE}" ]]; then
  {
    cat "${PENDING_FILE}" 2>/dev/null
    tagged B "${BREACHES}" " (${STAMP})"; tagged R "${RECOVERIES}" " (${STAMP})"; tagged O "${OPS_EVENTS}" ""
  } | tail -n "${PENDING_MAX_LINES}" > "${PENDING_FILE}.tmp" && mv "${PENDING_FILE}.tmp" "${PENDING_FILE}"
  if notify "$(pending_of B)" "$(pending_of R)" "$(pending_of O | paste -sd, -)"; then
    rm -f "${PENDING_FILE}"
    echo "capacity-watch: alerted (${STAMP})"
  else
    echo "capacity-watch: no channel accepted the alert, the next run sends it again (${STAMP})"
  fi
else
  echo "capacity-watch: no change (${STAMP})"
fi
