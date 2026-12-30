#!/usr/bin/env bash
# Builds LexiLingo on a fresh Ubuntu 24.04 box (a VPS or an LXD container) from the bundle that
# scripts/server-push.sh copied next to this file. Run as root:
#
#   bash /root/lexilingo-restore/server-setup.sh --rehearsal     try it while the old server still serves
#   bash /root/lexilingo-restore/server-setup.sh                 the real move (old server stopped)
#   bash /root/lexilingo-restore/server-setup.sh --only start    one step again
#
# Steps, in order, each safe to run again:
#   packages checkout config data units databases restore start enable
# --rehearsal starts no reminder worker (it would mail and push real learners twice) and enables no
# timer except the WARP proxy. Nothing here touches DNS or the edge proxy. Runbook: docs/operations/SERVER_MOVE.md
set -euo pipefail

BUNDLE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT=/opt/lexilingo        # compose names the volumes after this directory (lexilingo_*): keep it
REPO_URL="${REPO_URL:-https://github.com/InfinityZero3000/LexiLingo.git}"
BRANCH="${BRANCH:-dev}"
TAGS=/var/lib/lexilingo/auto-deploy/image-tags.env
STATE="${BUNDLE}/server-state"
# Units come with the bundle (from the Mac's checkout), so a unit newer than the deployed commit is not missed.
UNIT_DIR="${BUNDLE}/deploy/systemd"
STEPS=(packages checkout config data units databases restore start enable)
UNITS=(lexilingo-auto-deploy.service lexilingo-auto-deploy.timer lexilingo-backup.service lexilingo-backup.timer
  lexilingo-backup-verify.service lexilingo-backup-verify.timer lexilingo-backup-alert@.service
  lexilingo-capacity-watch.service lexilingo-capacity-watch.timer lexilingo-warp-proxy.service
  lexilingo-sentinel.service)
WEBHOOK_UNITS=(lexilingo-capacity-watch.service lexilingo-backup-alert@.service lexilingo-auto-deploy.service)
TIMERS=(lexilingo-backup.timer lexilingo-backup-verify.timer lexilingo-capacity-watch.timer lexilingo-auto-deploy.timer)
REHEARSAL=false; ONLY=""; SET=""; FORCE_RESTORE=false

usage() { sed -n 2,13p "$0" | sed 's/^# \{0,1\}//'; echo "Options: --rehearsal  --only <step,...>  --set <stamp>  --force-restore"; }
while [[ $# -gt 0 ]]; do
  case "$1" in
    --rehearsal) REHEARSAL=true; shift ;;
    --only) ONLY="$2"; shift 2 ;;
    --set) SET="$2"; shift 2 ;;                 # backup set stamp, default the newest in the bundle
    --force-restore) FORCE_RESTORE=true; shift ;; # overwrite a database that already has users
    -h|--help) usage; exit 0 ;;
    *) echo "unknown option: $1" >&2; usage; exit 2 ;;
  esac
done
[[ $EUID -eq 0 ]] || { echo "run as root" >&2; exit 1; }

log() { printf '\n[%s] == %s\n' "$(date '+%H:%M:%S')" "$*"; }
die() { echo "ERROR: $*" >&2; exit 1; }
compose() {
  (cd "${ROOT}" && docker compose -f docker-compose.yml -f docker-compose.images.yml \
    --env-file .env.production --env-file .env.production.secrets --env-file "${TAGS}" "$@")
}
# Registry downloads drop mid-layer now and then; a second try resumes from the layers already there.
pull_images() {
  local attempt
  for attempt in 1 2 3; do compose pull --quiet "$@" && return 0; echo "pull attempt ${attempt} failed; retrying"; sleep 15; done
  return 1
}
# An unset key is empty, not an error (grep exits 1 and set -e would stop the script).
env_value() { { grep -E "^$1=" "${ROOT}/.env.production" || true; } | tail -n 1 | cut -d= -f2-; }
secret() { grep -E "^$1=" "${ROOT}/.env.production.secrets" | tail -n 1 | cut -d= -f2-; }
wait_healthy() {
  local name="$1" limit="${2:-300}" waited=0 status
  while (( waited < limit )); do
    status="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "${name}" 2>/dev/null || true)"
    # A container with a healthcheck must say healthy; one without has only "running".
    [[ "${status}" == healthy || "${status}" == running ]] && return 0
    sleep 5; waited=$((waited + 5))
  done
  die "${name} not healthy after ${limit}s (last: ${status:-missing}); docker logs ${name}"
}

step_packages() {
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq
  apt-get install -y -qq docker.io docker-compose-v2 git rsync curl jq gzip python3 logrotate ca-certificates >/dev/null
  systemctl enable --now docker
  # Comes with fwupd; a container has no disks to manage, and it logs "Error statting" for the loop device all day.
  systemctl mask --now udisks2.service
  docker --version && docker compose version
}

step_checkout() {
  [[ -d "${ROOT}/.git" ]] || git clone --branch "${BRANCH}" "${REPO_URL}" "${ROOT}"
  git config --global --get-all safe.directory | grep -qx "${ROOT}" || git config --global --add safe.directory "${ROOT}"
  # Same commit as the old box, so compose and the pinned images agree; auto-deploy fast-forwards from there.
  local sha
  sha="$(cat "${STATE}/var-lib-lexilingo/auto-deploy/last_deployed" 2>/dev/null || true)"
  git -C "${ROOT}" fetch --quiet origin "${BRANCH}"
  if [[ -n "${sha}" ]] && git -C "${ROOT}" cat-file -e "${sha}^{commit}" 2>/dev/null; then
    git -C "${ROOT}" checkout --quiet -B "${BRANCH}" "${sha}"
  else
    echo "no last_deployed commit in the bundle; staying on origin/${BRANCH}"
    git -C "${ROOT}" checkout --quiet -B "${BRANCH}" "origin/${BRANCH}"
  fi
  git -C "${ROOT}" branch --quiet --set-upstream-to="origin/${BRANCH}"
  git -C "${ROOT}" log --oneline -1
}

step_config() {
  local f
  [[ -f "${STATE}/checkout/.env.production" && -f "${STATE}/checkout/.env.production.secrets" ]] \
    || die "the bundle has no .env.production / .env.production.secrets; run scripts/pull-backups-to-mac.sh, then server-push.sh"
  for f in .env.production .env.production.secrets backend-service/firebase-service-account.json backend-service/.env ai-service/.env; do
    [[ -f "${STATE}/checkout/${f}" ]] && install -D -m 600 "${STATE}/checkout/${f}" "${ROOT}/${f}"
  done
  [[ -d "${STATE}/checkout/.deploy" ]] && rsync -a "${STATE}/checkout/.deploy/" "${ROOT}/.deploy/"
  rsync -a "${STATE}/var-lib-lexilingo/" /var/lib/lexilingo/
  [[ -d "${STATE}/etc-lexilingo-alerts" ]] && rsync -a "${STATE}/etc-lexilingo-alerts/" /etc/lexilingo-alerts/
  [[ -f "${TAGS}" ]] || die "no ${TAGS} in the bundle: without it deploy-one-shot refuses (it never builds)"
  cat "${TAGS}"
  # Values that depend on where the box sits; the move may need them changed.
  grep -E '^(GATEWAY_TLS|GATEWAY_TRUSTED_PROXY|TRUSTED_PROXIES|NGINX_HTTP_PORT|NGINX_HTTPS_PORT|YOUTUBE_TRANSCRIPT_PROXY_URL)=' \
    "${ROOT}/.env.production" || true
  apply_ownership
}

step_data() {
  local v mount
  mkdir -p "${ROOT}/backend-service/data/media" "${ROOT}/ai-service/data"
  rsync -a "${BUNDLE}/files/media/" "${ROOT}/backend-service/data/media/"
  [[ -d "${BUNDLE}/files/backend-data" ]] && rsync -a "${BUNDLE}/files/backend-data/" "${ROOT}/backend-service/data/"
  rsync -a "${BUNDLE}/files/ai-service-data/" "${ROOT}/ai-service/data/"
  # Tracked files under ai-service/data come from the commit, not from the copy.
  git -C "${ROOT}" checkout -- ai-service/data
  for v in content_etl_data ai_models; do
    [[ -d "${STATE}/volumes/${v}" ]] || { echo "no ${v} in the bundle; the app downloads it again"; continue; }
    docker volume inspect "lexilingo_${v}" >/dev/null 2>&1 \
      || docker volume create --label com.docker.compose.project=lexilingo --label "com.docker.compose.volume=${v}" "lexilingo_${v}" >/dev/null
    mount="$(docker volume inspect -f '{{.Mountpoint}}' "lexilingo_${v}")"
    rsync -a "${STATE}/volumes/${v}/" "${mount}/"
  done
  apply_ownership
}

# The Mac copy loses owners; the old server's list puts them back (uid 1000 is the app user in the images).
apply_ownership() {
  [[ -f "${STATE}/ownership.txt" ]] || { echo "no ownership.txt; owners left as copied"; return 0; }
  python3 - "${STATE}/ownership.txt" <<'PY'
import os, sys
done = 0
for line in open(sys.argv[1], encoding="utf-8", errors="surrogateescape"):
    try:
        ids, mode, path = line.rstrip("\n").split(" ", 2)
        uid, gid = (int(x) for x in ids.split(":"))
        if os.path.lexists(path) and not os.path.islink(path):
            os.chown(path, uid, gid); os.chmod(path, int(mode, 8)); done += 1
    except (ValueError, OSError):
        continue
print(f"owner and mode restored on {done} paths")
PY
}

step_units() {
  local u
  [[ -d "${UNIT_DIR}" ]] || UNIT_DIR="${ROOT}/deploy/systemd"
  for u in "${UNITS[@]}"; do install -m 644 "${UNIT_DIR}/${u}" "/etc/systemd/system/${u}"; done
  # A unit whose EnvironmentFile is missing does not start, so no webhook file means no drop-in.
  for u in "${WEBHOOK_UNITS[@]}"; do
    if [[ -f /etc/lexilingo-alerts/capacity-watch.env ]]; then
      install -D -m 644 "${UNIT_DIR}/${u}.d/webhook.conf" "/etc/systemd/system/${u}.d/webhook.conf"
    else
      rm -f "/etc/systemd/system/${u}.d/webhook.conf"
    fi
  done
  # The gateway's bind-mounted logs; nothing else limits their size.
  install -m 644 -o root -g root "${ROOT}/deploy/logrotate/lexilingo-gateway" /etc/logrotate.d/lexilingo-gateway
  systemctl daemon-reload
  echo "installed ${#UNITS[@]} units; none enabled yet (step 'enable')"
}

step_databases() {
  pull_images postgres mongodb redis
  compose up -d --no-build postgres mongodb redis
  wait_healthy lexilingo-postgres 180; wait_healthy lexilingo-mongodb 180; wait_healthy lexilingo-redis 120
}

step_restore() {
  local set users db
  set="${SET:-$(ls -1 "${BUNDLE}/db"/manifest_*.txt 2>/dev/null | sort | tail -n 1 | sed -E 's/.*manifest_(.*)\.txt/\1/')}"
  [[ -n "${set}" && -f "${BUNDLE}/db/postgres_${set}.sql.gz" && -f "${BUNDLE}/db/mongodb_${set}.archive.gz" ]] \
    || die "no complete backup set ${set:-?} in ${BUNDLE}/db"
  users="$(compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "select count(*) from users"' 2>/dev/null || echo 0)"
  if [[ "${users}" =~ ^[0-9]+$ && "${users}" -gt 0 && "${FORCE_RESTORE}" != true ]]; then
    die "postgres already holds ${users} users; refusing to overwrite (pass --force-restore to replace them with set ${set})"
  fi
  echo "restoring set ${set}"
  # restore-prod.sh checks gzip, the manifest checksum and the dump header before it drops anything.
  (cd "${ROOT}" && ./scripts/restore-prod.sh --force \
    --postgres-backup "${BUNDLE}/db/postgres_${set}.sql.gz" --mongo-backup "${BUNDLE}/db/mongodb_${set}.archive.gz")
  # A dump of the app database carries no users: ai-service's login has to be made again.
  db="$(env_value MONGODB_DATABASE)"; db="${db:-lexilingo}"
  compose exec -T mongodb mongosh --quiet -u "$(secret MONGO_ROOT_USER)" -p "$(secret MONGO_ROOT_PASSWORD)" \
    --authenticationDatabase admin --eval "
    const d = db.getSiblingDB('${db}');
    if (!d.getUser('$(secret MONGO_APP_USER)')) {
      d.createUser({user: '$(secret MONGO_APP_USER)', pwd: '$(secret MONGO_APP_PASSWORD)', roles: [{role: 'readWrite', db: '${db}'}]});
      print('created mongo app user');
    } else { print('mongo app user exists'); }"
  echo "users restored: $(compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "select count(*) from users"')"
}

step_start() {
  if [[ "${REHEARSAL}" == true ]]; then
    # Everything but the workers: they send mail and pushes on their own.
    local services
    services="$(compose config --services | grep -vxE 'backend-(reminder|long)-worker' | tr '\n' ' ')"
    # shellcheck disable=SC2086
    pull_images ${services}
    # shellcheck disable=SC2086
    compose up -d --no-build ${services}
    wait_healthy lexilingo-backend-service 300; wait_healthy lexilingo-ai-service 600; wait_healthy lexilingo-gateway 180
  else
    (cd "${ROOT}" && ./scripts/deploy-one-shot.sh --skip-git-pull --skip-smoke)
  fi
  # Not copied from the old box: rebuild the pinned ETL snapshots (same refs and sha256 as the env pins).
  if ! docker run --rm -v lexilingo_content_etl_data:/d busybox test -d /d/active 2>/dev/null; then
    compose exec -T ai-service python -m api.services.content_etl.cli sync --sources cmudict,oewn --write \
      || echo "ETL sync failed; content jobs that need OEWN/CMUdict wait until it is run again"
  fi
  local port
  port="$(env_value NGINX_HTTP_PORT)"
  (cd "${ROOT}" && ./scripts/smoke-prod.sh "http://127.0.0.1:${port:-80}") || echo "smoke failed: read it above before switching DNS"
}

step_enable() {
  # Only YouTube captions depend on it; a missing or broken wireproxy must not stop the move.
  systemctl enable --now lexilingo-warp-proxy.service \
    || echo "WARP proxy did not start: captions fail until it does (docs/operations/YOUTUBE_CAPTIONS_PROXY.md)"
  if [[ "${REHEARSAL}" == true ]]; then
    echo "rehearsal: backup, verify, capacity-watch and auto-deploy timers and the sentinel left off"
    return 0
  fi
  systemctl enable --now "${TIMERS[@]}"
  # Restarts a container that stays unhealthy.
  systemctl enable --now lexilingo-sentinel.service
  systemctl list-timers --no-pager | grep lexilingo || true
}

run_step() { log "$1"; "step_$1"; }
if [[ -n "${ONLY}" ]]; then
  IFS=, read -r -a chosen <<< "${ONLY}"
  for s in "${chosen[@]}"; do [[ " ${STEPS[*]} " == *" ${s} "* ]] || die "unknown step ${s}"; run_step "${s}"; done
else
  for s in "${STEPS[@]}"; do run_step "${s}"; done
fi

cat <<EOF

Done$( [[ "${REHEARSAL}" == true ]] && echo " (rehearsal)" ). Still by hand, in docs/operations/SERVER_MOVE.md:
  - edge proxy: vhost and Cloudflare origin certificate are in ${STATE}/host/edge-vhost (needs the host, not this box)
  - DNS: point api.lexilingo.me at the new edge, then run scripts/smoke-prod.sh against it
  - VPS disk alert: install deploy/systemd/lexilingo-host-disk.{service,timer} on the VPS host, not in the container
    (commands in docs/operations/CAPACITY.md, "VPS disk reading")
  - fail2ban: apt-get install fail2ban, copy deploy/fail2ban/filter.d/* and jail.d/* to /etc/fail2ban/, then
    systemctl restart fail2ban. Where the edge proxy or Cloudflare is the peer, check the bans hit real client addresses
  - on the Mac: SSH_HOST / LXD_CONTAINER for scripts/pull-backups-to-mac.sh, then --install again
  - the old server: stop its timers and app containers so two boxes never run the reminder worker or auto-deploy
EOF
