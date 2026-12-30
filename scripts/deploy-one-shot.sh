#!/usr/bin/env bash
# -E: functions inherit the ERR trap below, and all the work happens in functions.
set -Eeuo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE_FILE="${PROJECT_ROOT}/docker-compose.yml"
ENV_FILE="${PROJECT_ROOT}/.env.production"
SECRET_ENV_FILE="${PROJECT_ROOT}/.env.production.secrets"
SMOKE_SCRIPT="${PROJECT_ROOT}/scripts/smoke-prod.sh"
DEPLOY_DIR="${PROJECT_ROOT}/.deploy"
STATE_DIR="${STATE_DIR:-/var/lib/lexilingo/auto-deploy}"
TAGS_FILE="${STATE_DIR}/image-tags.env"
LOCK_WAIT_SEC="${LOCK_WAIT_SEC:-600}"
# Same invocation as compose_img in auto-deploy.sh: registry images pinned by image-tags.env.
DOCKER_COMPOSE_CMD="sudo docker compose -f docker-compose.yml -f docker-compose.images.yml --env-file .env.production --env-file .env.production.secrets --env-file ${TAGS_FILE}"
# Only for the very first deploy on a box that has no image-tags.env; builds locally.
BOOTSTRAP_COMPOSE_CMD="sudo docker compose --env-file .env.production --env-file .env.production.secrets -f docker-compose.yml"

SKIP_GIT_PULL=false
SKIP_IMAGE_PULL=false
SKIP_SMOKE=false
DRY_RUN=false
BOOTSTRAP_LOCAL_BUILD=false

usage() {
  cat <<'EOF'
Usage: ./scripts/deploy-one-shot.sh [options]

Options:
  --skip-git-pull     Skip git fetch/pull step
  --skip-image-pull   Skip docker compose pull step
  --skip-smoke        Skip smoke test step
  --dry-run           Print commands but do not execute
  --bootstrap-local-build
                      First deploy only, when image-tags.env does not exist:
                      build on this host. Refused once image-tags.env exists.
  -h, --help          Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --skip-git-pull)
      SKIP_GIT_PULL=true
      shift
      ;;
    --skip-image-pull)
      SKIP_IMAGE_PULL=true
      shift
      ;;
    --skip-smoke)
      SKIP_SMOKE=true
      shift
      ;;
    --dry-run)
      DRY_RUN=true
      shift
      ;;
    --bootstrap-local-build)
      BOOTSTRAP_LOCAL_BUILD=true
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1"
      usage
      exit 1
      ;;
  esac
done

if [[ "${BOOTSTRAP_LOCAL_BUILD}" == true ]]; then
  DOCKER_COMPOSE_CMD="${BOOTSTRAP_COMPOSE_CMD}"
fi

mkdir -p "${DEPLOY_DIR}"

TIMESTAMP_UTC="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
TIMESTAMP_SAFE="$(date -u +%Y%m%dT%H%M%SZ)"
ROLLBACK_SIGNAL_FILE="${DEPLOY_DIR}/ROLLBACK_REQUIRED_${TIMESTAMP_SAFE}.txt"
ROLLBACK_FLAG_FILE="${DEPLOY_DIR}/ROLLBACK_REQUIRED"
LAST_SUCCESS_FILE="${DEPLOY_DIR}/LAST_SUCCESS"
TAGS_SNAPSHOT="${DEPLOY_DIR}/image-tags.env.pre-${TIMESTAMP_SAFE}"

cd "${PROJECT_ROOT}"

CURRENT_BRANCH="$(git rev-parse --abbrev-ref HEAD)"
PREV_COMMIT="$(git rev-parse --short HEAD)"

log() {
  printf '[deploy-one-shot] %s\n' "$1"
}

run() {
  if [[ "${DRY_RUN}" == true ]]; then
    printf '[dry-run] %s\n' "$*"
  else
    eval "$@"
  fi
}

write_rollback_signal() {
  local reason="$1"
  {
    echo "timestamp_utc=${TIMESTAMP_UTC}"
    echo "branch=${CURRENT_BRANCH}"
    echo "previous_commit=${PREV_COMMIT}"
    echo "current_commit=$(git rev-parse --short HEAD 2>/dev/null || echo unknown)"
    echo "reason=${reason}"
    echo ""
    echo "Rollback suggestion:"
    echo "  git checkout ${PREV_COMMIT}"
    if [[ -f "${TAGS_SNAPSHOT}" ]]; then
      echo "  cp ${TAGS_SNAPSHOT} ${TAGS_FILE}"
    fi
    echo "  ${DOCKER_COMPOSE_CMD} up -d --no-build --remove-orphans"
    echo "  ./scripts/smoke-prod.sh"
  } > "${ROLLBACK_SIGNAL_FILE}"

  cp "${ROLLBACK_SIGNAL_FILE}" "${ROLLBACK_FLAG_FILE}"
}

on_error() {
  local exit_code=$?
  local failed_cmd="${BASH_COMMAND}"
  # Inside $(...) the caller decides whether a failure matters.
  if (( BASH_SUBSHELL > 0 )); then return 0; fi

  log "Deployment failed at command: ${failed_cmd}"
  write_rollback_signal "command_failed:${failed_cmd} (exit_code=${exit_code})"

  log "Rollback signal created: ${ROLLBACK_SIGNAL_FILE}"
  log "Rollback flag updated: ${ROLLBACK_FLAG_FILE}"
  exit "${exit_code}"
}

trap on_error ERR

check_prerequisites() {
  [[ -f "${COMPOSE_FILE}" ]] || { echo "Missing ${COMPOSE_FILE}"; exit 1; }
  [[ -f "${ENV_FILE}" ]] || { echo "Missing ${ENV_FILE}"; exit 1; }
  [[ -f "${SECRET_ENV_FILE}" ]] || { echo "Missing ${SECRET_ENV_FILE}. Copy from .env.production.secrets.example and fill real values."; exit 1; }
  [[ -x "${SMOKE_SCRIPT}" ]] || { echo "Smoke script is not executable: ${SMOKE_SCRIPT}"; exit 1; }
  [[ -f "${PROJECT_ROOT}/docker-compose.images.yml" ]] || { echo "Missing ${PROJECT_ROOT}/docker-compose.images.yml"; exit 1; }
}

# Backend and ai-service run registry images pinned by image-tags.env. Without it compose would
# fall back to the build: sections, compiling ai-service on a 2-vCPU host for 15-30 min and
# replacing the tested GHCR images, so refuse instead.
check_image_tags() {
  if [[ "${BOOTSTRAP_LOCAL_BUILD}" == true ]]; then
    if [[ -s "${TAGS_FILE}" ]]; then
      echo "Refusing --bootstrap-local-build: ${TAGS_FILE} exists, so this host runs registry images."
      echo "A local build would replace them. Drop the flag."
      exit 1
    fi
    log "BOOTSTRAP: no ${TAGS_FILE}; building on this host"
    return 0
  fi
  if [[ ! -s "${TAGS_FILE}" ]]; then
    echo "Missing ${TAGS_FILE}: auto-deploy has not switched this host to registry images yet."
    echo "Not falling back to a build on the VPS. Run the first switch described in"
    echo "docs/operations/AUTO_DEPLOY.md, or pass --bootstrap-local-build if this is a fresh host."
    exit 1
  fi
}

# Share auto-deploy.sh's lock so the 2-minute timer cannot swap services mid-deploy.
acquire_deploy_lock() {
  if [[ "${DRY_RUN}" == true ]]; then
    return 0
  fi
  mkdir -p "${STATE_DIR}"
  exec 9>"${STATE_DIR}/lock"
  if ! flock -w "${LOCK_WAIT_SEC}" 9; then
    echo "Another deploy holds ${STATE_DIR}/lock (waited ${LOCK_WAIT_SEC}s). Try again later."
    exit 1
  fi
}

# Read-only: show what compose would create or recreate before anything moves.
preflight_plan() {
  log "Pre-flight: what compose would recreate"
  if ! ${DOCKER_COMPOSE_CMD} up -d --no-build --remove-orphans --dry-run 2>&1; then
    log "WARNING: pre-flight 'up --dry-run' failed (docker compose too old?); continuing"
  fi
}

# Both of these degrade silently when unset: ai-service calls backend directly
# over the Docker network and swallows the failure, so the only symptom is a
# feature quietly doing nothing. Warn at the start rather than after the build.
check_internal_channel_config() {
  local warned=false

  if ! grep -E "^ALLOWED_HOSTS=" "${ENV_FILE}" | grep -q "backend-service"; then
    echo "WARNING: ALLOWED_HOSTS in ${ENV_FILE} does not list 'backend-service'."
    echo "         TrustedHostMiddleware will answer 400 to every ai-service ->"
    echo "         backend call, disabling Lexi's learner card and AI audit ingest."
    warned=true
  fi

  local audit_secret
  audit_secret="$(grep -hE "^AI_AUDIT_INGEST_SECRET=" "${SECRET_ENV_FILE}" "${ENV_FILE}" 2>/dev/null | tail -n 1 | cut -d '=' -f 2-)"
  if [[ -z "${audit_secret}" ]]; then
    echo "WARNING: AI_AUDIT_INGEST_SECRET is unset. The audit ingest endpoint will"
    echo "         answer 403 and the admin AI Quality page will stay empty."
    echo "         Generate one with: openssl rand -hex 32"
    warned=true
  fi

  [[ "${warned}" == true ]] && echo ""
  return 0
}

check_required_secrets() {
  local required_vars=(
    POSTGRES_PASSWORD
    SECRET_KEY
    REDIS_PASSWORD
    MONGO_ROOT_USER
    MONGO_ROOT_PASSWORD
    MONGO_APP_USER
    MONGO_APP_PASSWORD
  )

  local missing=()
  for var_name in "${required_vars[@]}"; do
    local value
    value="$(grep -E "^${var_name}=" "${SECRET_ENV_FILE}" | tail -n 1 | cut -d '=' -f 2-)"
    if [[ -z "${value}" ]]; then
      missing+=("${var_name}")
    fi
  done

  if (( ${#missing[@]} > 0 )); then
    echo "Missing required secrets in ${SECRET_ENV_FILE}: ${missing[*]}"
    exit 1
  fi
}

snapshot_image_tags() {
  # The registry keeps every sha tag, so rolling back is putting the old tag file back.
  if [[ "${DRY_RUN}" == true ]]; then
    printf '[dry-run] cp %s %s\n' "${TAGS_FILE}" "${TAGS_SNAPSHOT}"
    return 0
  fi
  if [[ -s "${TAGS_FILE}" ]]; then
    cp "${TAGS_FILE}" "${TAGS_SNAPSHOT}"
    log "Saved ${TAGS_SNAPSHOT}"
  fi
}

# compose recreates both backend containers at once in a plain `up`. Change them one at a time first;
# the full `up` that follows then finds them already as they should be. The image tags are the ones
# auto-deploy already ran, so there is no migration to apply here.
roll_backend() {
  local first="backend-service-b" second="backend-service" defined
  # Not piped into grep: see has_replica in auto-deploy.sh.
  defined="$(${DOCKER_COMPOSE_CMD} config --services 2>/dev/null)" || return 0
  if ! grep -qx "${first}" <<<"${defined}"; then return 0; fi
  if [[ -z "$(${DOCKER_COMPOSE_CMD} ps -q "${second}" 2>/dev/null)" ]]; then return 0; fi
  log "Changing the backend containers one at a time"
  run "${DOCKER_COMPOSE_CMD} up -d --no-deps --no-build ${first}"
  if [[ "${DRY_RUN}" == false ]]; then
    wait_for_service "${first}" 300
    sleep "${UPSTREAM_SETTLE_SEC:-10}"
  fi
  run "${DOCKER_COMPOSE_CMD} up -d --no-deps --no-build ${second}"
  if [[ "${DRY_RUN}" == false ]]; then wait_for_service "${second}" 300; fi
}

# The template is rendered only when the container starts, and `up` does not see that a mounted file changed.
# A reload would then read new snippets with the old rendered file, and fail when they need each other.
refresh_gateway() {
  if ${DOCKER_COMPOSE_CMD} exec -T gateway sh -c \
    'cd /etc/nginx; [ templates/default.conf.template -nt conf.d/default.conf ] || [ render-http-only.sh -nt conf.d/default.conf ]'; then
    log "Gateway template changed: restarting the gateway to render it"
    run "${DOCKER_COMPOSE_CMD} restart gateway"
    wait_for_service "gateway" 180
  else
    log "Reloading gateway Nginx config to refresh upstream DNS resolutions..."
    run "${DOCKER_COMPOSE_CMD} exec -T gateway nginx -s reload"
  fi
}

bootstrap_up() {
  run "${BOOTSTRAP_COMPOSE_CMD} up -d --build --remove-orphans"
}

wait_for_service() {
  local service="$1"
  local timeout_sec="$2"
  local start_time
  start_time="$(date +%s)"

  while true; do
    local container_id
    container_id="$(${DOCKER_COMPOSE_CMD} ps -q "${service}" | head -n 1)"

    if [[ -n "${container_id}" ]]; then
      local running
      running="$(sudo docker inspect -f '{{.State.Running}}' "${container_id}")"

      if [[ "${running}" == "true" ]]; then
        local health
        health="$(sudo docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "${container_id}")"
        if [[ "${health}" == "healthy" || "${health}" == "none" ]]; then
          log "Service ${service} is ready (health=${health})"
          return 0
        fi
      fi
    fi

    local now
    now="$(date +%s)"
    if (( now - start_time >= timeout_sec )); then
      echo "Timeout waiting for service ${service}"
      ${DOCKER_COMPOSE_CMD} ps
      return 1
    fi

    sleep 3
  done
}

perform_git_pull() {
  run "git fetch origin"

  local upstream_ref
  if upstream_ref="$(git rev-parse --abbrev-ref --symbolic-full-name @{u} 2>/dev/null)"; then
    log "Using upstream ref: ${upstream_ref}"
    run "git pull --ff-only"
    return 0
  fi

  if git ls-remote --exit-code --heads origin "${CURRENT_BRANCH}" >/dev/null 2>&1; then
    log "No upstream configured, pulling origin/${CURRENT_BRANCH}"
    run "git pull --ff-only origin ${CURRENT_BRANCH}"
    return 0
  fi

  log "No remote tracking branch for '${CURRENT_BRANCH}', skipping git pull."
  log "Tip: set upstream with 'git branch --set-upstream-to origin/<branch> ${CURRENT_BRANCH}'"
}

main() {
  check_prerequisites
  check_required_secrets
  check_image_tags
  check_internal_channel_config
  acquire_deploy_lock

  log "Starting one-shot deployment at ${TIMESTAMP_UTC}"
  log "Branch: ${CURRENT_BRANCH}"
  log "Current commit: ${PREV_COMMIT}"

  if [[ "${SKIP_GIT_PULL}" == false ]]; then
    log "Step 1/4: Git pull"
    perform_git_pull
  else
    log "Step 1/4: Skipped git pull"
  fi

  if [[ "${SKIP_IMAGE_PULL}" == false ]]; then
    log "Step 2/4: Docker image pull"
    run "${DOCKER_COMPOSE_CMD} pull"
  else
    log "Step 2/4: Skipped docker image pull"
  fi

  log "Step 3/4: Docker up with orphan cleanup"
  if [[ "${BOOTSTRAP_LOCAL_BUILD}" == true ]]; then
    bootstrap_up
  else
    snapshot_image_tags
    preflight_plan
    roll_backend
    run "${DOCKER_COMPOSE_CMD} up -d --no-build --remove-orphans"
  fi

  if [[ "${DRY_RUN}" == false ]]; then
    wait_for_service "postgres" 180
    wait_for_service "mongodb" 180
    wait_for_service "redis" 180
    wait_for_service "ai-service" 300
    wait_for_service "backend-service" 300
    wait_for_service "gateway" 180

    refresh_gateway
    # After the gateway: a sick worker must not keep learners on a stale proxy config.
    wait_for_service "backend-reminder-worker" 300
    wait_for_service "backend-long-worker" 300
  fi

  if [[ "${SKIP_SMOKE}" == false ]]; then
    log "Step 4/4: Smoke test"
    run "./scripts/smoke-prod.sh"
  else
    log "Step 4/4: Skipped smoke test"
  fi

  if [[ "${DRY_RUN}" == false ]]; then
    {
      echo "timestamp_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
      echo "branch=${CURRENT_BRANCH}"
      echo "commit=$(git rev-parse --short HEAD)"
    } > "${LAST_SUCCESS_FILE}"
    rm -f "${ROLLBACK_FLAG_FILE}"
  fi

  log "Deployment completed successfully."
  if [[ "${DRY_RUN}" == false ]]; then
    log "Success marker: ${LAST_SUCCESS_FILE}"
  fi
}

main "$@"
