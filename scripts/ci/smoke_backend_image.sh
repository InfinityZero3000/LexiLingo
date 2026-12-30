#!/usr/bin/env bash
# Start a built backend image the way production does (API and both workers, their real commands) and wait
# for the health checks of docker-compose.yml. A worker that cannot start never turns healthy.
#   scripts/ci/smoke_backend_image.sh <image>
set -euo pipefail

export SMOKE_IMAGE="${1:?usage: smoke_backend_image.sh <image>}"
root="$(cd "$(dirname "$0")/../.." && pwd)"
work="$(mktemp -d)"
export SMOKE_ENV="$work/app.env"

cat > "$SMOKE_ENV" <<'ENV'
APP_ENV=production
SECRET_KEY=smoke-throwaway-value
ALLOWED_ORIGINS=https://smoke.invalid
ALLOWED_HOSTS=127.0.0.1
GOOGLE_CLIENT_ID=smoke
GOOGLE_ADMIN_CLIENT_ID=smoke
ENV

# Compose wants a value for every ${VAR:?} in the file, also for services that never start here.
grep -oE '\$\{[A-Z_]+:\?' "$root/docker-compose.yml" | tr -dc 'A-Z_\n' | sort -u | sed 's/$/=smoke-throwaway-value/' > "$work/compose.env"

compose() {
  docker compose -p backend-image-smoke --project-directory "$root" --env-file "$work/compose.env" \
    -f "$root/docker-compose.yml" -f "$root/scripts/ci/backend-image-smoke.yml" "$@"
}
cleanup() { compose down -v --timeout 5 >/dev/null 2>&1 || true; rm -rf "$work"; }
trap cleanup EXIT

if ! compose up -d --no-build --wait --wait-timeout 240 backend-service backend-reminder-worker backend-long-worker; then
  compose ps -a
  compose logs --tail 60 backend-service backend-reminder-worker backend-long-worker
  echo "::error::the backend image does not start the way production starts it"
  exit 1
fi
compose ps
