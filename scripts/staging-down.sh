#!/usr/bin/env bash
# Stop staging and give the memory back. Data volumes are kept; --purge deletes them.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib-staging.sh"
if [[ "${1:-}" == --purge ]]; then
  compose down -v --remove-orphans
  rm -f "${STG_BASELINE}"
else
  compose down --remove-orphans
fi
echo "staging stopped"
