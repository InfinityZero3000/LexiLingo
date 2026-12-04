#!/usr/bin/env bash
# The staging scripts drop schemas, so they must refuse to run outside the staging container,
# and the staging compose must not publish prod's TLS port or reuse prod's env files.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
fail() { echo "FAIL: $*" >&2; exit 1; }

if [[ -f /etc/lexilingo-stg ]]; then
  echo "skip guard check: running inside the staging container"
else
  for s in staging-up staging-down staging-reset staging-load-dump staging-gen-env; do
    if out="$("$ROOT/scripts/$s.sh" x 2>&1)"; then fail "$s ran outside staging"; fi
    grep -qE "not the staging container|/etc/lexilingo-stg" <<<"$out" || fail "$s gave no guard message: $out"
  done
fi

grep -q '"443' "$ROOT/docker-compose.staging.yml" && fail "staging publishes 443"
grep -q '\.env\.production' "$ROOT/docker-compose.staging.yml" && fail "staging references prod env files"
grep -q 'GROQ_BASE_URL: http://fake-groq' "$ROOT/docker-compose.staging.yml" || fail "ai-service not pointed at fake-groq"
echo "staging guard test passed"
