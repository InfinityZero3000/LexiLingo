#!/usr/bin/env bash
# From the Mac: copies the newest verified backup set, the files and the server state that
# scripts/pull-backups-to-mac.sh keeps in ~/Backups/lexilingo onto a new server, plus server-setup.sh.
#
#   scripts/server-push.sh <ssh-host>                     a VPS that runs Docker itself
#   scripts/server-push.sh <ssh-host> --lxd lexilingo     into an LXD container on that host
#   scripts/server-push.sh <ssh-host> --set 20261227T053036Z
#
# Then on the box: bash /root/lexilingo-restore/server-setup.sh [--rehearsal]. Pull first so the copy is
# fresh: for the real move, stop the old server's app, run its backup, then pull, push and set up.
# The ssh user needs passwordless sudo. Runbook: docs/operations/SERVER_MOVE.md
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC="${LEXILINGO_BACKUP_DEST:-${HOME}/Backups/lexilingo}"
DEST=/root/lexilingo-restore
HOST="${1:-}"; [[ -n "${HOST}" && "${HOST}" != -* ]] || { sed -n 2,11p "$0" | sed 's/^# \{0,1\}//'; exit 2; }
shift
LXD=""; SET=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --lxd) LXD="$2"; shift 2 ;;
    --set) SET="$2"; shift 2 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done

log() { printf '[%s] %s\n' "$(date '+%H:%M:%S')" "$*"; }
die() { echo "ERROR: $*" >&2; exit 1; }
SSH=(ssh ${SSH_CONFIG:+-F "${SSH_CONFIG}"} -o ConnectTimeout=20 -o ServerAliveInterval=30)   # SSH_CONFIG: another ssh_config
if [[ -n "${LXD}" ]]; then
  RSYNC_PATH="sudo lxc exec ${LXD} --mode=non-interactive -- rsync"
  remote() { "${SSH[@]}" "${HOST}" "sudo lxc exec ${LXD} --mode=non-interactive -- $*" < /dev/null; }
else
  RSYNC_PATH="sudo rsync"
  remote() { "${SSH[@]}" "${HOST}" "sudo $*" < /dev/null; }
fi
push() {
  local attempt
  for attempt in 1 2 3; do
    rsync -az --partial --timeout=180 -e "${SSH[*]}" --rsync-path="${RSYNC_PATH}" "$@" && return 0
    log "rsync attempt ${attempt} failed; retrying"; sleep 20
  done
  return 1
}

grep -q '^status=ok' "${SRC}/LAST_RUN" 2>/dev/null \
  || log "WARNING: the last pull did not finish cleanly ($(tr '\n' ' ' < "${SRC}/LAST_RUN" 2>/dev/null)); run scripts/pull-backups-to-mac.sh first"
[[ -f "${SRC}/server-state/checkout/.env.production" ]] || die "no server state in ${SRC}; run scripts/pull-backups-to-mac.sh first"
# Only a set whose checksums the pull verified.
SET="${SET:-$(grep -h '^manifest_' "${SRC}/db/.verified" | sort | tail -n 1 | sed -E 's/manifest_(.*)\.txt/\1/')}"
grep -qx "manifest_${SET}.txt" "${SRC}/db/.verified" || die "set ${SET} is not in ${SRC}/db/.verified"
log "pushing set ${SET} and the server state to ${HOST}${LXD:+ (container ${LXD})}"

remote which rsync >/dev/null || remote "sh -c 'apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq rsync >/dev/null'"
remote mkdir -p "${DEST}/db" "${DEST}/deploy"
remote chmod 700 "${DEST}"
push "${SRC}/db/manifest_${SET}.txt" "${SRC}/db/postgres_${SET}.sql.gz" "${SRC}/db/mongodb_${SET}.archive.gz" "${HOST}:${DEST}/db/"
push "${SRC}/files/" "${HOST}:${DEST}/files/"
push --exclude='host/' "${SRC}/server-state/" "${HOST}:${DEST}/server-state/"
push "${SCRIPT_DIR}/server-setup.sh" "${HOST}:${DEST}/"
push "${SCRIPT_DIR}/../deploy/systemd" "${SCRIPT_DIR}/../deploy/host" "${HOST}:${DEST}/deploy/"
if [[ -n "${LXD}" ]]; then
  # The edge vhost and certificate belong to the host, never inside the container.
  rsync -az -e "${SSH[*]}" --rsync-path="sudo rsync" "${SRC}/server-state/host/" "${HOST}:${DEST}-host/"
  "${SSH[@]}" "${HOST}" "sudo chmod -R go-rwx ${DEST}-host" < /dev/null
  log "edge vhost and certificate: ${HOST}:${DEST}-host/edge-vhost"
fi
remote chmod -R go-rwx "${DEST}"
log "done. On the box, as root: bash ${DEST}/server-setup.sh --rehearsal   (or without --rehearsal for the real move)"
