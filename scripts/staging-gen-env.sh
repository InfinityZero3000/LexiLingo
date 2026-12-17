#!/usr/bin/env bash
# Writes .env.staging (from the example) and .env.staging.secrets (fresh random values).
# Never copies anything from prod. Refuses to overwrite existing files unless --force.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
[[ -f /etc/lexilingo-stg ]] || { echo "not the staging container" >&2; exit 1; }
if [[ -e .env.staging.secrets && "${1:-}" != --force ]]; then
  echo ".env.staging.secrets exists; pass --force to replace it (existing databases keep the old passwords)" >&2
  exit 1
fi
rand() { head -c 48 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c "${1:-40}"; }
cp .env.staging.example .env.staging
umask 077
cat > .env.staging.secrets <<SECRETS
POSTGRES_PASSWORD=$(rand 32)
REDIS_PASSWORD=$(rand 32)
SECRET_KEY=$(rand 64)
MONGO_ROOT_USER=stgroot
MONGO_ROOT_PASSWORD=$(rand 32)
MONGO_APP_USER=stgapp
MONGO_APP_PASSWORD=$(rand 32)
LEARNER_STATE_INTERNAL_TOKEN=$(rand 48)
AI_ADMIN_API_KEY=$(rand 40)
AI_AUDIT_INGEST_SECRET=$(rand 40)
GRAFANA_ADMIN_PASSWORD=$(rand 20)
SECRETS
mkdir -p backend-service/data/media ai-service/data
[[ -e backend-service/firebase-service-account.json ]] || echo '{}' > backend-service/firebase-service-account.json
echo "wrote .env.staging and .env.staging.secrets"
