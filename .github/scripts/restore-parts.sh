#!/usr/bin/env bash
# Only CD runs on dev can supply production code. An unrelated job may have
# failed in a run whose web deployment and subsequent archive both succeeded.
set -euo pipefail
case "$1" in
  admin|web) name="production-$1-parts" ;;
  *) exit 2 ;;
esac
repo="repos/$GITHUB_REPOSITORY"
dir="$RUNNER_TEMP/$name"
mkdir -p "$dir"
gh api "$repo/actions/workflows/cd.yml/runs?branch=dev&status=completed&per_page=100" \
  --jq '.workflow_runs[] | select(.event == "push" or .event == "workflow_dispatch") | .id' > "$dir/trusted"
gh api "$repo/actions/artifacts?name=$name&per_page=100" \
  --jq '.artifacts | sort_by(.created_at) | reverse[] | select(.expired == false) | .workflow_run.id' > "$dir/runs"
count=0
while read -r run; do
  if [[ "$run" =~ ^[0-9]+$ ]] && grep -Fxq "$run" "$dir/trusted"; then
    gh run download "$run" -n "$name" -D "$dir/previous/$run"
    count=$((count+1))
    if [ "$count" -eq 2 ]; then break; fi
  fi
done < "$dir/runs"

# Flutter has its own versioning step. Vite already fingerprints its outputs.
if [[ "$1" == admin ]]; then
  assets=.vercel/output/static/assets
  mkdir -p "$dir/current"
  shopt -s nullglob
  for path in "$assets"/* "$dir"/previous/*/*; do
    file=$(basename "$path")
    [[ -f "$path" && ! -L "$path" && "$file" =~ ^[a-zA-Z0-9_.-]+-[a-zA-Z0-9_-]{8}\.(js|css)$ ]] || continue
    if [[ "$path" == "$assets/"* ]]; then
      cp "$path" "$dir/current/"
    elif [[ ! -e "$assets/$file" ]]; then
      cp "$path" "$assets/"
    fi
  done
fi
