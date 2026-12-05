#!/usr/bin/env bash
# Put staging back to the saved baseline so every load-test run starts from the same data:
# postgres restored, Redis flushed, backend restarted. Aborts if there is no baseline.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib-staging.sh"
[[ -f "${STG_BASELINE}" ]] || { echo "no baseline: run staging-load-dump.sh first" >&2; exit 1; }
gzip -t "${STG_BASELINE}"

compose stop backend-service backend-reminder-worker backend-reminder-beat >/dev/null 2>&1 || true
psql_stg -c "DROP SCHEMA public CASCADE; CREATE SCHEMA public;"
gunzip -c "${STG_BASELINE}" | psql_stg -q >/dev/null
compose exec -T redis sh -c 'redis-cli -a "$REDIS_PASSWORD" FLUSHALL' >/dev/null 2>&1
compose start backend-service >/dev/null
wait_healthy backend-service 300
echo "staging reset to baseline"
