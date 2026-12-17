#!/usr/bin/env bash
# From a dev machine: copy a git ref into the staging container (no git credentials needed there).
#   scripts/staging-sync.sh [ref]     default origin/dev
# Keeps .env.staging*, data and state; replaces tracked files.
set -euo pipefail
REF="${1:-origin/dev}"; HOST="${STG_HOST:-ovh-vps}"
git archive "$REF" | ssh "$HOST" 'sudo lxc exec lexilingo-stg -- tar -x -C /opt/lexilingo-stg'
echo "synced $REF ($(git rev-parse --short "$REF")) to lexilingo-stg:/opt/lexilingo-stg"
