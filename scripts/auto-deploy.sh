#!/usr/bin/env bash
# Pull-based deploy: once the newest CI run on $DEPLOY_BRANCH is green, run the images that run built.
# Nothing is compiled here. Run by lexilingo-auto-deploy.timer inside the prod container;
# design and incident history in docs/operations/AUTO_DEPLOY.md.
set -euo pipefail

REPO_SLUG="${REPO_SLUG:-InfinityZero3000/LexiLingo}"
REGISTRY="${REGISTRY:-ghcr.io/infinityzero3000/lexilingo}"
DEPLOY_BRANCH="${DEPLOY_BRANCH:-dev}"
CI_WORKFLOW="${CI_WORKFLOW:-ci.yml}"
PROJECT_ROOT="${PROJECT_ROOT:-/opt/lexilingo}"
STATE_DIR="${STATE_DIR:-/var/lib/lexilingo/auto-deploy}"
HEALTH_TIMEOUT_SEC="${HEALTH_TIMEOUT_SEC:-300}"
ALERT_WEBHOOK_URL="${ALERT_WEBHOOK_URL:-}"
DRY_RUN="${DRY_RUN:-false}"

BACKEND_SERVICES="backend-service backend-reminder-worker backend-long-worker"
APP_SERVICES="${BACKEND_SERVICES} ai-service"
CORE_CONTAINERS="lexilingo-gateway lexilingo-postgres lexilingo-mongodb lexilingo-redis lexilingo-backend-service lexilingo-reminder-worker lexilingo-ai-service"

# Two backend containers answer behind the same name, so one can be replaced while the other serves.
# The second is changed first: the first keeps its old image until the new one has proved healthy.
BACKEND_REPLICA="backend-service-b"
BACKEND_REPLICA_CONTAINER="lexilingo-backend-service-b"
# Added after the first deploys, so a commit we roll back to may not define them: "service container".
LATER_SERVICES="${BACKEND_REPLICA} ${BACKEND_REPLICA_CONTAINER}
backend-long-worker lexilingo-long-worker"

log() { printf '[auto-deploy] %s\n' "$*"; }

# Images from the registry, tags pinned by an image-tags.env file.
compose_img() {
  local tags="$1"; shift
  docker compose -f docker-compose.yml -f docker-compose.images.yml \
    --env-file .env.production --env-file .env.production.secrets --env-file "${tags}" "$@"
}

# The images built on this box before the registry existed; only used to undo the first switch.
compose_local() {
  docker compose -f docker-compose.yml --env-file .env.production --env-file .env.production.secrets "$@"
}

# stdin: GitHub "workflow runs" JSON. stdout: "green|pending|red <sha>" or "none".
# Only the newest run counts: an older green run must not ship while a newer one is red or running.
ci_verdict() {
  jq -r '
    (.workflow_runs // []) | sort_by(.created_at) | last
    | if . == null then "none"
      elif .status != "completed" then "pending \(.head_sha)"
      elif .conclusion == "success" then "green \(.head_sha)"
      else "red \(.head_sha)" end'
}

# $1: the deployed commit. GitHub now and then lists only runs from days ago; the newest of those does not
# descend from what is deployed, yet the branch, just fetched, still holds it. After a force-push it does not.
stale_answer() {
  git merge-base --is-ancestor "$1" "origin/${DEPLOY_BRANCH}"
}

# stdin: changed paths, one per line. stdout: compose services to move to the new images.
services_for_changes() {
  local backend=0 ai=0 path
  while IFS= read -r path; do
    case "${path}" in
      */tests/*|*.md) continue ;;
      backend-service/*) backend=1 ;;
      ai-service/*) ai=1 ;;
    esac
  done
  local out=""
  if [[ "${backend}" == 1 ]]; then out="${BACKEND_SERVICES}"; fi
  if [[ "${ai}" == 1 ]]; then out="${out:+${out} }ai-service"; fi
  printf '%s\n' "${out}"
}

# Changes a new image does not carry; a human rolls them out with deploy-one-shot.sh.
infra_changed() {
  grep -qE '^(docker-compose[^/]*\.yml|gateway/|\.env\.production)' && return 0
  return 1
}

# stdin: changed paths. True when the new image will change the database schema as it starts.
adds_migration() {
  grep -q '^backend-service/alembic/versions/.*\.py$'
}

# A migration is the one part of a deploy that putting the old image back does not undo.
backup_before_migration() {
  MIN_KEEP_SETS="${MIN_KEEP_SETS:-28}" bash scripts/backup-prod.sh
}

# stdin: the current image-tags.env (empty on the first switch). stdout: the same file with the
# services being deployed moved to sha-<sha>. Untouched services keep their tag, so a backend-only
# commit never restarts ai-service (a cold start rebuilds its embedding index).
next_tags() {
  local services=" $1 " sha="$2" backend="" ai="" line
  while IFS= read -r line; do
    case "${line}" in
      BACKEND_TAG=*) backend="${line#BACKEND_TAG=}" ;;
      AI_TAG=*) ai="${line#AI_TAG=}" ;;
    esac
  done
  if [[ "${services}" == *" backend-service "* ]]; then backend="sha-${sha}"; fi
  if [[ "${services}" == *" ai-service "* ]]; then ai="sha-${sha}"; fi
  printf 'BACKEND_TAG=%s\nAI_TAG=%s\n' "${backend}" "${ai}"
}

refs_from_tags() {
  local file="$1" line refs=""
  [[ -f "${file}" ]] || return 0
  while IFS= read -r line; do
    case "${line}" in
      BACKEND_TAG=?*) refs="${refs} ${REGISTRY}/backend:${line#BACKEND_TAG=}" ;;
      AI_TAG=?*) refs="${refs} ${REGISTRY}/ai-service:${line#AI_TAG=}" ;;
    esac
  done < "${file}"
  printf '%s\n' "${refs# }"
}

# stdin: "repo:tag" of local registry images. $1: refs to keep. stdout: refs safe to delete.
stale_images() {
  local keep=" $1 " ref
  while IFS= read -r ref; do
    [[ -z "${ref}" ]] && continue
    [[ "${keep}" == *" ${ref} "* ]] || printf '%s\n' "${ref}"
  done
}

alert() {
  local key="$1" message="$2"
  log "ALERT: ${message}"
  logger -p user.crit -t lexilingo-auto-deploy "${message}" 2>/dev/null || true
  # The same condition on every 2-minute tick would flood the webhook; announce each distinct key once.
  if [[ -f "${STATE_DIR}/alerted_key" && "$(cat "${STATE_DIR}/alerted_key")" == "${key}" ]]; then
    return 0
  fi
  printf '%s' "${key}" > "${STATE_DIR}/alerted_key"
  printf 'timestamp_utc=%s\nmessage=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "${message}" > "${STATE_DIR}/LAST_ALERT"
  if [[ -n "${ALERT_WEBHOOK_URL}" ]]; then
    curl -sS -m 15 -X POST -H 'Content-Type: application/json' \
      -d "{\"text\":\"LexiLingo auto-deploy: ${message}\"}" "${ALERT_WEBHOOK_URL}" >/dev/null 2>&1 || true
  fi
}

fetch_ci_runs() {
  local url="https://api.github.com/repos/${REPO_SLUG}/actions/workflows/${CI_WORKFLOW}/runs?branch=${DEPLOY_BRANCH}&event=push&per_page=5"
  local body="${STATE_DIR}/ci_runs.json" etag="${STATE_DIR}/ci_runs.etag" hdr code
  local -a extra=()
  if [[ -n "${GITHUB_TOKEN:-}" ]]; then extra+=(-H "Authorization: Bearer ${GITHUB_TOKEN}"); fi
  # A 304 does not count against the unauthenticated 60 requests/hour limit, which a 2-minute poll would otherwise eat.
  if [[ -s "${etag}" && -s "${body}" ]]; then extra+=(-H "If-None-Match: $(cat "${etag}")"); fi
  hdr="$(mktemp)"
  code="$(curl -sS -m 20 -o "${body}.new" -D "${hdr}" -w '%{http_code}' \
    -H 'Accept: application/vnd.github+json' "${extra[@]}" "${url}" 2>/dev/null)" || code=000
  case "${code}" in
    200) mv "${body}.new" "${body}"; grep -i '^etag:' "${hdr}" | tr -d '\r' | cut -d' ' -f2- > "${etag}" || true ;;
    304) rm -f "${body}.new" ;;
    *) rm -f "${body}.new" "${hdr}"; log "GitHub API answered ${code}; will retry next tick"; return 1 ;;
  esac
  rm -f "${hdr}"
  cat "${body}"
}

preflight() {
  local services="$1" need_gb=3 free_gb down
  # Pulling ai-service downloads ~1.5 GB and unpacks ~4 GB next to the running image.
  if [[ " ${services} " == *" ai-service "* ]]; then need_gb=8; fi
  # btrfs needs room for metadata: at 97% even `docker rmi` failed with ENOSPC (2026-11-13).
  free_gb="$(df --output=avail -BG / | tail -n 1 | tr -dc '0-9')"
  if (( free_gb < need_gb )); then
    alert "disk:${free_gb}" "only ${free_gb}GB free on / (need ${need_gb}GB for ${services}); not deploying"
    return 1
  fi
  down="$(docker ps -a --filter status=exited --filter status=created --filter status=dead --format '{{.Names}}' | grep '^lexilingo-' | still_defined || true)"
  if [[ -n "${down}" ]]; then
    alert "down:${down}" "containers not running before deploy: ${down}; fix them first"
    return 1
  fi
  return 0
}

probe_tcp() {
  docker exec -i lexilingo-backend-service python - "$1" <<'PY'
import socket, sys
host, port = sys.argv[1].split(":")
s = socket.socket(); s.settimeout(5)
s.connect((host, int(port)))
PY
}

wait_healthy() {
  local name="$1" deadline=$(( $(date +%s) + HEALTH_TIMEOUT_SEC )) state
  while (( $(date +%s) < deadline )); do
    state="$(docker inspect -f '{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "${name}" 2>/dev/null || echo missing)"
    if [[ "${state}" == "running healthy" ]]; then return 0; fi
    sleep 5
  done
  log "${name} not healthy after ${HEALTH_TIMEOUT_SEC}s (${state})"
  return 1
}

# Read whole, then searched: `grep -q` in the pipe closes it at the match, compose dies of SIGPIPE and pipefail
# calls that "no replica", now and then. On 2026-12-27 it left the second container on the old image.
# A list that cannot be read answers yes: a "no" would skip the service in the swap and the checks, and make
# a rollback stop its healthy container; after a wrong "yes" the next `up` or check fails and is reported.
has_service() {
  local names
  names="$(compose_img "$1" config --services 2>/dev/null)" || return 0
  grep -qx "$2" <<<"${names}"
}
has_replica() { has_service "$1" "${BACKEND_REPLICA}"; }

# $1: tags file. stdout: services the compose file defines whose container was never created here, as after
# the deploy that introduced them. verify_stack expects them, so whatever is deployed next creates them.
missing_services() {
  local svc container
  while read -r svc container; do
    if has_service "$1" "${svc}" && ! docker inspect "${container}" >/dev/null 2>&1 </dev/null; then printf '%s ' "${svc}"; fi
  done <<<"${LATER_SERVICES}"
}

# stdin: stopped containers. stdout: those the compose file still defines; a rollback leaves the others behind.
still_defined() {
  local name svc
  while read -r name; do
    svc="$(sed -n "s/^\([^ ]*\) ${name}\$/\1/p" <<<"${LATER_SERVICES}")"
    if [[ -n "${svc}" ]] && ! has_service "${STATE_DIR}/image-tags.env" "${svc}"; then continue; fi
    printf '%s ' "${name}"
  done
}

# $1: tags file. $2: services. stdout: those the compose file defines; naming another fails the whole `up`.
defined_services() {
  local svc out=""
  for svc in $2; do
    if grep -q "^${svc} " <<<"${LATER_SERVICES}" && ! has_service "$1" "${svc}"; then continue; fi
    out="${out:+${out} }${svc}"
  done
  printf '%s\n' "${out}"
}

# Runs once, before any serving container changes, so two starting containers never migrate together.
# The old code keeps serving on the new schema: migrations are expand-only.
migrate_schema() {
  compose_img "$1" run --rm --no-deps -T -e MIGRATE_MODE=only backend-service
}

# --no-deps: only these services restart, the databases are never touched. --no-build: never compile here.
# $1: tags file. $2: services.
swap_services() {
  local tags="$1" services svc rest=""
  services="$(defined_services "$1" "$2")"
  for svc in $(missing_services "$1"); do
    if [[ " ${services} " != *" ${svc} "* && "${svc}" != "${BACKEND_REPLICA}" ]]; then services="${services} ${svc}"; fi
  done
  if [[ " ${services} " != *" backend-service "* ]] || ! has_replica "${tags}"; then
    # shellcheck disable=SC2086
    compose_img "${tags}" up -d --no-deps --no-build ${services}
    return
  fi
  compose_img "${tags}" up -d --no-deps --no-build "${BACKEND_REPLICA}" || return 1
  wait_healthy "${BACKEND_REPLICA_CONTAINER}" || return 1
  # nginx re-reads the container addresses every 5 s; let it see the new one before the other goes.
  sleep "${UPSTREAM_SETTLE_SEC:-10}"
  compose_img "${tags}" up -d --no-deps --no-build backend-service || return 1
  wait_healthy lexilingo-backend-service || return 1
  for svc in ${services}; do
    if [[ "${svc}" != backend-service ]]; then rest="${rest} ${svc}"; fi
  done
  # shellcheck disable=SC2086
  if [[ -n "${rest}" ]]; then compose_img "${tags}" up -d --no-deps --no-build ${rest}; fi
}

# $1: tags file. stdout: the containers that must be healthy.
expected_containers() {
  local svc container
  printf '%s' "${CORE_CONTAINERS}"
  while read -r svc container; do
    if has_service "$1" "${svc}"; then printf ' %s' "${container}"; fi
  done <<<"${LATER_SERVICES}"
}

# Every core container, not just the swapped ones: on 2026-11-13 a swap of three services left
# postgres without a network and mongodb dead, and only a probe from backend showed it.
verify_stack() {
  local name nets target attempt
  for name in $(expected_containers "$1"); do
    wait_healthy "${name}" || return 1
    nets="$(docker inspect -f '{{len .NetworkSettings.Networks}}' "${name}")"
    if (( nets < 1 )); then log "${name} has no network attached"; return 1; fi
  done
  for target in postgres:5432 mongodb:27017 redis:6379; do
    probe_tcp "${target}" || { log "backend-service cannot reach ${target}"; return 1; }
  done
  for attempt in 1 2; do
    if ./scripts/smoke-prod.sh >/dev/null 2>&1; then return 0; fi
    sleep 15
  done
  log "smoke test failed"
  return 1
}

# Healthy once is not enough: a process can die just after the first good check (beat, 2026-12-22).
# Looks again after a while, at the probe results and not only the status, which turns three failures later.
verify_settled() {
  local name state deadline
  sleep "${SETTLE_SEC:-150}"
  for name in $(expected_containers "$1"); do
    deadline=$(( $(date +%s) + ${SETTLE_RETRY_SEC:-90} ))
    while true; do
      state="$(docker inspect -f '{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}} {{.State.Health.FailingStreak}}{{else}}none{{end}}' "${name}" 2>/dev/null || echo missing)"
      if [[ "${state}" == "running healthy 0" ]]; then break; fi
      if (( $(date +%s) >= deadline )); then log "${name} did not stay healthy (${state})"; return 1; fi
      sleep "${SETTLE_POLL_SEC:-10}"
    done
  done
}

prune_images() {
  local keep repo
  keep="$(refs_from_tags "${STATE_DIR}/image-tags.env") $(refs_from_tags "${STATE_DIR}/image-tags.env.prev")"
  for repo in "${REGISTRY}/backend" "${REGISTRY}/ai-service"; do
    docker images --format '{{.Repository}}:{{.Tag}}' "${repo}" | stale_images "${keep}" | xargs -r docker rmi >/dev/null 2>&1 || true
  done
  # Untagged layers only; an image a container uses is never removed.
  docker image prune -f >/dev/null 2>&1 || true
}

# Returns 0 deployed, 1 failed verification (rolled back), 2 could not pull or back up (nothing touched),
# 3 the migration failed (serving containers untouched; retrying the same commit would fail again).
deploy() {
  local sha="$1" services="$2" last="$3" migrates="$4" tags="${STATE_DIR}/image-tags.env" new="${STATE_DIR}/image-tags.env.next" first=false svc container
  [[ -s "${tags}" ]] || first=true
  next_tags "${services}" "${sha}" < <(cat "${tags}" 2>/dev/null || true) > "${new}"

  # Pull before touching anything: a failed download leaves the running containers as they were.
  # shellcheck disable=SC2046
  if ! compose_img "${new}" pull $(defined_services "${new}" "${services}"); then
    rm -f "${new}"
    alert "pull:${sha}" "could not pull images for ${sha} (${services}); nothing was changed"
    return 2
  fi
  if [[ "${migrates}" == true ]] && ! backup_before_migration; then
    rm -f "${new}"
    alert "backup:${sha}" "backup before the migration in ${sha} failed; nothing was changed"
    return 2
  fi
  if [[ "${migrates}" == true ]] && has_replica "${new}" && ! migrate_schema "${new}"; then
    rm -f "${new}"
    alert "migrate:${sha}" "the migration in ${sha} failed; no serving container was changed"
    return 3
  fi

  if swap_services "${new}" "${services}" && verify_stack "${new}" && verify_settled "${new}"; then
    if [[ "${first}" == false ]]; then cp "${tags}" "${tags}.prev"; fi
    mv "${new}" "${tags}"
    prune_images
    return 0
  fi

  log "verification failed for ${sha}; rolling back ${services}"
  rm -f "${new}"
  # Config files (gateway, ai-service/data) go back with the images; --keep refuses rather than lose local edits.
  git reset --keep "${last}" || log "could not reset the checkout to ${last}; config stays at ${sha}"
  # shellcheck disable=SC2086
  if [[ "${first}" == true ]]; then
    compose_local up -d --no-deps --no-build ${services}
  else
    # The commit going back may predate a container; it must not stay behind on the bad image.
    while read -r svc container; do
      if ! has_service "${tags}" "${svc}" && docker inspect "${container}" >/dev/null 2>&1; then
        docker stop "${container}" >/dev/null </dev/null || true
      fi
    done <<<"${LATER_SERVICES}"
    swap_services "${tags}" "${services}" || true
  fi
  if verify_stack "${tags}"; then
    alert "rolled-back:${sha}" "deploy of ${sha} failed verification; rolled back and the stack is healthy"
  else
    alert "rollback-failed:${sha}" "deploy of ${sha} failed AND the rollback is not healthy; needs a human now"
  fi
  return 1
}

main() {
  mkdir -p "${STATE_DIR}"
  exec 9>"${STATE_DIR}/lock"
  flock -n 9 || { log "another run holds the lock"; exit 0; }
  cd "${PROJECT_ROOT}"

  local runs verdict sha last changed services first=false migrates=false
  runs="$(fetch_ci_runs)" || exit 0
  verdict="$(ci_verdict <<<"${runs}")"
  case "${verdict}" in
    none*|pending*) log "CI not finished (${verdict}); waiting"; exit 0 ;;
    red*) log "CI is red for ${verdict#red }; not deploying"; exit 0 ;;
  esac
  sha="${verdict#green }"

  [[ -s "${STATE_DIR}/image-tags.env" ]] || first=true
  last="$(cat "${STATE_DIR}/last_deployed" 2>/dev/null || git rev-parse HEAD)"
  if [[ "${sha}" == "${last}" && "${first}" == false ]]; then exit 0; fi
  if [[ -f "${STATE_DIR}/failed_sha" && "$(cat "${STATE_DIR}/failed_sha")" == "${sha}" ]]; then
    log "${sha} already failed once; waiting for a newer green commit"
    exit 0
  fi

  git fetch origin "${DEPLOY_BRANCH}" --quiet
  git cat-file -e "${sha}^{commit}" 2>/dev/null || { log "${sha} not on origin/${DEPLOY_BRANCH}"; exit 0; }
  if ! git merge-base --is-ancestor "${last}" "${sha}"; then
    if stale_answer "${last}"; then
      log "GitHub answered with an old list of CI runs (${sha}); waiting for the next one"
      exit 0
    fi
    alert "not-ff:${sha}" "${sha} does not descend from the deployed ${last} (force-push?); deploy by hand"
    exit 1
  fi

  changed="$(git diff --name-only "${last}" "${sha}")"
  if [[ "${first}" == true ]]; then
    services="${APP_SERVICES}"   # first switch from locally built images: move everything once
  else
    services="$(services_for_changes <<<"${changed}")"
  fi
  if adds_migration <<<"${changed}"; then migrates=true; fi
  if infra_changed <<<"${changed}"; then
    log "NOTE: compose/gateway/env files changed; images do not carry them, roll them out with deploy-one-shot.sh"
  fi

  if [[ "${DRY_RUN}" == true ]]; then
    log "dry run: would deploy ${sha} (first switch: ${first}) services: ${services:-none}, backup first: ${migrates}"
    next_tags "${services}" "${sha}" < <(cat "${STATE_DIR}/image-tags.env" 2>/dev/null || true) | sed 's/^/[auto-deploy]   /'
    exit 0
  fi

  if [[ -n "${services}" ]]; then preflight "${services}" || exit 1; fi

  if [[ "$(git rev-parse HEAD)" != "${sha}" ]]; then
    # The checkout is config and data mounts only (gateway templates, ai-service/data); local edits are kept.
    git merge --ff-only --quiet "${sha}" || { alert "merge:${sha}" "cannot fast-forward the checkout to ${sha}; local changes conflict"; exit 1; }
  fi

  if [[ -z "${services}" ]]; then
    log "${sha}: no backend or ai-service change, checkout updated only"
    printf '%s' "${sha}" > "${STATE_DIR}/last_deployed"
    exit 0
  fi

  log "deploying ${sha}: ${services}"
  local rc=0
  deploy "${sha}" "${services}" "${last}" "${migrates}" || rc=$?
  case "${rc}" in
    0)
      printf '%s' "${sha}" > "${STATE_DIR}/last_deployed"
      rm -f "${STATE_DIR}/failed_sha" "${STATE_DIR}/alerted_key"
      log "deployed ${sha}"
      exit 0 ;;
    2) exit 1 ;;   # pull or backup failed: retry on the next tick, nothing to roll back
    *) printf '%s' "${sha}" > "${STATE_DIR}/failed_sha"; exit 1 ;;
  esac
}

# The braces make bash parse the whole call before running it, so a git pull that rewrites this file mid-run is harmless.
if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  { main "$@"; exit $?; }
fi
