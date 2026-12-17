#!/usr/bin/env bash
# Writes {lesson_id:exercise_id: correct_answer} for every published lesson, so the load test can answer
# correctly ~70% of the time. Run where psql reaches the TARGET database (staging; for prod only
# with the owner's agreement) and keep the file private: it is an answer key.
#   scripts: ./load/export_answers.sh > /secure/answers.json
set -euo pipefail
: "${PSQL:?set PSQL, e.g. 'docker exec -i lexilingo-postgres psql -U lexilingo -d lexilingo'}"
umask 077
$PSQL -At < "$(dirname "${BASH_SOURCE[0]}")/answers.sql"
