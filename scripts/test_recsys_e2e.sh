#!/usr/bin/env bash
# Offline RecGraph ranker over HTTP. Backend tests reset their own PostgreSQL schema.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
ai="${AI_PYTHON:-$root/ai-service/venv/bin/python}"
backend="${BACKEND_PYTHON:-$root/backend-service/venv/bin/python}"
export DATABASE_URL="${TEST_DATABASE_URL:?Set TEST_DATABASE_URL to an isolated local PostgreSQL test database}"
"$backend" -c 'import os
from sqlalchemy.engine import make_url
u = make_url(os.environ["TEST_DATABASE_URL"])
if u.host not in ("127.0.0.1", "localhost", "::1") or not (u.database or "").endswith("_test"):
    raise SystemExit("Use a local disposable database ending in _test")'
port="${RECSYS_TEST_PORT:-55472}"
export RECSYS_TEST_AI_URL="http://127.0.0.1:$port/api/v1"
export SECRET_KEY=local-regression-test-only-key-000000000000000 REDIS_URL='' APP_ENV=testing
cd "$root/ai-service"
ENVIRONMENT=development LEARNER_STATE_MODE=off HF_HUB_OFFLINE=1 BENCHMARK_REDIS_DISABLED=1 \
  AI_ADMIN_API_KEY=local-rec-fixture-key TRACECAG_PREFER_CLOUD_LLM=false \
  "$ai" -m uvicorn tests.rec_graph_app:app --host 127.0.0.1 --port "$port" &
pid=$!
trap 'kill "$pid" 2>/dev/null || true; wait "$pid" || true' EXIT
for _ in {1..60}; do
  kill -0 "$pid"
  if curl -fs "http://127.0.0.1:$port/openapi.json" >/dev/null; then break; fi
  sleep 1
done
curl -fs "http://127.0.0.1:$port/openapi.json" >/dev/null
cd "$root/backend-service"
AI_ADMIN_API_KEY='' "$backend" -m pytest -q --tb=short tests/test_recsys_e2e.py "$@"
