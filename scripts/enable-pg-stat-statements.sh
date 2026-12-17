#!/usr/bin/env bash
# Creates the extension once postgres runs with docker-compose.observability.yml.
set -euo pipefail
CONTAINER="${POSTGRES_CONTAINER:-lexilingo-postgres}"
sudo docker exec "$CONTAINER" sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -c "CREATE EXTENSION IF NOT EXISTS pg_stat_statements;"'
echo "pg_stat_statements enabled in $CONTAINER"
