#!/usr/bin/env bash
# Checks the two decisions auto-deploy.sh makes before it touches production:
# "is CI green for the newest commit" and "which services does this diff rebuild".
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../auto-deploy.sh
source "${HERE}/../auto-deploy.sh"

fail=0
expect() {
  local name="$1" want="$2" got="$3"
  if [[ "${want}" == "${got}" ]]; then
    printf 'ok   %s\n' "${name}"
  else
    printf 'FAIL %s\n     want: %s\n     got:  %s\n' "${name}" "${want}" "${got}"
    fail=1
  fi
}

run_json() { printf '%s' "$1" | ci_verdict; }

expect "no runs" "none" "$(run_json '{"workflow_runs":[]}')"
expect "missing key" "none" "$(run_json '{}')"
expect "newest green" "green bbb" "$(run_json '{"workflow_runs":[
  {"created_at":"2026-11-13T10:00:00Z","status":"completed","conclusion":"success","head_sha":"aaa"},
  {"created_at":"2026-11-13T11:00:00Z","status":"completed","conclusion":"success","head_sha":"bbb"}]}')"
# An older green run must not ship while a newer one is still running or has failed.
expect "older green, newer running" "pending ccc" "$(run_json '{"workflow_runs":[
  {"created_at":"2026-11-13T10:00:00Z","status":"completed","conclusion":"success","head_sha":"aaa"},
  {"created_at":"2026-11-13T12:00:00Z","status":"in_progress","conclusion":null,"head_sha":"ccc"}]}')"
expect "older green, newer red" "red ddd" "$(run_json '{"workflow_runs":[
  {"created_at":"2026-11-13T10:00:00Z","status":"completed","conclusion":"success","head_sha":"aaa"},
  {"created_at":"2026-11-13T12:00:00Z","status":"completed","conclusion":"failure","head_sha":"ddd"}]}')"
expect "cancelled counts as red" "red eee" "$(run_json '{"workflow_runs":[
  {"created_at":"2026-11-13T12:00:00Z","status":"completed","conclusion":"cancelled","head_sha":"eee"}]}')"

expect "backend change" "backend-service backend-reminder-worker backend-long-worker" \
  "$(printf 'backend-service/app/main.py\n' | services_for_changes)"
expect "ai change" "ai-service" "$(printf 'ai-service/api/main.py\n' | services_for_changes)"
expect "both" "backend-service backend-reminder-worker backend-long-worker ai-service" \
  "$(printf 'ai-service/x.py\nbackend-service/requirements.txt\n' | services_for_changes)"
expect "flutter and admin only" "" "$(printf 'flutter-app/lib/a.dart\nadmin-service/src/b.tsx\n' | services_for_changes)"
expect "tests and docs do not rebuild" "" \
  "$(printf 'backend-service/tests/test_x.py\nai-service/README.md\nai-service/tests/y.py\n' | services_for_changes)"
expect "empty diff" "" "$(printf '' | services_for_changes)"

infra() { if infra_changed <<<"$1"; then echo yes; else echo no; fi; }
expect "compose change is flagged" "yes" "$(infra 'docker-compose.yml')"
expect "compose override change is flagged" "yes" "$(infra 'docker-compose.images.yml')"
expect "gateway change is flagged" "yes" "$(infra $'backend-service/a.py\ngateway/nginx/templates/default.conf.template')"
expect "app change is not" "no" "$(infra 'backend-service/a.py')"

migrates() { if adds_migration <<<"$1"; then echo yes; else echo no; fi; }
expect "new revision needs a backup" "yes" "$(migrates $'docs/a.md\nbackend-service/alembic/versions/abc_add_x.py')"
expect "app change needs none" "no" "$(migrates $'backend-service/app/main.py\nbackend-service/alembic/env.py')"

# deploy() with every outside effect stubbed: what runs, and in which order.
deploy_trace() {
  (
    STATE_DIR="$(mktemp -d)"; BACKUP_RC="$2"; SETTLED_RC="${3:-0}"
    printf 'BACKEND_TAG=sha-old\nAI_TAG=sha-old\n' > "${STATE_DIR}/image-tags.env"
    compose_img() { shift; echo "$1"; }
    backup_before_migration() { echo backup; return "${BACKUP_RC}"; }
    verify_stack() { echo verify; }
    verify_settled() { echo settled; return "${SETTLED_RC}"; }
    git() { :; }
    prune_images() { :; }
    alert() { echo "alert ${1%%:*}"; }
    rc=0; deploy new "backend-service" old "$1" || rc=$?
    echo "rc=${rc} $(head -n1 "${STATE_DIR}/image-tags.env")"
  ) | tr '\n' ' '
}
expect "no migration, no backup" "pull up verify settled rc=0 BACKEND_TAG=sha-new " "$(deploy_trace false 0)"
expect "backup comes before the swap" "pull backup up verify settled rc=0 BACKEND_TAG=sha-new " "$(deploy_trace true 0)"
expect "a container that dies after the checks rolls back" \
  "pull up verify settled [auto-deploy] verification failed for new; rolling back backend-service up verify alert rolled-back rc=1 BACKEND_TAG=sha-old " \
  "$(deploy_trace false 0 1)"
expect "failed backup changes nothing" "pull backup alert backup rc=2 BACKEND_TAG=sha-old " "$(deploy_trace true 1)"

# The second look: one container's state after the wait, and whether the deploy stands.
settled() {
  (
    CORE_CONTAINERS="lexilingo-reminder-worker"; SETTLE_SEC=0; SETTLE_RETRY_SEC=0; SETTLE_POLL_SEC=0
    has_replica() { return 1; }
    docker() { echo "${STATE}"; }
    STATE="$1"
    if verify_settled tags >/dev/null; then echo stands; else echo "rolls back"; fi
  )
}
expect "still healthy after the wait" "stands" "$(settled "running healthy 0")"
expect "healthy but its last probes fail" "rolls back" "$(settled "running healthy 2")"
expect "unhealthy after the wait" "rolls back" "$(settled "running unhealthy 5")"
expect "exited after the wait" "rolls back" "$(settled "exited unhealthy 1")"

ALL="backend-service backend-reminder-worker ai-service"
expect "first switch pins both images" $'BACKEND_TAG=sha-s1\nAI_TAG=sha-s1' "$(next_tags "${ALL}" s1 </dev/null)"
# A backend-only commit must not move ai-service: its cold start rebuilds the embedding index.
expect "backend-only keeps ai tag" $'BACKEND_TAG=sha-s2\nAI_TAG=sha-s1' \
  "$(printf 'BACKEND_TAG=sha-s1\nAI_TAG=sha-s1\n' | next_tags "backend-service backend-reminder-worker" s2)"
expect "ai-only keeps backend tag" $'BACKEND_TAG=sha-s1\nAI_TAG=sha-s3' \
  "$(printf 'BACKEND_TAG=sha-s1\nAI_TAG=sha-s1\n' | next_tags "ai-service" s3)"

R="${REGISTRY}"
expect "prune keeps current and previous" "${R}/backend:sha-old" \
  "$(printf '%s\n' "${R}/backend:sha-new" "${R}/backend:sha-prev" "${R}/backend:sha-old" | stale_images "${R}/backend:sha-new ${R}/backend:sha-prev")"
expect "prune with nothing stale" "" "$(printf '%s\n' "${R}/ai-service:sha-a" | stale_images "${R}/ai-service:sha-a")"

tags_file="$(mktemp)"; printf 'BACKEND_TAG=sha-b\nAI_TAG=sha-a\n' > "${tags_file}"
expect "refs from tags file" "${R}/backend:sha-b ${R}/ai-service:sha-a" "$(refs_from_tags "${tags_file}")"
rm -f "${tags_file}"
expect "refs from missing file" "" "$(refs_from_tags /nonexistent/image-tags.env)"

# The rolling swap: the second container first, and the first only after the second is healthy.
swap() {  # $1: services in the compose file, $2: container that never gets healthy, rest: services to swap
  local defined="$1" sick="$2"; shift 2
  (
    compose_img() {
      shift
      if [[ "$1" == config ]]; then tr ' ' '\n' <<<"${defined}"; return; fi
      shift 4; printf 'up:%s ' "$*"
    }
    docker() { [[ "$*" != *"${MISSING:-nothing}"* ]]; }
    wait_healthy() { printf 'wait:%s ' "$1"; [[ "$1" != "${sick}" ]]; }
    UPSTREAM_SETTLE_SEC=0
    if swap_services tags "$*"; then printf 'ok'; else printf 'failed'; fi
  )
}
# compose writes on after the match; a pipe closed early must not read as "no replica".
long_services() {
  (
    compose_img() { printf 'backend-service-b\n'; seq 1 200000; }
    if has_replica tags; then echo found; else echo missed; fi
  )
}
expect "the replica is found in a long service list" "found" "$(long_services)"

# An unreadable list is not "no such service": the checks would skip it and a rollback would stop it.
unreadable() { ( compose_img() { return 1; }; docker() { :; }; CORE_CONTAINERS=core; "$@" ) }
expect "an unreadable list still expects every container" "core lexilingo-backend-service-b lexilingo-long-worker" \
  "$(unreadable expected_containers tags)"
expect "an unreadable list drops no service from the swap" "backend-service backend-long-worker" \
  "$(unreadable defined_services tags "backend-service backend-long-worker")"
rollback_unreadable() {
  (
    STATE_DIR="$(mktemp -d)"
    printf 'BACKEND_TAG=sha-old\nAI_TAG=sha-old\n' > "${STATE_DIR}/image-tags.env"
    compose_img() { [[ "$2" != config ]]; }
    docker() { echo "docker $1" >> "${STATE_DIR}/calls"; }
    wait_healthy() { :; }
    verify_stack() { :; }
    verify_settled() { return 1; }
    git() { :; }
    alert() { :; }
    UPSTREAM_SETTLE_SEC=0
    deploy new "backend-service" old false >/dev/null || true
    grep -c 'docker stop' "${STATE_DIR}/calls" || true
  )
}
expect "a rollback with an unreadable list stops nothing" "0" "$(rollback_unreadable)"

B=lexilingo-backend-service
expect "one container: one plain up" "up:backend-service backend-reminder-worker ok" \
  "$(swap "backend-service ai-service" "" backend-service backend-reminder-worker)"
expect "two containers: one at a time" \
  "up:backend-service-b wait:${B}-b up:backend-service wait:${B} up:backend-reminder-worker ai-service ok" \
  "$(swap "backend-service backend-service-b" "" backend-service backend-reminder-worker ai-service)"
expect "a sick second container leaves the first alone" "up:backend-service-b wait:${B}-b failed" \
  "$(swap "backend-service backend-service-b" "${B}-b" backend-service backend-reminder-worker)"
expect "the long worker moves with the backend" "up:backend-service backend-reminder-worker backend-long-worker ok" \
  "$(swap "backend-service backend-reminder-worker backend-long-worker" "" backend-service backend-reminder-worker backend-long-worker)"
expect "a commit without the long worker is not asked for it" "up:backend-service backend-reminder-worker ok" \
  "$(swap "backend-service backend-reminder-worker" "" backend-service backend-reminder-worker backend-long-worker)"
expected() { ( defined="$2"; compose_img() { tr ' ' '\n' <<<"${defined}"; }; CORE_CONTAINERS=core; expected_containers "$1" ) }
expect "the long worker must be healthy where it is defined" "core lexilingo-long-worker" "$(expected tags "backend-long-worker")"
expect "and is not expected where it is not" "core" "$(expected tags "backend-service")"
expect "ai-only change does not touch the backend" "up:ai-service ok" \
  "$(swap "backend-service backend-service-b" "" ai-service)"

expect "an ai-only change creates a worker the last deploy could not" "up:ai-service backend-long-worker ok" \
  "$(MISSING=lexilingo-long-worker swap "backend-service backend-long-worker" "" ai-service)"
stopped() { ( defined="$1"; compose_img() { tr ' ' '\n' <<<"${defined}"; }; printf '%s\n' lexilingo-long-worker lexilingo-redis | still_defined ) }
expect "a worker a rollback left stopped does not block the next deploy" "lexilingo-redis " "$(stopped "backend-service")"
expect "a stopped worker that is still defined does" "lexilingo-long-worker lexilingo-redis " "$(stopped "backend-long-worker")"

# On 2026-12-28 GitHub listed runs of 25 December and five "force-push?" alerts went out.
answer() {
  (
    repo="$(mktemp -d)"; trap 'rm -r -- "${repo}"' EXIT
    cd "${repo}" && git init -q . && git config user.email t@example.com && git config user.name t
    git commit -q --allow-empty -m old; old="$(git rev-parse HEAD)"
    git commit -q --allow-empty -m deployed; deployed="$(git rev-parse HEAD)"
    if [[ "$1" == force-push ]]; then deployed_on="${old}"; else deployed_on="${deployed}"; fi
    git update-ref "refs/remotes/origin/${DEPLOY_BRANCH}" "${deployed_on}"
    if stale_answer "${deployed}"; then echo stale; else echo alert; fi
  )
}
expect "an old list of runs is waited out" "stale" "$(answer old-list)"
expect "a branch without the deployed commit is an alert" "alert" "$(answer force-push)"

# Data lives in named volumes and bind mounts; nothing in the deploy path may be able to remove it.
# `run --rm` is exempt: it removes only the one-off container it created itself.
banned="$(sed 's/ run --rm / run /' "${HERE}/../auto-deploy.sh" | grep -nE '(compose[a-z_]*|docker) [^#]*(down|rm)( |$)| -v( |$)|--volumes|volume rm|system prune|--force-recreate|--remove-orphans|rm -rf' | grep -v '^[0-9]*:\s*#' || true)"
expect "no data-destroying commands in auto-deploy.sh" "" "${banned}"

exit "${fail}"
