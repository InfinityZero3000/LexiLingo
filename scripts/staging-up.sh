#!/usr/bin/env bash
# Start the staging stack (inside the staging LXD container).
#   scripts/staging-up.sh --tag sha-<commit> [--monitoring]
# --tag picks the GHCR images for backend and ai-service; it is remembered for later runs.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib-staging.sh"

TAG=""; MONITORING=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --tag) TAG="$2"; shift 2 ;;
    --monitoring) MONITORING=on; shift ;;
    -h|--help) sed -n 2,4p "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done

[[ -f .env.staging.secrets ]] || { echo "run scripts/staging-gen-env.sh first" >&2; exit 1; }
if [[ -n "$TAG" ]]; then
  printf 'BACKEND_TAG=%s\nAI_TAG=%s\n' "$TAG" "$TAG" > "${STG_TAGS_FILE}"
fi
[[ -f "${STG_TAGS_FILE}" ]] || { echo "pass --tag sha-<commit> once" >&2; exit 1; }
[[ -n "$MONITORING" ]] && echo on > "${STG_MODE_FILE}"

compose pull backend-service ai-service
compose build fake-groq
compose up -d --no-build --remove-orphans

wait_healthy postgres 120
wait_healthy mongodb 180
compose exec -T mongodb mongosh --quiet -u "$(grep ^MONGO_ROOT_USER .env.staging.secrets | cut -d= -f2)" \
  -p "$(grep ^MONGO_ROOT_PASSWORD .env.staging.secrets | cut -d= -f2)" --authenticationDatabase admin --eval "
  const d = db.getSiblingDB('lexilingo');
  if (!d.getUser('$(grep ^MONGO_APP_USER .env.staging.secrets | cut -d= -f2)')) {
    d.createUser({user: '$(grep ^MONGO_APP_USER .env.staging.secrets | cut -d= -f2)',
                  pwd: '$(grep ^MONGO_APP_PASSWORD .env.staging.secrets | cut -d= -f2)',
                  roles: [{role: 'readWrite', db: 'lexilingo'}]});
    print('created mongo app user');
  }"
compose up -d --no-build ai-service
wait_healthy backend-service 300
wait_healthy ai-service 600
compose ps
echo "staging up. API: http://$(hostname -I | awk '{print $1}')/health"
