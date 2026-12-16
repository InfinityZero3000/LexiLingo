# Vocabulary discovery data preparation

The rollout flag is `RECSYS_ROLLOUT_PERCENT` (0 keeps legacy discovery and starter enrollment). Apply migration `e84ac92f01b5` before enabling a cohort.

Vocabulary items keep their IDs, saved collections and review schedules. New metadata defaults to unverified. Discovery requires a reviewed definition and a verified CEFR source, excludes basic function words, and suppresses saved words across all POS variants. Feedback `known` persists; `skip` suppresses for 30 days; durable impression events suppress for 7 days. Existing reviews remain accessible regardless of discovery eligibility.

Review catalog metadata before writing:

```sh
cd backend-service
venv/bin/python -m scripts.backfill_vocabulary_discovery > /tmp/vocabulary-discovery-report.json
venv/bin/python -m scripts.backfill_vocabulary_discovery --apply
```

The report is a dry-run by default. `--cefr-j` and `--octanove` accept explicit local reference CSV paths when running outside the repository layout. Only Anki-source definitions matched by normalized headword **and part of speech** become trusted through this backfill. A CEFR dictionary match never makes a quick-saved word trusted. Frequency-based labels remain unverified, and manual reviewed metadata stays authoritative. Reapplying the same inputs changes nothing.

The authenticated `/api/v1/vocabulary/word-of-day/me` endpoint returns a raw vocabulary object. App and push reuse one assignment per learner and UTC date, protected by a composite primary key. Selecting a daily word records a single deterministic impression; it does not save the word or create review/mastery evidence. Revoking a word's trusted status suppresses its existing assignment for the rest of that day.

Push processing pages through active learners and groups tokens by vocabulary ID and language. Explicit `push_enabled=false` preferences are honored. An atomic claim on the daily row is committed before calling FCM. A definite rejection of every device in the group releases the claim for a later retry. Partial success, an ambiguous transport failure or a process crash after claiming keeps it until the next day to avoid duplicate delivery. FCM batches remain capped at 500 tokens.
