#!/usr/bin/env bash
# Copies production backups onto this Mac, so losing the VPS does not lose the data with it.
# Also copies the files the database dumps do not cover: uploaded media (backend-service/data/media)
# and ai-service/data both live inside the checkout on the server, and backup-prod.sh never saw them.
# And everything else a new server needs (env, secrets, deploy state, edge vhost): server-state/,
# which scripts/server-push.sh carries to the new box. Moving servers: docs/operations/SERVER_MOVE.md.
#
#   scripts/pull-backups-to-mac.sh            pull now
#   scripts/pull-backups-to-mac.sh --install  install a LaunchAgent that pulls after each server backup
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/lib-backup-common.sh
source "${SCRIPT_DIR}/lib-backup-common.sh"

DEST="${LEXILINGO_BACKUP_DEST:-${HOME}/Backups/lexilingo}"
SSH_HOST="${SSH_HOST:-ovh-vps}"
REMOTE_ROOT="${REMOTE_ROOT:-/opt/lexilingo}"
LXD_CONTAINER="${LXD_CONTAINER:-lexilingo}"
# The ETL snapshots (~340 MB) and model cache (~920 MB) can be rebuilt on a new box (pinned ETL sync, model
# downloads), and the Mac's link to the VPS has measured ~20 KB/s. Copy them only on a fast link: PULL_VOLUMES=1.
PULL_VOLUMES="${PULL_VOLUMES:-0}"
KEEP_DAYS="${KEEP_DAYS:-60}"
KEEP_ALL_HOURS="${KEEP_ALL_HOURS:-48}"
MIN_KEEP_SETS="${MIN_KEEP_SETS:-28}"
# Server backups run hourly; older than this means the server side has stopped.
STALE_HOURS="${STALE_HOURS:-3}"
EDGE_VHOST_DIR="${EDGE_VHOST_DIR:-/home/ubuntu/workplace/gateway/conf.d/lexilingo}"
LABEL="me.lexilingo.backup-pull"

log() { printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"; }

notify() {
  osascript -e "display notification \"$1\" with title \"LexiLingo backup\"" >/dev/null 2>&1 || true
}

fail() {
  log "ERROR: $*"
  printf 'status=failed\ntime=%s\nreason=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" > "${DEST}/LAST_RUN"
  notify "Backup pull failed: $*"
  exit 1
}

# launchd starts a missed slot as the Mac wakes, often before the network is back.
wait_for_server() {
  local _
  for _ in 1 2 3 4 5 6; do
    ssh -o BatchMode=yes -o ConnectTimeout=10 "${SSH_HOST}" true 2>/dev/null && return 0
    sleep 20
  done
  return 1
}

# rsync runs inside the LXD container through lxc exec; there is no SSH into the container itself.
# The Mac's network drops (sleep, Wi-Fi): --partial keeps what arrived and a retry resumes it.
# -z: the link to ovh-vps has measured 8-20 KB/s, and env, JSON and lists compress well.
pull() {
  local attempt
  for attempt in 1 2 3; do
    rsync -az --partial --timeout=180 -e "ssh -o BatchMode=yes -o ConnectTimeout=20 -o ServerAliveInterval=30" \
      --rsync-path="sudo lxc exec ${LXD_CONTAINER} --mode=non-interactive -- rsync" "$@" && return 0
    log "rsync attempt ${attempt} failed; retrying"
    sleep 30
  done
  return 1
}

# Same, from the VPS host itself (edge vhost and certificate, host firewall unit).
pull_host() {
  rsync -az --partial --timeout=180 -e "ssh -o BatchMode=yes -o ConnectTimeout=20 -o ServerAliveInterval=30" \
    --rsync-path="sudo rsync" "$@"
}

# Prints those of the given absolute container paths that exist. Fails only when the container cannot be asked.
remote_existing() {
  ssh -o BatchMode=yes -o ConnectTimeout=20 "${SSH_HOST}" \
    "sudo timeout 60 lxc exec ${LXD_CONTAINER} --mode=non-interactive -- sh -c 'for p in \"\$@\"; do [ -e \"\$p\" ] && echo \"\$p\"; done; exit 0' sh $*" \
    < /dev/null
}

# What a new server needs that neither git nor the dumps hold. A file that changed since the last
# pull is kept under server-state-history/<stamp>/ first, so an env edit can be undone from here.
# Only the env pair and /var/lib/lexilingo are required; anything else missing is a warning, so one
# file removed on the server cannot stop the pull.
pull_server_state() {
  local state="${DEST}/server-state" hist existing path
  hist="${DEST}/server-state-history/$(date -u +%Y%m%dT%H%M%SZ)"
  mkdir -p "${state}/checkout" "${state}/host" && chmod 700 "${DEST}" "${state}"
  local -a wanted=("${REMOTE_ROOT}/.env.production" "${REMOTE_ROOT}/.env.production.secrets"
    "${REMOTE_ROOT}/backend-service/firebase-service-account.json" "${REMOTE_ROOT}/backend-service/.env"
    "${REMOTE_ROOT}/ai-service/.env" "${REMOTE_ROOT}/.deploy" "${REMOTE_ROOT}/backend-service/data" "${REMOTE_ROOT}/ai-service/data"
    /var/lib/lexilingo /etc/lexilingo-alerts /var/lib/docker/volumes/lexilingo_content_etl_data/_data
    /var/lib/docker/volumes/lexilingo_ai_models/_data)
  existing="$(remote_existing "${wanted[@]}")" || { log "could not list the server state paths"; return 1; }
  has() { grep -qxF "$1" <<< "${existing}"; }
  for path in "${wanted[@]}"; do has "${path}" || log "WARNING: ${path} is not on the server; not copied"; done
  has "${REMOTE_ROOT}/.env.production" && has "${REMOTE_ROOT}/.env.production.secrets" && has /var/lib/lexilingo \
    || { log "the env pair or /var/lib/lexilingo is missing on the server"; return 1; }

  grep -E "^${REMOTE_ROOT}/[^/]+(/[^/]+)?$" <<< "${existing}" | grep -vE '/(\.deploy|data)$' \
    | sed "s|^${REMOTE_ROOT}/||" > "${state}/.checkout-files"
  pull --files-from="${state}/.checkout-files" --backup --backup-dir="${hist}/checkout" \
    "${SSH_HOST}:${REMOTE_ROOT}/" "${state}/checkout/" || return 1
  # Env history and course dumps taken before risky edits.
  if has "${REMOTE_ROOT}/.deploy"; then
    pull --backup --backup-dir="${hist}/deploy" "${SSH_HOST}:${REMOTE_ROOT}/.deploy/" "${state}/checkout/.deploy/" || return 1
  fi
  # Auto-deploy tags, WARP keys, reference corpus, status files. The lock is a live flock.
  pull --exclude='auto-deploy/lock' --backup --backup-dir="${hist}/var-lib-lexilingo" \
    "${SSH_HOST}:/var/lib/lexilingo/" "${state}/var-lib-lexilingo/" || return 1
  if has /etc/lexilingo-alerts; then
    pull --backup --backup-dir="${hist}/etc-lexilingo-alerts" "${SSH_HOST}:/etc/lexilingo-alerts/" "${state}/etc-lexilingo-alerts/" || return 1
  fi
  if [[ "${PULL_VOLUMES}" == 1 ]]; then
    for path in content_etl_data ai_models; do
      has "/var/lib/docker/volumes/lexilingo_${path}/_data" || continue
      pull "${SSH_HOST}:/var/lib/docker/volumes/lexilingo_${path}/_data/" "${state}/volumes/${path}/" || return 1
    done
  fi
  # Owner and mode of every copied path: the Mac cannot keep them, and the app reads some files as uid 1000.
  ssh -o BatchMode=yes -o ConnectTimeout=20 "${SSH_HOST}" \
    "sudo timeout 300 lxc exec ${LXD_CONTAINER} -- find $(tr '\n' ' ' <<< "${existing}") -printf '%U:%G %m %p\\n'" < /dev/null \
    > "${state}/ownership.txt.tmp" && mv "${state}/ownership.txt.tmp" "${state}/ownership.txt" || return 1
  # Host side: the edge vhost with its Cloudflare origin certificate, the firewall unit, the LXD layout.
  if ssh -o BatchMode=yes -o ConnectTimeout=20 "${SSH_HOST}" "sudo test -d ${EDGE_VHOST_DIR}" < /dev/null; then
    pull_host --backup --backup-dir="${hist}/host" "${SSH_HOST}:${EDGE_VHOST_DIR}/" "${state}/host/edge-vhost/" || return 1
  else
    log "WARNING: ${EDGE_VHOST_DIR} is not on the host; edge vhost not copied"
  fi
  ssh -o BatchMode=yes -o ConnectTimeout=20 "${SSH_HOST}" \
    "sudo timeout 30 lxc config show ${LXD_CONTAINER} --expanded" < /dev/null > "${state}/host/lxc-config.yaml" || return 1
  chmod -R go-rwx "${state}"
  [[ -d "${hist}" ]] && chmod -R go-rwx "${hist}"
  return 0
}

# History of changed state files, kept as long as the dumps (KEEP_DAYS); the current copy is in server-state/.
prune_state_history() {
  local dir="${DEST}/server-state-history" cutoff stamp
  [[ -d "${dir}" ]] || return 0
  cutoff="$(date -u -v-"${KEEP_DAYS}"d +%Y%m%dT%H%M%SZ)"
  for stamp in "${dir}"/*; do
    [[ -d "${stamp}" && "$(basename "${stamp}")" < "${cutoff}" ]] && rm -rf "${stamp}"
  done
  return 0
}

# Manifest lines are "<sha256>  <server path>"; the file sits next to it here.
verify_manifest() {
  local manifest="$1" sum path name
  while read -r sum path; do
    [[ -z "${sum}" ]] && continue
    name="$(basename "${path}")"
    [[ -f "${DEST}/db/${name}" ]] || { log "missing ${name} listed in $(basename "${manifest}")"; return 1; }
    [[ "$(shasum -a 256 "${DEST}/db/${name}" | cut -d' ' -f1)" == "${sum}" ]] || { log "checksum mismatch: ${name}"; return 1; }
  done < "${manifest}"
}

# The same rule as the server, so a set it still has is not deleted here and copied again.
prune_old_sets() {
  local stamp
  prune_backup_sets "${DEST}/db" "${KEEP_ALL_HOURS}" "${KEEP_DAYS}" "${MIN_KEEP_SETS}" | while read -r stamp; do
    sed -i '' "/^manifest_${stamp}.txt$/d" "${DEST}/db/.verified" 2>/dev/null || true
  done
}

run_pull() {
  mkdir -p "${DEST}/db" "${DEST}/files"
  touch "${DEST}/db/.verified"
  log "pulling into ${DEST}"
  wait_for_server || fail "could not reach ${SSH_HOST}"

  # Never --delete: a wiped or pruned server must not be able to empty the copy.
  pull --include='manifest_*.txt' --include='postgres_*.sql.gz' --include='mongodb_*.archive.gz' --exclude='*' \
    "${SSH_HOST}:${REMOTE_ROOT}/backups/" "${DEST}/db/" || fail "could not reach ${SSH_HOST} for the database dumps"

  local manifest name newest verified=0
  for manifest in "${DEST}/db"/manifest_*.txt; do
    [[ -f "${manifest}" ]] || continue
    name="$(basename "${manifest}")"
    grep -qx "${name}" "${DEST}/db/.verified" && continue
    verify_manifest "${manifest}" || fail "backup set ${name} does not match its checksums"
    echo "${name}" >> "${DEST}/db/.verified"
    verified=$((verified + 1))
  done

  newest="$(ls -1 "${DEST}/db"/manifest_*.txt 2>/dev/null | sort | tail -n 1)"
  [[ -n "${newest}" ]] || fail "no backup sets found on the server"
  newest="$(basename "${newest}" .txt)"; newest="${newest#manifest_}"
  if [[ "${newest}" < "$(date -u -v-"${STALE_HOURS}"H +%Y%m%dT%H%M%SZ)" ]]; then
    notify "Newest server backup is ${newest}, older than ${STALE_HOURS}h — check lexilingo-backup.timer"
    log "WARNING: newest server backup ${newest} is older than ${STALE_HOURS}h"
  fi

  # After the dumps: the server prunes those, so they come first; a state problem still fails the run below.
  pull_server_state || fail "could not copy the server state (env, deploy state, edge vhost)"

  # Incremental; deleted-on-server files stay here on purpose.
  pull "${SSH_HOST}:${REMOTE_ROOT}/backend-service/data/media/" "${DEST}/files/media/" \
    || fail "could not copy uploaded media"
  # The kuzu runtime graph is derived and written while live; its lock and WAL files are not worth copying.
  pull --exclude='*.lock' --exclude='*.wal' "${SSH_HOST}:${REMOTE_ROOT}/ai-service/data/" "${DEST}/files/ai-service-data/" \
    || fail "could not copy ai-service/data"
  pull --exclude='media/' "${SSH_HOST}:${REMOTE_ROOT}/backend-service/data/" "${DEST}/files/backend-data/" \
    || fail "could not copy backend-service/data"

  prune_old_sets
  prune_state_history
  printf 'status=ok\ntime=%s\nnewest_set=%s\nnewly_verified=%s\n' \
    "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "${newest}" "${verified}" > "${DEST}/LAST_RUN"
  log "done: newest set ${newest}, ${verified} newly verified, $(du -sh "${DEST}" | cut -f1) total"
}

install_agent() {
  local bin="${HOME}/.local/bin/lexilingo-backup-pull" plist="${HOME}/Library/LaunchAgents/${LABEL}.plist"
  mkdir -p "$(dirname "${bin}")" "$(dirname "${plist}")" "${HOME}/Library/Logs"
  # A copy, not a link into the repo: switching branches must not change or remove the scheduled job.
  cp "$0" "${bin}" && chmod 755 "${bin}"
  cp "${SCRIPT_DIR}/lib-backup-common.sh" "$(dirname "${bin}")/"
  # Four pulls a day, 20 minutes after the server's :30 backup; each brings every hourly set since the last. launchd runs a missed slot on wake.
  cat > "${plist}" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>${LABEL}</string>
  <key>ProgramArguments</key><array><string>/bin/bash</string><string>${bin}</string></array>
  <key>EnvironmentVariables</key><dict><key>LEXILINGO_BACKUP_DEST</key><string>${DEST}</string></dict>
  <key>StartCalendarInterval</key>
  <array>
$(for h in 0 6 12 18; do
    local_h=$(( (h + $(date +%z | sed -E 's/^([+-])0?([0-9]+)[0-9]{2}$/\1\2/') + 24) % 24 ))  # UTC slot -> local hour
    printf '    <dict><key>Hour</key><integer>%d</integer><key>Minute</key><integer>50</integer></dict>\n' "${local_h}"
  done)
  </array>
  <key>RunAtLoad</key><true/>
  <key>StandardOutPath</key><string>${HOME}/Library/Logs/lexilingo-backup-pull.log</string>
  <key>StandardErrorPath</key><string>${HOME}/Library/Logs/lexilingo-backup-pull.log</string>
</dict>
</plist>
PLIST
  launchctl bootout "gui/$(id -u)/${LABEL}" 2>/dev/null || true
  launchctl bootstrap "gui/$(id -u)" "${plist}"
  log "installed ${LABEL}: ${bin}, schedule in ${plist}, log ~/Library/Logs/lexilingo-backup-pull.log"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  case "${1:-}" in
    --install) install_agent ;;
    "") run_pull ;;
    *) echo "usage: $0 [--install]" >&2; exit 2 ;;
  esac
fi
