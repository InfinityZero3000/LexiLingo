#!/usr/bin/env bash
# Writes {exercise_id: correct_answer} for every published lesson, so the load test can answer
# correctly ~70% of the time. Run where psql reaches the TARGET database (staging; for prod only
# with the owner's agreement) and keep the file private: it is an answer key.
#   scripts: ./load/export_answers.sh > /secure/answers.json
set -euo pipefail
: "${PSQL:?set PSQL, e.g. 'docker exec -i lexilingo-postgres psql -U lexilingo -d lexilingo'}"
umask 077
$PSQL -At -c "select coalesce(jsonb_object_agg(ex->>'id', ex->>'correct_answer'), '{}')
  from lessons l, jsonb_array_elements(l.content::jsonb->'exercises') ex
  where ex->>'id' is not null and ex->>'correct_answer' is not null"
