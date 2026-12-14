#!/usr/bin/env bash
# Run inside the production LXD container, after the campaign images pass CI and deploy.
set -euo pipefail
ROOT="${PROJECT_ROOT:-/opt/lexilingo}"
CONFIG="${CAMPAIGN_CONFIG:-${ROOT}/docs/research/production-campaign-2026-12.json}"
STATE="${RESEARCH_STATE_DIR:-/var/lib/lexilingo}"
TAGS="${STATE}/auto-deploy/image-tags.env"
cd "${ROOT}"

if [[ "${1:-}" != "--activate" ]]; then
  echo 'Usage: scripts/install-research-campaign.sh --activate'
  echo 'Requires CI-deployed campaign images; configures voluntary in-app enrollment and read-only timers.'
  exit 2
fi
[[ "$(id -u)" == 0 ]] || { echo 'Run as root inside the production LXD container'; exit 2; }
[[ -s "${TAGS}" && -f "${CONFIG}" && -f .env.production ]] || { echo 'Missing production files'; exit 2; }
mkdir -p "${STATE}"
exec 9>"${STATE}/auto-deploy/lock"
flock -w 120 9 || { echo 'Another deployment holds the lock'; exit 2; }
umask 077

# Reject an old image before modifying configuration. These imports do not send traffic or messages.
docker exec lexilingo-backend-service python -c 'from app.services.learning_eval_campaign import enrollment_open; from scripts.learning_eval_campaign import snapshot; from app.core.config import settings; assert settings.is_production'
docker exec lexilingo-ai-service python -c 'import os; from api.services.production_telemetry import ProductionMeasurementMiddleware; assert os.environ.get("ENVIRONMENT") == "production"'

compose() {
  docker compose -f docker-compose.yml -f docker-compose.images.yml \
    --env-file .env.production --env-file .env.production.secrets --env-file "${TAGS}" "$@"
}

BACKUP="${STATE}/research-env-before-$(date -u +%Y%m%dT%H%M%SZ)"
cp -p .env.production "${BACKUP}"
chmod 600 "${BACKUP}"
rollback() {
  local result=$?
  trap - ERR
  cp "${BACKUP}" .env.production
  compose up -d --no-deps --no-build backend-service backend-reminder-worker backend-reminder-beat prometheus
  echo "Campaign activation failed; previous environment restored. Exit ${result}. Check service health."
  exit "${result}"
}
trap rollback ERR

python3 - "${CONFIG}" <<'PY'
from datetime import datetime, timezone
from pathlib import Path
import json, os, sys, tempfile
config = json.loads(Path(sys.argv[1]).read_text())
start, end = [datetime.fromisoformat(config[k]) for k in ('enrollment_start', 'enrollment_end')]
if not start.tzinfo or not end.tzinfo or end <= start or datetime.now(timezone.utc) >= end:
    raise SystemExit('Campaign dates invalid or recruitment already ended')
updates = {
    'LEARNING_EVAL_CAMPAIGN_ID': config['campaign_id'],
    'LEARNING_EVAL_ENROLLMENT_OPENS_AT': start.isoformat(),
    'LEARNING_EVAL_ENROLLMENT_CLOSES_AT': end.isoformat(),
    'LEARNING_EVAL_REMINDERS_ENABLED': 'false',
}
path = Path('.env.production')
lines = [line for line in path.read_text().splitlines() if line.split('=', 1)[0] not in updates]
lines += [f'{key}={value}' for key, value in updates.items()]
fd, temporary = tempfile.mkstemp(dir=path.parent)
with os.fdopen(fd, 'w') as stream:
    stream.write('\n'.join(lines) + '\n')
os.replace(temporary, path)
PY
compose config --quiet
compose up -d --no-deps --no-build backend-service backend-reminder-worker backend-reminder-beat prometheus

healthy=false
for attempt in $(seq 1 60); do
  backend="$(docker inspect -f '{{.State.Health.Status}}' lexilingo-backend-service)"
  if [[ "${backend}" == healthy ]]; then healthy=true; break; fi
  sleep 2
done
[[ "${healthy}" == true ]]
# Idempotent; creates only hidden study papers, never user answers or enrollments.
docker exec lexilingo-backend-service python -m scripts.seed_learning_eval_exams
# Authentication-rejection probes initialize both HTTP counters without creating a
# participant, model call or learning observation. Their IDs exclude them from telemetry.
docker exec -i lexilingo-ai-service python - <<'PY'
import json, time, urllib.error, urllib.parse, urllib.request
for url, method in [
    ('http://backend-service:8000/api/v1/learning-eval/status', 'GET'),
    ('http://127.0.0.1:8001/api/v1/lexi/stream', 'POST'),
]:
    request = urllib.request.Request(url, method=method, headers={'X-Request-ID': 'perf-campaign-smoke-auth'},
                                     data=b'{}' if method == 'POST' else None)
    try:
        urllib.request.urlopen(request, timeout=10)
        raise SystemExit('Probe unexpectedly succeeded without authentication')
    except urllib.error.HTTPError as error:
        if error.code not in (401, 403, 422):
            raise SystemExit('Authentication probe returned an unexpected status')
expression = 'sum by(job)(increase(http_requests_total{job=~"lexilingo-backend|lexilingo-ai-service"}[5m]))'
query = 'http://prometheus:9090/api/v1/query?' + urllib.parse.urlencode({'query': expression})
for attempt in range(40):
    with urllib.request.urlopen(query, timeout=10) as response:
        result = json.load(response)
    jobs = {series['metric'].get('job') for series in result.get('data', {}).get('result', [])}
    if {'lexilingo-backend', 'lexilingo-ai-service'} <= jobs:
        break
    time.sleep(2)
else:
    raise SystemExit('Prometheus has not collected both HTTP counter series')

import asyncio
from datetime import datetime, timedelta, timezone
from api.core.database import mongodb_manager
async def verify_persistence():
    await mongodb_manager.connect()
    try:
        found = await mongodb_manager.db.production_request_metrics.find_one({
            'traffic_class': 'synthetic', 'event_type': 'http_request',
            'ts': {'$gte': datetime.now(timezone.utc) - timedelta(minutes=3)},
        }, {'_id': 1})
        if found is None:
            raise RuntimeError('Synthetic ingress probe was not persisted')
    finally:
        await mongodb_manager.disconnect()
asyncio.run(verify_persistence())
PY
python3 scripts/research_campaign.py --config "${CONFIG}"

for unit in campaign operations final; do
  install -m 644 "deploy/systemd/lexilingo-research-${unit}.service" /etc/systemd/system/
  install -m 644 "deploy/systemd/lexilingo-research-${unit}.timer" /etc/systemd/system/
done
systemctl daemon-reload
systemctl enable --now lexilingo-research-campaign.timer lexilingo-research-operations.timer lexilingo-research-final.timer
systemctl start lexilingo-research-operations.service
trap - ERR
echo 'Campaign configured; recruitment follows fixed UTC dates. External reminders disabled.'
systemctl list-timers 'lexilingo-research-*' --no-pager
