#!/usr/bin/env bash
# Which backup sets retention deletes. Runs on GNU and BSD userland; touches only a temp directory.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# shellcheck source=scripts/lib-backup-common.sh
source "${ROOT}/scripts/lib-backup-common.sh"
fail=0
expect() { if [[ "$2" == "$3" ]]; then echo "ok   $1"; else echo "FAIL $1: want '$2', got '$3'"; fail=1; fi; }

NOW_EPOCH=1796533200
stamps() { local h; for ((h = $1; h < $2; h++)); do stamp_before $((h * 3600 + 1800)); done; }
count() { wc -l | tr -d '[:space:]'; }

expect "nothing from the last 48 hours goes" "0" "$(stamps 0 48 | sets_to_prune 48 14 5 | count)"
all="$(stamps 0 $((24 * 20)))"
gone="$(sets_to_prune 48 14 28 <<<"${all}")"
kept="$(comm -23 <(sort <<<"${all}") <(sort <<<"${gone}"))"
week="$(stamp_before $((7 * 86400)))"
expect "an older day keeps 4 sets" "4" "$(grep -c "^${week%%T*}" <<<"${kept}")"
expect "one per 6-hour slot" "0 1 2 3" "$(grep "^${week%%T*}" <<<"${kept}" | awk '{print int(substr($1, 10, 2) / 6)}' | xargs)"
oldest="$(head -n 1 <<<"${kept}")"
[[ ! "${oldest}" < "$(stamp_before $((14 * 86400)))" ]] && r=yes || r=no
expect "nothing older than 14 days stays" "yes" "${r}"
expect "about 96 sets in steady state" "yes" "$( (( $(count <<<"${kept}") >= 94 && $(count <<<"${kept}") <= 98 )) && echo yes || echo "$(count <<<"${kept}")")"
expect "running it again removes nothing" "0" "$(sets_to_prune 48 14 28 <<<"${kept}" | count)"
expect "after a long outage the newest 28 stay" "28" \
  "$(o="$(stamps $((24 * 30)) $((24 * 33)))"; echo $(( $(count <<<"${o}") - $(sets_to_prune 48 14 28 <<<"${o}" | count) )))"

DIR="$(mktemp -d)"; trap 'rm -rf "${DIR}"' EXIT
new="$(stamp_before 60)"; old="$(stamp_before $((20 * 86400)))"
for s in "${new}" "${old}"; do touch "${DIR}/postgres_${s}.sql.gz" "${DIR}/mongodb_${s}.archive.gz" "${DIR}/manifest_${s}.txt"; done
mkdir "${DIR}/pre-restore"; touch "${DIR}/notes.txt"
expect "prune reports what it deleted" "${old}" "$(prune_backup_sets "${DIR}" 48 14 1)"
expect "a whole set goes, nothing else does" \
  "manifest_${new}.txt mongodb_${new}.archive.gz notes.txt postgres_${new}.sql.gz pre-restore" "$(ls "${DIR}" | xargs)"
exit "${fail}"
