#!/usr/bin/env bash
# Streams server-side samples from the prod container every ~7s into $1 and stops the load
# (SIGTERM to locust) if memory is nearly gone. Usage: sample_prod.sh OUT [ITERATIONS]
set -u
OUT="${1:?out file}"; N="${2:-150}"; SSH_HOST="${SSH_HOST:-ovh-vps}"; MIN_AVAIL_MIB="${MIN_AVAIL_MIB:-200}"
ssh -o ServerAliveInterval=15 "$SSH_HOST" 'sudo lxc exec lexilingo -- sh -s' <<REMOTE | while IFS= read -r line; do
i=0
while [ \$i -lt $N ]; do
  i=\$((i+1))
  echo "T \$(date +%s)"
  awk '/MemAvailable/{a=\$2}/SwapTotal/{st=\$2}/SwapFree/{sf=\$2}END{printf "MEM avail_mib=%d swap_used_mib=%d\n",a/1024,(st-sf)/1024}' /proc/meminfo
  echo "LOAD \$(cut -d' ' -f1-3 /proc/loadavg) \$(grep -m1 some /proc/pressure/cpu 2>/dev/null)"
  docker stats --no-stream --format 'DOCKER {{.Name}} cpu={{.CPUPerc}} mem={{.MemUsage}}' 2>/dev/null
  docker exec lexilingo-postgres sh -c 'psql -U "\$POSTGRES_USER" -d "\$POSTGRES_DB" -Atc "select '"'"'PG conns='"'"'||count(*)||'"'"' active='"'"'||count(*) filter (where state='"'"'active'"'"')||'"'"' idle_in_tx='"'"'||count(*) filter (where state like '"'"'idle in%'"'"') from pg_stat_activity"' 2>/dev/null
  docker exec lexilingo-redis sh -c 'redis-cli -a "\$REDIS_PASSWORD" --no-auth-warning info stats 2>/dev/null | grep -E "instantaneous_ops_per_sec"' 2>/dev/null | sed 's/^/REDIS /'
  sleep 5
done
REMOTE
  echo "$line" >> "$OUT"
  if [[ "$line" == MEM* ]]; then
    avail="${line#*avail_mib=}"; avail="${avail%% *}"
    if [[ "$avail" =~ ^[0-9]+$ ]] && (( avail < MIN_AVAIL_MIB )); then
      echo "GUARD memory available ${avail} MiB < ${MIN_AVAIL_MIB}: stopping load" | tee -a "$OUT"
      pkill -TERM -f "locust -f" || true
    fi
  fi
done
