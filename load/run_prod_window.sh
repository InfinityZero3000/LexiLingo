#!/usr/bin/env bash
# One guarded load window against PROD, meant to be started unattended (launchd) from a dev Mac.
#   LOAD_HOST=https://api.lexilingo.me SSH_HOST=ovh-vps load/run_prod_window.sh
# What it does, in order: refuse to start unless prod is healthy and the container has disk room;
# create N throwaway learners (perf-load-*@loadtest.example.com) with short-lived tokens; run the
# staged Locust profile; stop at once if /health/ready fails twice in a row or disk runs low;
# ALWAYS delete the throwaway learners and shred the token and answer files; write a report.
#
# Several client IPs (LOAD_EGRESS): "direct,direct,socks5h://127.0.0.1:40000" pins learners to those paths in
# turn (2:1 here). Every path's public IP is printed, two paths with one IP abort the run, and the gateway's
# own per-IP table is written to gateway_by_ip.md, so "several IPs" is something the report shows, not claims.
# Allowlist (LOAD_ALLOWLIST=1): the generator's own address is exempted from the per-IP rate and connection
# limits for the run only, put back from a saved copy at exit and by a timer on the VPS if this script dies.
# An address inside the gateway's trusted Cloudflare ranges (WARP egress) is never exempted: it is shared with
# strangers, and leaving the limiter on for it also shows how a normal client is treated.
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOAD_HOST="${LOAD_HOST:-https://api.lexilingo.me}"
SSH_HOST="${SSH_HOST:-ovh-vps}"
USERS="${LOAD_USERS:-100}"
export LOAD_STAGES="${LOAD_STAGES:-25:180,50:180,75:180,100:180}"
export LOAD_RUN_ID="${LOAD_RUN_ID:-prod$(date +%m%d%H%M)}"
OUT="${LOAD_OUT:-$HOME/.lexilingo-load/out/$LOAD_RUN_ID}"
VENV="${LOAD_VENV:-$HOME/.lexilingo-load/venv}"
MIN_FREE_GIB="${LOAD_MIN_FREE_GIB:-4}"
EGRESS="${LOAD_EGRESS:-direct}"
ALLOWLIST="${LOAD_ALLOWLIST:-0}"
ALLOW_FILE=/opt/lexilingo/gateway/nginx/snippets/rate-limit-allowlist.conf
SECRETS="$(mktemp -d)"; chmod 700 "$SECRETS"
mkdir -p "$OUT"; exec > >(tee -a "$OUT/run.log") 2>&1

# Longer remote scripts go over as base64: three layers of quoting (ssh, lxc, sh) are how scripts here broke before.
lxs() { local b; b="$(printf '%s' "$1" | base64 | tr -d '\n')"; ssh -o ConnectTimeout=15 "$SSH_HOST" "sudo lxc exec lexilingo -- sh -c 'echo $b | base64 -d | sh' < /dev/null"; }
lx() { ssh -o ConnectTimeout=15 "$SSH_HOST" "sudo lxc exec lexilingo -- sh -c \"$1\""; }
log() { echo "[$(date +%H:%M:%S)] $*"; }
ready() { [[ "$(curl -s -m 8 -o /dev/null -w '%{http_code}' "$LOAD_HOST/health/ready")" == 200 ]]; }
free_gib() { lx "df -BG --output=avail / | tail -n1 | tr -dc 0-9" 2>/dev/null; }

LOCK=/var/lib/lexilingo/auto-deploy/lock
revert_allowlist() {
  [[ "$ALLOWLIST" == 1 ]] || return 0
  lxs "kill \$(cat /tmp/allowlist-revert.pid 2>/dev/null) 2>/dev/null; rm -f /tmp/allowlist-revert.pid
if [ -f /tmp/allowlist.orig ]; then cp /tmp/allowlist.orig $ALLOW_FILE && rm -f /tmp/allowlist.orig && docker exec lexilingo-gateway nginx -s reload && echo restored; fi" >>"$OUT/cleanup.log" 2>&1 \
    && log "allowlist put back, gateway reloaded" || log "WARNING: allowlist NOT confirmed restored, check $ALLOW_FILE on the VPS"
}
cleanup() {
  revert_allowlist
  pkill -f "sample_prod.sh $OUT" 2>/dev/null; pkill -f "lxc exec lexilingo -- sh -s" 2>/dev/null
  lx "kill \\\$(cat /tmp/load-hold.pid) && rm -f /tmp/load-hold.pid" >/dev/null 2>&1 && log "auto-deploy lock released"
  log "cleanup: deleting throwaway learners and secrets"
  lx "docker exec lexilingo-backend-service python -m scripts.generate_perf_identities --cleanup --allow-production" >>"$OUT/cleanup.log" 2>&1 \
    && log "learners deleted" || log "WARNING: cleanup failed, run it by hand (see $OUT/cleanup.log)"
  lx "docker exec lexilingo-backend-service rm -f /tmp/perf-tokens.jsonl" >/dev/null 2>&1
  [[ -d "$SECRETS" ]] && { find "$SECRETS" -type f -exec rm -P {} + 2>/dev/null; rm -rf "$SECRETS"; }
  if [[ -n "${LOAD_SELF_UNLOAD:-}" ]]; then
    launchctl bootout "gui/$(id -u)/$LOAD_SELF_UNLOAD" 2>/dev/null; rm -f "$HOME/Library/LaunchAgents/$LOAD_SELF_UNLOAD.plist"
    log "one-shot schedule $LOAD_SELF_UNLOAD removed"
  fi
  ready && log "post-check: /health/ready 200" || log "WARNING: post-check /health/ready is NOT 200"
}
trap cleanup EXIT

log "run $LOAD_RUN_ID: $USERS users, stages $LOAD_STAGES, target $LOAD_HOST"
ready || { log "ABORT: /health/ready is not 200"; exit 10; }
FREE="$(free_gib)"; log "container free disk: ${FREE:-unknown} GiB"
[[ "${FREE:-0}" =~ ^[0-9]+$ ]] && (( FREE >= MIN_FREE_GIB )) || { log "ABORT: less than ${MIN_FREE_GIB} GiB free (or unreadable)"; exit 11; }

IFS=',' read -r -a PATHS <<< "$EGRESS"
declare -a SEEN_IPS=()
for pth in "${PATHS[@]}"; do
  if [[ "$pth" == direct ]]; then ip="$(curl -s -m 12 https://api.ipify.org)"; else ip="$(curl -s -m 12 -x "$pth" https://api.ipify.org)"; fi
  [[ "$ip" =~ ^[0-9a-fA-F:.]+$ ]] || { log "ABORT: egress '$pth' did not answer with an IP (got '${ip:0:40}')"; exit 17; }
  log "egress $pth -> $ip"
  if [[ " ${SEEN_IPS[*]:-} " != *" $ip "* ]]; then SEEN_IPS+=("$ip"); fi
done
UNIQUE_PATHS="$(printf '%s\n' "${PATHS[@]}" | sort -u | wc -l | tr -d ' ')"
(( ${#SEEN_IPS[@]} == UNIQUE_PATHS )) || { log "ABORT: ${UNIQUE_PATHS} egress paths but only ${#SEEN_IPS[@]} distinct public IPs"; exit 18; }
IMAGES="$(lxs "docker ps --format '{{.Names}}={{.Image}}'" 2>/dev/null | grep -E 'backend-service|ai-service' | sed 's#ghcr.io/infinityzero3000/lexilingo/##' | tr '\n' ' ')"
log "images on prod: ${IMAGES}"

# auto-deploy takes this lock with flock -n and skips while it is held, so no deploy lands mid-run
# (2026-12-06: one did, and its rollback left prod down). The holder expires on its own.
STAGE_SECS="$(echo "$LOAD_STAGES" | tr ',' '\n' | awk -F: '{s+=$2} END{print s+0}')"
lx "flock -n $LOCK true" || { log "ABORT: a deploy is running (auto-deploy lock is held)"; exit 15; }
lx "setsid nohup flock -n $LOCK sh -c 'echo \\\$\\\$ > /tmp/load-hold.pid; exec sleep $((STAGE_SECS + 900))' >/dev/null 2>&1 < /dev/null &" >/dev/null 2>&1
sleep 2
lx "flock -n $LOCK true" && { log "ABORT: could not hold the auto-deploy lock"; exit 16; }
log "auto-deploy lock held for up to $((STAGE_SECS + 900))s"

if [[ "$ALLOWLIST" == 1 ]]; then
  CF_RANGES="$(lx "docker exec lexilingo-gateway sh -c 'grep -h set_real_ip_from /etc/nginx/conf.d/default.conf'" 2>/dev/null | awk '{gsub(";","",$2); print $2}')"
  EXEMPT=()
  for ip in "${SEEN_IPS[@]}"; do
    if CF_RANGES="$CF_RANGES" python3 - "$ip" <<'PY'
import ipaddress, os, sys
ip = ipaddress.ip_address(sys.argv[1])
nets = [ipaddress.ip_network(x.strip()) for x in os.environ["CF_RANGES"].split() if x.strip()]
sys.exit(0 if any(ip in n for n in nets if n.version == ip.version) else 1)
PY
    then log "not exempting $ip: inside the gateway's trusted Cloudflare ranges (shared with strangers)"
    else EXEMPT+=("$ip"); fi
  done
  if (( ${#EXEMPT[@]} )); then
    LINES=""; for ip in "${EXEMPT[@]}"; do LINES+="$ip 1; # load-test $LOAD_RUN_ID\n"; done
    lxs "[ -f /tmp/allowlist.orig ] || cp $ALLOW_FILE /tmp/allowlist.orig
printf '$LINES' >> $ALLOW_FILE
if ! docker exec lexilingo-gateway nginx -t >/dev/null 2>&1; then cp /tmp/allowlist.orig $ALLOW_FILE; rm -f /tmp/allowlist.orig; echo NGINX_TEST_FAILED; exit 1; fi
docker exec lexilingo-gateway nginx -s reload
setsid nohup sh -c 'sleep $((STAGE_SECS + 900)); [ -f /tmp/allowlist.orig ] && cp /tmp/allowlist.orig $ALLOW_FILE && rm -f /tmp/allowlist.orig && docker exec lexilingo-gateway nginx -s reload' >/dev/null 2>&1 < /dev/null &
echo \$! > /tmp/allowlist-revert.pid" >>"$OUT/cleanup.log" 2>&1 \
      && log "limits lifted for ${EXEMPT[*]} until the run ends (self-revert in $((STAGE_SECS + 900))s)" \
      || { log "ABORT: could not apply the allowlist (see cleanup.log)"; exit 19; }
  else
    log "no address qualified for the allowlist; every path runs under the normal limits"
  fi
fi

lx "docker exec lexilingo-backend-service grep -c loadtest.example.com /app/scripts/generate_perf_identities.py" >/dev/null 2>&1 \
  || { log "ABORT: prod backend still has the old identity script (reserved e-mail domain); wait for the deploy of this change"; exit 14; }
log "creating learners and tokens"
lx "docker exec lexilingo-backend-service python -m scripts.generate_perf_identities --count $USERS --output /tmp/perf-tokens.jsonl --hours 2 --allow-production" >"$OUT/generate.log" 2>&1 \
  || { log "ABORT: could not create learners (see generate.log)"; exit 12; }
umask 077
lx "docker exec lexilingo-backend-service cat /tmp/perf-tokens.jsonl" > "$SECRETS/tokens.jsonl"
[[ "$(wc -l < "$SECRETS/tokens.jsonl")" -ge "$USERS" ]] || { log "ABORT: token file incomplete"; exit 13; }
ssh "$SSH_HOST" "sudo lxc exec lexilingo -- docker exec -i lexilingo-postgres psql -U lexilingo -d lexilingo -At" < "$HERE/answers.sql" > "$SECRETS/answers.json"
log "answer key: $(wc -c < "$SECRETS/answers.json") bytes"

bash "$HERE/sample_prod.sh" "$OUT/server.txt" $((STAGE_SECS / 7 + 60)) >/dev/null 2>&1 &

( # watchdog: two failed readiness checks in a row, or low disk, stop the load at once
  bad=0
  while sleep 20; do
    if ready; then bad=0; else bad=$((bad + 1)); fi
    f="$(free_gib)"
    if (( bad >= 2 )) || { [[ "$f" =~ ^[0-9]+$ ]] && (( f < 2 )); }; then
      log "WATCHDOG: stopping load (ready failures=$bad, free=${f:-?} GiB)"
      pkill -TERM -f "locust -f $HERE/locustfile.py"; exit 0
    fi
  done
) &
WATCHDOG=$!

caffeinate -dimsu "$VENV/bin/locust" -f "$HERE/locustfile.py" --headless --host "$LOAD_HOST" \
  --tokens-file "$SECRETS/tokens.jsonl" --answers-file "$SECRETS/answers.json" \
  --csv "$OUT/run" --html "$OUT/run.html" --only-summary
RC=$?
kill "$WATCHDOG" 2>/dev/null
log "locust exit code $RC"
case "$RC" in 3) log "run INVALID: error share stayed above the abort limit";; 4) log "run INVALID: the generator stalled (sleep or CPU starvation); do not read its numbers";; esac
lx "docker exec lexilingo-gateway tail -n 900000 /var/log/nginx/access.log" 2>/dev/null \
  | "$VENV/bin/python" "$HERE/gateway_by_ip.py" --run "$LOAD_RUN_ID" --markdown "$OUT/gateway_by_ip.md" | head -12
lx "docker exec lexilingo-gateway grep -c 'limiting connections' /var/log/nginx/error.log" 2>/dev/null | sed 's/^/gateway limit_conn refusals (whole error.log): /'
"$VENV/bin/python" "$HERE/report.py" "$OUT/run_stats.csv" --markdown "$OUT/report.md" || true
log "report: $OUT/report.md"
exit $RC
