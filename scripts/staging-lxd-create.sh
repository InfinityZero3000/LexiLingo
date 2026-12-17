#!/usr/bin/env bash
# Run on the VPS host (not inside a container). Creates the staging LXD container next to prod.
#   sudo scripts/staging-lxd-create.sh [memory] [cpus]      defaults: 2500MiB, 2 CPUs
# Memory is a ceiling for the whole container; swap is allowed and ranked first to be swapped
# out, so prod keeps its RAM. Uses only the default profile: the lexilingo profile pins prod's IP.
# Does not touch the prod container.
set -euo pipefail
MEMORY="${1:-2500MiB}"; CPUS="${2:-2}"; NAME=lexilingo-stg

if lxc info "$NAME" >/dev/null 2>&1; then echo "$NAME already exists" >&2; exit 1; fi
lxc launch ubuntu:24.04 "$NAME" -p default \
  -c limits.cpu="$CPUS" -c limits.memory="$MEMORY" \
  -c limits.memory.swap=true -c limits.memory.swap.priority=10 \
  -c boot.autostart=false -c security.nesting=true \
  -d root,size=25GB
lxc exec "$NAME" -- cloud-init status --wait >/dev/null 2>&1 || true
lxc exec "$NAME" -- sh -c 'apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq docker.io docker-compose-v2 gzip curl >/dev/null && touch /etc/lexilingo-stg && mkdir -p /opt/lexilingo-stg /var/lib/lexilingo-stg'
echo "created $NAME. Next, from the repo checkout on your Mac: scripts/staging-sync.sh"
