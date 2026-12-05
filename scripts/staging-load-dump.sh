#!/usr/bin/env bash
# Load a prod postgres dump into staging, anonymise it, and keep the result as the baseline
# that staging-reset.sh restores. Postgres only: chat history in Mongo is never copied.
#   scripts/staging-load-dump.sh <backup.sql.gz> [STAGING_PASSWORD]
# Every learner ends up as user-<id>@stg.invalid with the one shared staging password.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib-staging.sh"

DUMP="${1:?usage: staging-load-dump.sh <backup.sql.gz> [password]}"
PASSWORD="${2:-$(head -c 24 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 16)}"
[[ -f "$DUMP" ]] || { echo "no such file: $DUMP" >&2; exit 1; }
gzip -t "$DUMP"

compose stop backend-service backend-reminder-worker backend-reminder-beat >/dev/null 2>&1 || true
psql_stg -c "DROP SCHEMA public CASCADE; CREATE SCHEMA public;"
gunzip -c "$DUMP" | psql_stg -q >/dev/null

compose start backend-service >/dev/null
wait_healthy backend-service 300
HASH="$(compose exec -T backend-service python -c "import bcrypt,sys; print(bcrypt.hashpw(sys.argv[1].encode(), bcrypt.gensalt()).decode())" "$PASSWORD")"
psql_stg -v pwhash="$HASH" < scripts/staging-anonymize.sql

LEFT="$(psql_stg -At -c "SELECT count(*) FROM users WHERE email NOT LIKE '%@stg.invalid'")"
[[ "$LEFT" == 0 ]] || { echo "anonymisation incomplete: $LEFT users keep a real email" >&2; exit 1; }

compose stop backend-service >/dev/null
compose exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB"' | gzip > "${STG_BASELINE}"
compose exec -T redis sh -c 'redis-cli -a "$REDIS_PASSWORD" FLUSHALL' >/dev/null 2>&1 || true
compose start backend-service >/dev/null
wait_healthy backend-service 300
echo "loaded, anonymised and saved baseline ${STG_BASELINE}; shared learner password: ${PASSWORD}"
