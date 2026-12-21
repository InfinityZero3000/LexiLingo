#!/usr/bin/env bash
# Regenerate the Python lockfiles that CI and both Dockerfiles install.
#   scripts/lock-deps.sh             add or drop packages after a requirements.txt edit, keep other pins
#   scripts/lock-deps.sh --upgrade   move every package to its newest allowed version
#   scripts/lock-deps.sh --check     fail when a lockfile no longer matches its requirements.txt
set -euo pipefail
cd "$(dirname "$0")/.."

mode="${1:-}"
case "$mode" in "" | --upgrade | --check) ;; *) sed -n '2,5p' "$0"; exit 2 ;; esac

lock() {
  local service="$1" python="$2"; shift 2
  local out="$service/requirements.lock" target
  target="$out"
  if [ "$mode" = "--check" ]; then
    target="$(mktemp)"
    cp "$out" "$target"
  fi
  local upgrade=()
  if [ "$mode" = "--upgrade" ]; then upgrade=(--upgrade); fi
  uv pip compile "$service/requirements.txt" "$@" ${upgrade[@]+"${upgrade[@]}"} --quiet --no-annotate \
    --python-version "$python" --python-platform x86_64-manylinux_2_34 \
    --custom-compile-command "scripts/lock-deps.sh" -o "$target" > /dev/null
  if [ "$mode" = "--check" ]; then
    diff -u "$out" "$target" || { echo "$out is out of date: run scripts/lock-deps.sh" >&2; exit 1; }
    rm -f "$target"
  fi
}

# Python versions match the FROM lines of each Dockerfile.prod.
lock backend-service 3.13
lock ai-service 3.11 -c ai-service/constraints-ai.txt \
  --extra-index-url https://download.pytorch.org/whl/cpu --index-strategy unsafe-best-match
