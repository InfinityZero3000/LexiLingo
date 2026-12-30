# LexiLingo — Claude Code Project Instructions

This file holds **rules only**: each is an order, one to three lines, naming the test or
function that enforces it. The story behind a rule lives in the PR body and in the doc the
rule points to. Before planning, building or reviewing any change, load the skill
`.claude/skills/lexilingo-change/SKILL.md` (entry-point table, definition of done, debt rules).

## Project Overview

Language learning app (Duolingo-style). Stack:
- `flutter-app/` — Flutter mobile, Provider state management, Clean Architecture
- `backend-service/` — FastAPI + SQLAlchemy async (PostgreSQL)
- `ai-service/` — Python AI/ML (MiniLM on ONNX Runtime, Whisper STT, TRACE-CAG pipeline)
- `admin-service/` — React admin dashboard
- `gateway/` — API gateway: nginx, mounted by `docker-compose.yml` from `gateway/nginx/`.
- `mcp-server/` — Custom MCP server for LexiLingo tools

## Architecture Rules

- Flutter: Clean Architecture — `data/` → `domain/` → `presentation/`. Never import presentation from domain
  (`test/guards/clean_architecture_layers_guard_test.dart`).
- Flutter: cross-layer imports (presentation → data, core → features, feature → feature) only shrink, and every file
  under `lib/` is reached from `main.dart` (`test/guards/import_ratchet_guard_test.dart`). Move the shared class; never
  add a line to `import_ratchet_baseline.json`.
- Backend: async-first — all DB calls use `await`, never sync SQLAlchemy.
- Backend: the session is always `Depends(get_db, scope="function")`, so the commit runs before the response; never hold a
  transaction across an LLM or mail call, use `release_read_transaction` (`tests/test_architecture_guards.py`).
- Backend: a `services`, `crud`, `models`, `core`, `schemas` or `tasks` module never imports `app.routes`; shared
  constants live in `app/core` (`weeks.py`, `youtube_catalog.py`) (`tests/test_architecture_guards.py`).
- AI service: FastAPI routes → services → handlers. No business logic in routes.
- Do not cross service boundaries directly — go through the gateway.

## Key Files

| File | Purpose |
|------|---------|
| `backend-service/scripts/seed_courses_directly.py` | Courses & exercises seed (calls `app.services.admin_seed_service` directly) |
| `backend-service/scripts/generate_exercises_ai.py` | Fills lessons whose `content` is empty with AI-generated exercises (Groq) |
| `backend-service/scripts/audit_course_content.py` | Reports/repairs published courses with unplayable lessons |
| `backend-service/scripts/seed_learning_eval_exams.py` | Seeds 15 isomorphic Pre-test & 15 Post-test questions (`concept_id:<id>`, `eval_form:pre\|post`) and two `TestExam` papers for learning-effectiveness measurement |
| `backend-service/scripts/eval_learning_outcomes.py` | Computes Hake's normalized learning gain $g$, 95% bootstrap CI, Cohen's $d$, error recurrence $\text{ERR}_k$, and `delta-fsrs` Brier calibration (each concept replayed under `algorithm_for`) |
| `backend-service/scripts/generate_question_bank.py` | Reviewed AI drafts for the level-exam question bank (dry-run default); pure rules in `app/services/question_bank_builder.py`, review gate in `app/services/question_review.py` |
| `backend-service/scripts/generate_ielts_paper.py` | Original IELTS Academic Reading drafts from the pinned open-licence passages in `ielts_passage_manifest.json`; pure rules in `app/services/ielts_paper_builder.py` |
| `flutter-app/lib/features/learning/presentation/screens/learning_roadmap_screen.dart` | Duolingo-style zigzag roadmap |
| `ai-service/api/services/trace_cag/` | TRACE-CAG multi-hop reasoning pipeline |

## DB Models — Non-obvious Constraints

- `VocabularyItem.part_of_speech` → `PartOfSpeech` enum (lowercase: `noun`, `verb`, …)
- `VocabularyItem.difficulty_level` → `DifficultyLevel` enum (uppercase: `A1`, `A2`, …)
- `GrammarItem.content` → Text (not JSON); `examples` → JSON list
- `GameWord.cefr_level` → plain String (`A1`–`C2`)
- `TestExam.question_ids` → JSON list (populated at runtime)
- `VocabularyItem` is unique on `(lower(word), part_of_speech)` and `(lower(word), md5(definition))`. Bulk imports go
  through `vocabulary_import_gate.import_gaps` (complete or not written); only deck rows create cards; a word deleted
  on prod also goes into `scripts/vocabulary_exclusions.json`; a deck row fixes a DB sense only through `replaces`; run
  `sync_vocabulary --apply` on prod after each merged sense round, before the next. Details: `docs/vocabulary-live.md`.
- bcrypt: use `import bcrypt; bcrypt.hashpw(...)` directly — passlib has a 4.x bug
- **Bearer auth accepts only our own access tokens**; a provider token is exchanged on `/auth/*` first
  (`test_architecture_guards.py::test_bearer_auth_accepts_only_our_own_tokens`).
- **A verification link proves the mailbox, not who registered.** Verifying needs the registrant (`is_registrant`: their
  session or password); anyone else replaces the old credentials (`replace_unproven_credentials`, `test_verify_email_ownership.py`).
- Third-party HTML is parsed in a killable child (`article_text_isolated`), never in a worker thread (`test_article_process.py`).
- **Apple accounts are found by `sub`** (`user_auth_identities`; Apple sends the email once); a first sign-in joins an
  existing account only for an Apple-verified, non-relay email (`services/apple_sign_in.py`, `tests/test_apple_sign_in.py`).
  Token checks: `core/apple_auth.py`; unset `APPLE_CLIENT_IDS` = 503 `apple_not_configured`; no revoke on deletion (D-023).

## Learner evidence — where practice becomes data

Terms: `docs/LEARNER_MODEL_GLOSSARY.md`. Why each rule below exists: its §10–§11.

| Engine | Table | Only writer |
|---|---|---|
| CEFR skill scores | `UserSkillScore` | `record_exercise_results_for_user` (`services/exercise_evidence.py`) |
| Delta-rule + FSRS schedule | `LearnerConceptState` | `record_concept_observation` (`services/learner_state.py`) |

- **Only server-graded objective evidence** moves skill scores, profile totals/accuracy, learner errors and lesson
  concept evidence. The one filter is `is_objective_evidence`; a new graded surface must be server-graded to pass it (required, not sufficient: content quizzes are server-graded and still activity).
- Unverified activity (self-graded flashcard credit, chat turn scores, `/proficiency/record-exercises`, on-device
  pronunciation, speaking, writing) writes `SkillDailyStat.attempts` only; correct/score/difficulty stay 0.
- Speaking and writing are **not measured** (`UNMEASURED_SKILLS`): no score is written, required or shown.
  Progress is XP (effort) and the certified level (server-graded exam).
- Single writers of ledger/board/skill/concept/level-history rows and of `total_xp`, `level`, `certified_level`,
  `rank`, `assessed_level` are listed in `ALLOWED_WRITES` (`tests/test_architecture_guards.py`); never add a second.
- Never re-implement "ingest → look up event id → apply"; call `record_concept_observation`.
- Pass `ExerciseResult.concept_id` to `record_exercise_results_for_user` for objective evidence; withhold it for
  free-form writing and spoken repeats (`speaking_repeat`, `pronunciation_practice`), and when something else already
  recorded that answer (vocabulary review does).
- `record_exercise_results_for_user` awards no XP and has no flag for it; XP belongs to the route or `award_xp_transaction`.
- A route whose evidence write may fail calls `record_exercise_results_best_effort` (logs, rolls back, refreshes).
- The scheduler is FSRS, the mastery update is a delta rule (`ALGORITHM_VERSION = delta-fsrs-v5`), **not BKT**: do not
  assume slip/guess. Pass `question_format` wherever known (`FORMAT_CONFIDENCE`).
- A lesson attempt ends only through `_close_attempt` + `_record_attempt_evidence` (completed, out of hearts or expired;
  never at 0 hearts, a refill continues it). A correct answer after a hint is weaker mastery evidence
  (`HINTED_CORRECT_WEIGHT`) and activity only for its skill; a wrong one counts in full (`tests/test_lesson_attempt_evidence.py`).
- `eval:` concepts stay on v3: anything that replays `evolve_state` passes `algorithm=algorithm_for(concept_id)`.
- A correct answer counts by `_spacing_weight` (15% right after the last, 100% once due); a wrong one counts in full.
- Self-grades (`question_format="self_grade"`, `SCHEDULE_ONLY_FORMATS`) move stability and the review date, never
  mastery; `vocab_review` gives no skill credit; `skill:<skill>` observations get no concept row.
- Skill score: one EMA step **per exercise**, never per batch; a skill with no score starts at the floor of the
  learner's level; the exercise's `score` is the target (`is_correct` is a label only; no half credit).
- Difficulty scales the step size, not the numerator; a perfect answer proves its own level (`evidence_ceiling`).
- `confidence` comes from cumulative `exercises_completed`; it feeds the progress display (`min_skill_confidence`), not the exam.
- Chat turns are activity (`conversation_turn` in `UNVERIFIED_EXERCISE_TYPES` and `UNCOUNTED_EXERCISE_TYPES`); turns under
  `MIN_SCORED_TURN_WORDS` (5) are not scored. `_record_turn_skill_evidence` lands them in `SkillDailyStat` only.
- Chat never moves mastery or the schedule: observations via the internal route are stored `source="chat"` and
  `apply_observation_event` marks them applied with no `LearnerConceptState` write and no epoch bump.
- The "struggling" hint (`struggling_concept`) reads `chat_errors` from `get_states_for_concepts`: 2+ chat errors in
  14 days, or 3+ graded attempts with mastery < 0.4 and a last interaction in 14 days.
- `scripts/cleanup_chat_only_concept_states.py --write --i-understand` needs owner confirmation.
- The observation payload allowlist exists twice: `app/schemas/learner_state.py` and
  `ai-service/api/services/learner_observation_spool.py`. **Change both**; an unknown key rejects the batch.
- `POST /proficiency/record-exercises` is a client claim: attempt counts only. A lesson with no answered question is no evidence.
- Content quizzes (News `news_quiz`, Book `book_quiz`) are server-graded but template-made, not calibrated: activity
  only (`UNVERIFIED_EXERCISE_TYPES`) until they have a calibrated generator. XP and quests are unchanged; a client
  `cefr_level` on `/content-quiz/complete` is ignored.
- An answer we cannot grade is not evidence: `short_writing_answer` is accepted when substantive with its `concept_id`
  withheld; `dictation`, `translation_choice` and choice types keep exact matching.
- Passive consumption (podcast, YouTube, plain reading) records **nothing**; wire it up only with dictation or a quiz.
- Client-side graded surfaces go through `SkillEventRecorder` (activity only). `vocabConceptId` mirrors
  `_vocab_concept_id` in `backend-service/app/crud/vocabulary.py`.
- One concept-id namespace: `canonical_concept_id` (`app/services/concept_ids.py`); store the short form, answer
  `batch-get` under the caller's id. Content-agent grammar ids must pass `checked_concept_id`, else withheld.
- Skill comes from a label: `ProficiencyService.resolve_lesson_skill` (lesson → course → `infer_skill_from_tags`
  fallback). Games map through `GAME_TYPE_SKILL`. Label new content; `scripts/backfill_content_skill.py` fixes rows.
- One overall score: `ProficiencyService.weighted_overall`. `SKILL_WEIGHTS`: four skills 20% each, vocabulary and grammar 10%.
- Placement scores above chance (`chance_corrected_percentage`, `PLACEMENT_LEVEL_THRESHOLDS`); a repeated answer is a 422.
- A wrong graded lesson answer goes into the mistake notebook (`lesson_mistake_entry`); writing and spoken repeats never do (`test_lesson_mistakes.py`).
- Deleting a saved word (`remove_from_collection`) keeps its XP and stops the concept's reviews unless another saved sense remains (`test_saved_word_removal.py`).
- `ai_answer_reports`: one row per learner and message, and admin responses never say who reported (`test_ai_reports.py`).
- Lexi's suggested practice is a retrieval question in English (`_build_suggested_practice`); its answer is chat activity.

## Levels, promotion exam, rank, league

Why: `docs/xp-progress-sync.md` → *Why these rules exist*, glossary §4 and §10.

- Two levels, one writer. Working level (`users.level` == `assessed_level`): set by a test or by the learner
  (`PUT /proficiency/level`, `PUT /users/me`). Certified level (`users.certified_level`): only the level exam, only upward.
- Every level change goes through `cefr_level_service.apply_level_change` and, after commit, `publish_level_change`.
  Practice never moves either level. Nothing writes `demotion`. `scripts/report_working_level_drift.py` lists drift.
- Placement sets only the working level, first sitting included (its 20-question key is public, so certifying from it
  put C2 and the Master cap one try away); its result says `level_verified: false` above the certified level and
  links to `/level-exam`. A retake may only raise the working level. Submits lock user then profile.
  `apply_level_change` raises if anything but `source="exam"` passes `certified`. Levels certified by a first
  placement before this rule are kept (never lowered); `scripts/report_placement_certifications.py` lists them (D-012).
- The level exam (`level_exam_service`, `/proficiency/level-exam/*`): one 5-question section per level above the
  certified one; the result is the highest unbroken run of passed sections; no readiness gate; questions it cannot
  grade for certain are left out of the paper. The cooldown after a failed **or lapsed** sitting **escalates** with
  failures in a row since the last certifying sitting: 24 h, 72 h, then 7 days (`COOLDOWNS`; a void sitting neither
  counts nor resets). A flat 24 h gave a guesser ~38% to pass a 4-of-5 section within a month. A published
  `test_exams` row for a level narrows that section's pool to its curated ids plus every approved AI question, and
  sets its `passing_score`.
- A level is on the paper only with `MIN_SECTION_POOL` (15) servable questions. **Only passed sections reveal their
  key**: the failed section is `{level, hidden: true, passed: false, graded}`, those above it `{level, hidden: true}`,
  and `score` counts revealed sections only (`revealed_levels`, `mark_hidden`, `visible_percent`; `test_level_exam.py`).
- **No question a learner met in the last 30 days is drawn again** (`REUSE_WINDOW`, never a repeat to fill a section):
  a level without 5 fresh questions ends the paper there; if the first cannot be filled, eligibility refuses
  `pool_exhausted` with the `retry_at` when enough age out (the gate opens at exactly that instant).
- **A paper reaches at most 2 levels above the certified one** (`MAX_LEVELS_PER_PAPER`, owner interim decision until
  adaptive testing): otherwise one strong sitting drains the small C1/C2 pools. Failures count toward the cooldown only
  within 60 days (`FAILURE_WINDOW`). A level below `MIN_SECTION_POOL` logs a warning.
- Routes are thin: `open_sitting`, `lock_sitting`, `close_sitting` (grades, applies the level change, writes the
  `LevelAssessmentTest`), `paper_view`, `review_view`. Every section stores `engine: "fixed-sections-v1"` so another
  engine (CAT) can replace paper building without touching routes; a section without it is that engine.
- Support may **excuse** a failed or lapsed sitting (`POST /admin/users/{id}/level-exam/{attempt}/excuse`, `users:update`,
  reason of 20+ characters in `audit_logs`; admin web user detail, Level exam tab): status `excused`, no cooldown,
  its questions stay seen.
- Start locks the user row, submit locks the user row then the attempt (`app/core/db_locks`): two starts open one
  sitting, a second submit of one sitting is 409 (`tests/test_level_exam_races.py`, real Postgres; SQLite ignores
  FOR UPDATE). **Lock order is always the user row first, then the child row**; the user lock is `lock_users`
  (FOR NO KEY UPDATE), a child row `lock_row`. `test_architecture_guards.py::SITTING_LOCKS` lists the sitting paths.
- An AI-drafted question is drawn only while approved at the hash of its current text (`question_review.is_servable`,
  checked on every draw). `review_state`/`provenance` are server-owned: never on `QuestionCreate`/`QuestionUpdate`.
  `scripts/generate_question_bank.py` (dry-run default) writes `is_active=False, review_state="needs_review"` only after
  item-rules lint, two blind answers (stored and shuffled order) and an editor check; lint unavailable ⇒ writes nothing.
  `cue_problems` drops what those miss (drop `cue`): a key that repeats the words beside the gap, a pronoun in the key
  for the noun after the gap, every distractor containing the key (`test_question_bank_builder.py::test_cue_checks`).
  Approve via `POST /admin/questions/{id}/review` with `expected_hash` (409 `content_changed`); any edit withdraws it.
  Reference export/import keeps both columns, and a file without them never blanks them (`test_question_review.py`).
- Raise exam refusals through `refusal` (`app/core/refusal.py`) so they carry `error.details.reason`; never a dict `detail`.
- `next_level.qualifies` is a progress display; the exam does not read it.
- Rank tier = min(tier the numeric level reaches, tier the certified CEFR allows) (`LEVEL_FLOORS`, `CEFR_CAPS` in
  `rank_service`). Rank reads the certified level (`rank_proficiency_level`).
- A stored rank is never lowered: every caller uses `rank_for_user(user)`; `calculate_rank` only for a hypothetical.
  `scripts/recompute_ranks.py` applies the rule to inactive learners. `/gamification/leaderboard/me` carries
  `next_rank`, `xp_to_next_rank`, `cefr_required`, `blocked_by_cefr`; a learner blocked by CEFR is sent to `/level-exam`.
- The weekly league: a learner joins with their first league XP (`record_weekly_leaderboard_activity`, cohort of at most
  `COHORT_SIZE` under a per-(week, tier) advisory lock); tier and cohort stay fixed all week; reads never create rows.
  `/leaderboard` shows the viewer's cohort (`scope: "cohort"`) or a tier's best weeks (`"tier"`).
- The week counts base XP only, nothing for achievements (`NON_LEAGUE_SOURCES`, `league_xp`). Weeks never move a tier.
- `settle_weekly_leagues` pays once per week (`UserRewardGrant` `league_week:<monday>`, one completed `weekly_settlement`
  job); eligibility: verified, not `test`/seed, 100+ XP, 2+ league-XP days, at most `HELD_ABOVE_XP`.

## XP, rewards and quests

Why: `docs/xp-progress-sync.md` → *Why these rules exist*.

- The one XP endpoint is `POST /xp/award`. Never add another.
- One accounting point: `record_daily_activity` (`streak_service`) updates today's `DailyActivity` and the week's
  `LeaderboardEntry`; additive, never commits. Never write either row by hand. Exception: `ranking_agent/apply.py`
  batch-UPSERTs `DailyActivity` (achievement XP is not league XP).
- `GET /xp/leaderboard` reads the same `LeaderboardEntry` week, never a GROUP BY over `XPTransaction`.
- Lessons, vocabulary reviews and challenge claims pay through `record_xp_reward` in the caller's transaction.
  `/xp/award` refuses `lesson`, `daily_challenge`, `achievement` and `source_detail` `news_quiz`/`chapter_quiz`.
- There is no daily XP cap; per-award `XP_SOURCE_CAPS` and `MAX_SINGLE_AWARD` remain. `counts_toward_daily_cap` is a label;
  `daily_cap_remaining` is always `null`.
- Achievements pay through `award_xp_transaction` as `achievement` (`UNCAPPED_SOURCES`: no ceiling, no streak bonus,
  no streak credit, not in `get_daily_xp`).
- The streak is credited where activity is recorded (`award_xp_transaction` → `update_user_streak`);
  `POST /progress/streak/update` credits only a day with XP, a passed lesson or a review (`test_streak_update_guard.py`).
  A failed lesson records nothing and runs no achievement checks.
- **The learner's day is their own zone** (`users.timezone`, default `LEARNER_DEFAULT_TIMEZONE` Asia/Ho_Chi_Minh, UTC before
  `CUTOVER`): streak, quests, daily reward and `DailyActivity` read `app/core/learner_time.py` (`LearnerClock`), never a UTC
  date; the league week stays UTC. Zone changes go through `set_learner_timezone` (72 h cooldown); `test_learner_day_guard.py`.
  After `CUTOVER`: never roll back past the image that shipped it (older code reads a later "last day" as a broken
  streak), and never change `LEARNER_DEFAULT_TIMEZONE` (move learners with `set_learner_timezone`; UTC is a kill switch before it only).
- Content XP is priced by the server (`services/content_xp_policy.py`): `source_id` must be a chunk, a book milestone or
  a legacy podcast guid; the server sets amount, `source_detail` and duration; all content awards (quizzes too) share
  `CONTENT_BUDGET` under the user lock, limited in awards **and** base XP: 4 awards / 45 XP per 15 min, 16 / 120 per
  60 min (a steady reader: 3 chunks = 15 XP per 15 min, plus room for one quiz and one milestone). The count alone let a
  script send a 20 XP milestone in every slot; the XP sum alone let it send 12 unverifiable chunks per 15 min. Over it
  `/xp/award` answers 429 `content_budget`. A book milestone needs a library book id (`gutenberg-<n>` / `ol-OL<n>W`,
  else 422 `unknown_content_award`; no upstream call on the XP path) and paid `read:<book>:<n>` chunks: 2 for 50%,
  4 plus the paid 50% row for 100% (low so short graded readers earn them; the budget bounds the rate), else 422
  `milestone_not_reached`. The reader claims 100% only after 50% settles and retries a "not yet" refusal after 5 min
  within the app session; a re-claim after that is deduped by the server (409).
- `XPTransaction.duration_seconds` is a client claim: totals cap each award with `capped_duration_seconds()`
  (a CASE, never `least()`, which SQLite lacks).
- Rewards and study totals use server time (`app/core/client_time.py`): lesson = answer gaps (10 min each), `server_attempt_ms` (≤ wall clock, 2 h);
  review = min(claim, gap since the user's last review; a first-ever review is the claim, ≤ 10 min). Lesson and review clocks are separate, so
  overlapping sessions can both count. Fast bonus: claim < 10 s **and** server gap < 30 s. Client time is clamped, never 422 (`test_client_time_bounds.py`).
- One client tracker for content time: `ContentTimeTracker` (idempotent 5-minute chunks, part chunks dropped;
  foreground + recent scroll; video and podcast count position advances only). `ContentTimeLedger` picks the next free
  chunk id per learner and content and retries unpaid chunks for 24 h; `/xp/award` is never resent by `ApiClient`.
- Game XP is bounded by play time and word pool (`game_completion_service.py`, `game_play_service`): `MAX_RETRY_MISSES`,
  `SECONDS_PER_ITEM`, `practice_only` on overlap, `xp >> k` per `reward_key` in 24 h; take the user lock right after the
  session checks. Every quiz item carries its `prompt` (`test_game_farming.py`).
- Flashcard XP ignores the self-grade: flat `REVIEW_XP`, only when due **and** 20 h since the last review, never for
  `USER_SAVED_PLACEHOLDER`, at most 30 first reviews a day.
- Daily quests must be measurable before they exist: every `DAILY_CHALLENGE_TEMPLATES` entry has a counter, exactly one
  `content` quest a day, and quests on one source differ by `source_detail` (`test_challenges_routes.py`).
- `GET /xp/content-activity` lists every content source even at zero; `tracks_minutes` follows what clients send.
- Level milestone gems (`services/level_rewards.py`): one `UserRewardGrant` `level_reward:<n>` under the user lock; GET never pays.
- Referral farm checks compare `canonical_email` (`app/core/email_identity.py`); storage and login match the address as typed. Links use `APP_PUBLIC_URL` (default `https://www.lexilingo.me`: www is canonical; neither host may redirect to the other, app links do not verify behind a redirect).
- Admin gifts and wallet adjustments apply once per `X-Idempotency-Key` (`services/admin_receipts.py`): lock item →
  learner → admin (`lock_users`) → `replayed_response`; one commit. New hand-out routes follow the same order.
- Flutter refreshes built providers after a progress mutation through `ProgressRefreshCoordinator` (`docs/xp-progress-sync.md`).

## Other learners' profiles, the feed and the grammar library

- What one learner sees of another goes through `app/core/public_profile.py` (`public_name`, `public_username`,
  `visible_to`): never an email, a location or a username made from the email
  (`test_other_learners_are_named_through_public_profile`, `tests/test_public_profiles.py`).
- `users.profile_visibility = "private"` hides an account from search, suggestions, nearby, the feed and its profile
  page, and nobody new can follow it. The weekly league still shows the name; the setting's text says so.
- `ActivityFeed` rows are written only by `app/services/social_feed.py`, in the caller's transaction; the app writes the
  line from `activity_type` + `activity_data` (`activityText`), `message` is the fallback.
- Learners read a grammar lesson only once `is_published`; every admin write passes `grammar_library.ensure_publishable`
  (summary, 200 characters, 3 examples). Reading is no evidence. Drafts live in `backend-service/content/grammar/lessons.json`;
  `scripts/fill_grammar_library.py` (dry-run default) adds them unpublished; `--publish --review "<who read them>"`
  shows only text equal to that file and records the review in `audit_logs` (`tests/test_grammar_library.py`).

## Data growth

- Every new table gets an entry in `TABLE_GROWTH` (`backend-service/app/core/table_growth.py`): `catalog`,
  `bounded_per_user`, `rollup`, `pruned:<beat entry>`, `kept:` or `open:DATA_RETENTION#<anchor>` (`tests/test_table_growth_registry.py`).
  An `open:` table needs a numbered section in `docs/operations/DATA_RETENTION.md`; a shipped prune task flips it to `pruned:`.
- Analytics and metrics count real learners through `analytics_user_clause()` (`app/core/real_users.py`: no seed email,
  no `test` role); never filter `Role.slug == "test"` by hand (`test_architecture_guards.py`). `real_user_clause()` is
  the email half only (mail, public stats).
- "Returned on day n" (activation funnel) = league XP (`source NOT IN NON_LEAGUE_SOURCES`) or a started lesson that
  UTC day, never `daily_activities`: achievement batches write that row for learners who did not open the app.
  One definition: `active_between` (`services/learner_activity.py`); campaigns' `inactive_days` reads it, never `last_login`.
- Retention is one rule per table in `services/retention_service.py` (`test_retention.py`); it refuses a rule that
  covers over 1,000 rows and 20% of its table; `RETENTION_DELETE_ENABLED=false` stops it. Windows: `docs/operations/DATA_RETENTION.md`.
  An all-time number never reads a pruned table (finished `game_sessions` rows stay for `games_completed`).
  Never prune `xp_transactions` with a plain DELETE: it is the dedup guard and the balance ledger.
- `ExerciseAttempt` is write-only, pruned after 90 days (`prune_exercise_attempts`); read history from `SkillDailyStat`
  (one UPSERT row per user, day, skill).
- A task that can run for minutes goes into `LONG_TASKS` (`celery_app.py`): its own queue, worker and time limits; the other worker has one thread and no limits.
- Anything that sends to learners in the background claims and commits **before** sending, and never resends an unknown outcome
  (`notification_campaign/delivery.py`, `reminder_service._claim`; `test_notification_campaign_delivery.py`, `test_reminder_delivery.py`).
- Celery stores no task results (`task_ignore_result=True`, `result_expires=3600`): unread `celery-task-meta-*` keys were
  95% of prod Redis. A task whose result is read needs `ignore_result=False` (`test_celery_task_registration.py`).
- One backend process polls the learner-state outbox: the API worker holding a Postgres advisory lock (`OutboxLeader`,
  `learner_state_outbox.py`); only chat observations and retries reach it (graded evidence applies inline), idle ceiling 5 s.
- `UserSkillScore.trend` reads `score_7d_ago`/`score_30d_ago`, written weekly by `snapshot_skill_scores`.
- `WalletTransaction` is history, pruned after 365 days (`wallet_retention_service`); balances live on `UserWallet`.
  Before a feature dedups on old wallet rows, move that dedup to its own table.
- Shop item types live in `ITEM_TYPE_REGISTRY` (`app/core/shop_catalog.py`, `test_shop_item_registry.py`); how to add one:
  `docs/SHOP_ITEMS.md`. Lesson hints are bought server-side (`POST /learning/attempts/{id}/hint`).

## Answers never reach the client before grading

- Lessons: `_public_exercise` (`routes/learning.py`), the one serializer for `/content` and `/context`, sends named
  fields only (never `concept_id`), blanks `correct_answer`/`explanation`/`hint` and shuffles options; the
  answer comes back from `POST /attempts/{id}/answer`; a question is answered once. Speaking types keep their sentence.
- Games: only `?protocol=2` (no key); grading in `game_play_service` via `/attempt`, `/resolve`, `/hint`; power-ups
  needing the answer run in `apply_powerup`; completion scores `outcomes`, never the client's list.
- News/Book quizzes are sealed before caching (`services/content_quiz.py`) and graded by `/content-quiz/answer`, `/complete`.
- Add every new route that serves something to be answered to `tests/test_no_answer_keys_in_learner_responses.py`.
  Never "encrypt" a key for the client: whatever the app can decrypt, a proxy can read.

## Productive grading (writing and read-aloud) — graded, never scored

- `LESSON_PRODUCTIVE_GRADING_MODE` = `off` (default) | `shadow` | `feedback`; an unknown value is `off`, and `on` does
  not exist (it is the future evidence step). Grades go to `QuestionAttempt.productive_grade` via
  `lesson_productive_grading.grade_in_background` → ai-service `/api/v1/internal/lesson-grade` (`lesson_grader.py`).
- An unreachable or unsure grader stores `abstain`, never a score. Add a new abstain reason to `ABSTAIN_REASONS`.
- `feedback` also serves `GET /learning/attempts/{id}/feedback` (owner only, else 404; 404 `feedback_disabled` in other
  modes): `feedback_view` bands (rubric 3 strong, 2 partly, 0-1 focus; read-aloud strong ≥ 85, partly ≥ 70) and the
  learner's own words (`_own_words`: never the model's corrected excerpt). Never a score, pass flag, subscore, reference
  answer or model name (`test_no_answer_keys_in_learner_responses.py`, `test_productive_feedback.py`).
- Nothing scores from the grade; `UNMEASURED_SKILLS` and `is_objective_evidence` are unchanged. Promotion is not wired;
  its one plug point is exercise type `productive_graded` (weight 0.25) through `is_objective_evidence`, only when
  mode is `on` and `promotion_verdict` is `passed`, with `productive_grade_consumed_at` marking a counted grade; never
  `weighted_overall` or the exam.
- The promotion verdict (`productive_grade_eval.promotion_verdict`) reads held-out labels of the current grader/rubric
  version only: `passed` needs 2 raters on >= 30 items, rater kappa >= 0.6, the agreement gates and >= 30 model-passed
  and >= 30 human-failed items. Computed per request, never stored (`test_promotion_verdict_table`).
- Labelling (`/admin/productive-labels`) is blind: random order (abstains never served, a half-rated answer first), no
  model grade, learner or label shown, real learners only, never one's own answers, immutable, max 2 per answer.
- The report is its own page, never beside the form: a rater must not hold `:read` while labelling (owner decision).
  Answer text is cleared 180 days after the learner wrote it, labels stay (`tests/test_productive_labels.py`).
- Monitoring reads one rollup, `productive_grade_daily_stats`, written by `productive_grade_stats.record_grade` in the
  grade's transaction (`/admin/ops/productive-grading`, `check_productive_grading_health`).
- Raw grades are cleared after 180 days (`prune_productive_grades`); never show a learner the score or the answer in admin views.
- Seed/test accounts are not graded in `shadow`; in `feedback` they are graded (so the owner can check prod) but never
  reach `productive_grade_daily_stats`. A read-aloud grade stores `heard` (the transcript), pruned with the grade.
- `LESSON_PRODUCTIVE_GRADING_DAILY_CAP` (300) protects chat's Groq quota.
- Benchmarks (`benchmark_writing_grader.py`, `benchmark_speaking_grader.py`) spend quota: `--run` required. They are
  sanity checks, never the promotion gate. Do not blend `writing_features.py` into the lesson score. Numbers: glossary §10.

## Premium entitlement

- **"Premium now" is `EntitlementService.is_active`** (`row_is_active` for a row in hand): status `active` and not past
  `expires_at`. Only the service names `UserEntitlement` or compares its status/expiry
  (`test_premium_is_decided_in_one_place`); admin grant/revoke, sync and the webhook write through it.
- **`POST /entitlements/revenuecat/webhook`** keeps it current: Authorization header == `REVENUECAT_WEBHOOK_SECRET`
  (unset: 503 `revenuecat_not_configured`), one `revenuecat_webhook_events` row per event id (replay = no-op, pruned 90 d),
  an older event never undoes a newer one (`last_event_at`), refund revokes now, cancellation runs to expiry.
  An ending event touches only the product it names (a lifetime outlives a monthly expiry); a transient failure
  (RevenueCat REST down on TRANSFER, failed commit) writes nothing and answers 503 so RevenueCat redelivers.
  A sync never replaces an event newer than its read (`read_at`); an event naming no entitlement grants nothing.
- Premium in lessons and streaks lives in `services/premium_benefits.py` (`has_unlimited_hearts`, `grant_monthly_freezes`: 2 per
  learner month, one `UserRewardGrant` `premium_freeze:<YYYY-MM>`, granted before `freeze_count` is read; `test_premium_benefits.py`).
  The paywall names only benefits that exist.
- `require_premium` refuses 403 `premium_required`. No route uses it yet; the book text proxy stays open (free reading uses it).

## Untrusted input and interrupted work

- Text from a remote page or feed goes through `services/html_text.py` (`article_text`, `feed_utf8`, `strip_tags`) on a
  `BoundedPool`, never the default executor (it hashes passwords); never `response.text`, never a new tag regex (`test_html_text.py`).
- Uploaded audio is decoded by `decode_bounded` (`ai-service/api/services/stt/bounded_decode.py`), never by a library that
  reads the whole file first (`tests/stt/test_faster_whisper_adapter.py`).
- Every push respects the opt-out (`push_allowed_clause`, or `preference.push_enabled` in `reminder_service`); every bulk push
  also filters `real_user_clause`; tokens FCM calls unregistered are cleared by
  `forget_tokens` (`services/push_devices.py`, `test_push_audience.py`).
- Work that a restart can leave half done is finished or failed by `recover_interrupted_work` (every 15 min,
  `tasks/recovery.py`, `test_interrupted_work.py`). A new background job adds its sweep there.

## Schema drift

`app/services/schema_drift.py` compares the live DB with the models (tables, columns, enum
labels, unique constraints an upsert relies on). `GET /admin/ops/schema-drift` (Ops Center
panel) and a startup warning use it; it never fails startup or `/health`. A new migration-only
change that the models do not declare is invisible to it.
Tests: `tests/test_schema_drift.py`. Declare in the models anything a migration adds.
A concurrent index build or drop goes through `create_index_concurrently` / `drop_index_concurrently`
(`app/core/migration_ops.py`), never a hand-written `CONCURRENTLY`: env.py's 5 s `lock_timeout` aborts one half-built,
so the helper raises it to 15 min (statement 60 min) for the build only, in a revision that does nothing else (`test_migrations_expand_only.py`); a timeout fails cleanly and the next run replaces the INVALID index.

## Learning-effectiveness evaluation

Pure metrics in `app/services/learning_effectiveness_eval.py`; seed with `scripts.seed_learning_eval_exams`, run with
`scripts.eval_learning_outcomes` (`--from-db`, `--simulate [--aa]`, `--input`); test `tests/test_learning_effectiveness_eval.py`.
History and measured numbers: `docs/LEARNER_MODEL_GLOSSARY.md` §11; protocol: `docs/research/learning-eval-preregistration.md`.

- A simulation is not evidence: `--simulate` uses a memory model that is not `evolve_state`, equal budgets, and `--aa`
  must find no difference. Every report carries `data_source` (`simulated`/`observed`).
- Score calibration against baselines (climatology, `running_accuracy`); `R(t)` is P(recall | learned), not P(correct).
- Do not retune FSRS constants on current prod data; wait for objectively graded spaced reviews.
- Analyse with `ancova_treatment_effect`, not raw gain.
- The live study randomises concepts within each learner. Write the assignment once (`WHERE assigned_at IS NULL`, never
  `assignment IS NULL`); changing `stratified_assignment` bumps `ASSIGNMENT_PROCEDURE`.
- Grade and analyse from `items_snapshot`, never the live `question_bank` row.
- `eval:` concepts never leave the study (`get_due_concepts_for_user` drops them); seed Pre state for practice concepts
  only, each item at its own instant. Pre answers stay hidden until the Post is in; practice stops 24 h before the Post.
- Pre/Post items stay held out: `is_active=False`, papers `is_published=False`, `level_exam_service` drops `learning_eval`;
  learners reach them only through `routes/learning_eval.py`.
- North-star metric: delayed retention (`delayed_retention`, objectively graded review ≥ 7 days after the previous
  observation, Wilson 95%), served by `GET /admin/analytics/learning-outcomes`. Exclusions: glossary §9.

## Course content

Standards and pre-publish checklist: `docs/COURSE_CONTENT_STANDARDS.md`. Pipeline and the reasons below:
`docs/runbooks/course-content-pipeline.md`.

- A lesson is playable only if `content.exercises` is non-empty. Decide with `Lesson.exercise_count`/`count_exercises()`,
  never `total_exercises` (synced by `@validates("content")`; never set it by hand).
- Learner endpoints hide lessons without exercises; `/learning/lessons/{id}/start|content` reject them with 409 in prod.
- Publishing goes through one gate, `content_evidence.course_readiness` (`CourseCRUD.publish_blockers`), on draft→published
  only, writing a `CoursePublishRecord`. Only `level_fit`, `ai_evidence_legacy`, `item_quality` can be waived (reason ≥ 20 chars).
- Level fit is measured by ai-service (`/internal/cefr-profile`); only per-level counts cross the boundary; unreachable = `unknown`.
- AI content carries evidence the server wrote: `Lesson.content["provenance"]` is stripped from clients and rebuilt in
  `content_evidence`; review state is bound to a content hash, so any edit withdraws approval.
- Never save AI exercises into a published course. Importer/seed/crawl publish only through the gate
  (`--restore-published --reason` is the one disaster-recovery bypass).
- All admin lesson edits go through `_apply_lesson_update` (`routes/admin_courses.py`); editors send
  `expected_content_hash`, a stale save is 409 `lesson_changed`; `/content` keeps keys the client did not send.
- Admin writes are shape-checked by `exercise_shape_problems` (422 naming the exercise); `@validates("content")` derives
  `type` from `ui_type`. Other writers are reported by `scripts/audit_course_content.py`.
- `content_agent/item_rules.py` is the law, the prompt is a request; backend asks it through `/internal/content-lint`.
  Approval refuses until every `provenance.verification.flags` entry is acknowledged. Human review is not optional.
- Pair types: `options` = all keys then all values; `correct_answer` = `"k1:v1, k2:v2"` with separator `", "`.
- `arrange_the_sentence`: `options` is the shuffled bank, the answer is never an option; use `arrange_bank_matches()`/`arrange_tiles()`.
- Never emit `image_based_choice` (no asset pipeline). Matching widgets shuffle the right column by `exercise.id`.

## Content ETL and LLM callers

Reasons and real-data findings: `docs/runbooks/course-content-pipeline.md` → *Content ETL, Groq and reference corpora*.

- `ai-service/api/services/content_etl/` produces vocabulary/pronunciation records, **never lessons**. A dataset is on
  only when its ref/version **and** sha256 are pinned; CEFR-J stays unpinned (commercial licence).
- Shape every fixture like the real artifact, not like the parser.
- `content_agent_apply.py` is the only path that builds course → unit → lesson with exercises; courses land unpublished.
- LLM generators fall back to templates on any error: check the wording of a job before trusting it.
- Every Groq request carries `reasoning_effort: "none"` through `_qwen_reasoning_overrides` (`trace_cag/llm_client.py`):
  route through `_throttled_post_json` or spread it by hand (`ai-service/tests/test_architecture_guards.py`, which
  also freezes the routes that touch Mongo directly: a new one fails).
  Generation (`CONTENT_AGENT_GROQ_MODEL`, `EXERCISE_GEN_MODEL`) keeps reasoning on with `response_format: json_object`.
- Never set `GROQ_MODEL` to a compound model. Gemini is unset on prod: Groq failing means no second provider.
- Groq free tier: run batch generators at `--concurrency=2 --delay=6`; `--regenerate` overwrites only after `sanitize_exercises` passes.
- Seeds choose the words, references only fill gaps: jobs need a labelled source (`require_labelled_source`); enrichment
  never replaces an admin's definition and records each borrowed field in `lineage.enrichment`.
- A new adapter version gets its own snapshot key (`"<version>+a<N>"`); run `sync` once after deploying.
- IELTS papers are generated from pinned passages, never copied; below 40 survivors the paper is refused; reading only.
- Do not resurrect the deleted `flutter-app/data/crawler/` as a course source.

## TRACE-CAG learner knowledge graph and concept cards

Design: `docs/TRACE_CAG_PIPELINE.md` §12 and §30; reasons and numbers: §31.

- Shared concepts in Kuzu, per-learner state in `LearnerConceptState`; they meet per request (`_load_learner_concept_overlay`).
- `forgetting_risk` = `1 - R(t)` with the backend's FSRS constants; `prerequisite_readiness` defaults to 1.0.
- `tracecag_turn_metrics` never holds text (`tests/trace_cag/test_learner_kg.py`).
- Concept cards: `TRACECAG_CONCEPT_CARD_MODE` defaults to `shadow`; only `status == "approved"` is ever served, and only
  `root_cause` or `question` hits (`CardLookup.servable`). Card keys come from the closed set `card_concepts()`.
- A served card is additive (`render_card_context`); a turn that served a card never writes L0 (`cache_write_allowed`).
- The question mapper reuses chat's MiniLM singleton and `ctx.query_vec`; never load a second model. Thresholds come
  from `scripts/calibrate_question_mapper.py`; every outcome records a `card_reason`.
- `scripts/build_concept_cards.py` is dry-run unless `--write` (spends quota); an approved card is never rebuilt.
- The preferred-name rule lives in `learner_card.py`; the prompt uses `Preferred name: X` exactly.

## ai-service runtime

Reasons and incident numbers: `docs/TRACE_CAG_PIPELINE.md` §31.

- Every optional subsystem in `lifespan` (`api/main.py`) catches its own failure; Mongo stays the one fatal dependency
  (`test_main_lifespan.py::test_every_optional_subsystem_catches_its_own_failure`, `test_mongo_remains_the_one_fatal_dependency`).
- `MAX_MEMORY_MB` is the model budget (sum of `estimated_memory_mb`), `process_limit_mb` the process guard; one MiniLM per
  process (`get_shared_sentence_transformer`); cache candidate vectors, never queries; texts over 2000 chars are not kept.
  Those vectors are saved at shutdown and loaded at startup (`MINILM_VECTOR_CACHE_PATH`, `data/cache/`, empty = off;
  refused for another model id/path, never unpickled), so the first `/recommendations` after a deploy does not re-encode.
- Spool delivery (`SpoolForwarder`): 401/403/404 park and hand the attempt back; 400/422 `dead` at once; 5xx/429/timeout
  back off, `dead` after `MAX_DELIVERY_ATTEMPTS`. Only `delivered_at` and `dead_at` carry a TTL.
- Learner state needs `LEARNER_STATE_MODE` (ai) and `LEARNER_STATE_ENABLED` (backend) agreeing, plus a byte-identical
  `LEARNER_STATE_INTERNAL_TOKEN` and audience.
- Every chat turn (Lexi chat/stream, `/chat/messages`, topic messages/stream, each duplex voice turn in `stt.py`)
  charges `enforce_llm_quota` (`api/core/quota_guard.py`): the endpoint's abuse ceiling first, then the Free cap, one
  shared counter `llm.free_tier` (premium skips it; a Free-cap 429 carries `detail.reason = "free_daily_limit"` and
  `retry_after`, seconds to the UTC reset). `/voice/ticket` only checks the cap (`ensure_free_cap_available`); suggest
  replies and visualize have their own small Free limit (`enforce_llm_aux_quota`). Charge after ownership and validation.
  **A chat turn is never resent**: no `ApiClient` retry for those POSTs (`isRepeatablePost`), no queue on a 429, and
  the stream's non-stream fallback only when no response arrived (`LexiStreamAccepted` marks the 200). A route reaching
  an LLM without the guard needs an `LLM_QUOTA_EXEMPT` reason (`test_every_route_reaching_an_llm_is_classified`).
- Ollama is a fallback only with `OLLAMA_ENABLED` (default off, prod off): `generate_node` and `/ai/translate` go Groq →
  Gemini / empty, never dial an Ollama URL (`test_ollama_is_never_dialled_when_disabled`). `llama-cpp-python` lives in
  `requirements-local-llm.txt`, never the lockfile, and is imported only inside functions (`test_llama_cpp_is_only_imported_lazily`).
- Warm-up triggers (`/warmup`, `/api/v1/warmup`, `/api/v1/ai/warmup`) need `verify_admin_api_key`
  (`test_warmup_routes_require_the_admin_key`); health routes give anonymous callers status only, details with `X-Admin-Key`.
  `/ai/trace-cag/analyze` takes the profile from the backend learner card; a supplied one only with `use_supplied_profile`, run with no user id, uncached.
- Every ai-service answer the app reads declares its shape: `**answers(Model)`, or `**event_stream(Done)` for a stream
  (`api/models/app_contract.py`), so CI sees a removed field (`tests/test_app_contract.py`).
- Run the ai-service suite in slices: `tests/` minus big dirs, then `tests/stt`, `tests/trace_cag`, `tests/benchmark`,
  `tests/load`, `tests/content_etl`. Pin any setting a startup branch keys off (`Settings` reads `ai-service/.env`).

## Python Environment

`cd backend-service && source venv/bin/activate`; `cd ai-service && source venv/bin/activate` (prod and CI:
backend 3.13, ai-service 3.11). `requirements.lock` holds runtime packages only; test and lint tools go in each
service's `requirements-dev.txt`.

## Seed Run Order

`seed_courses_directly.py → seed_analytics.py → seed_demo_data.py → seed_questions.py` (expected: 109 users, 1614 daily
activities, 98 questions). The 15 large courses live in `backend-service/content/courses/*.json`; the DB is the source of
truth since. After any course seed run `scripts/audit_course_content.py`, `generate_exercises_ai.py`,
`audit_course_content.py --fix-counters`. Details: `docs/runbooks/course-content-pipeline.md`.

## Workflow — branches, PRs, releases

Full text in `docs/operations/WORKFLOW.md`. `dev` is the trunk **and production**: a merge deploys.

- **One flow for every change**, a one-line UI fix included:
  1. **The main checkout (`LexiLingo/`) belongs to the owner.** Only read it, and `git merge --ff-only origin/dev` when
     `git status` is clean. Never edit, format, check out, restore, stash, reset or `read-tree` files there.
  2. **Every Claude change gets one worktree and one branch** named after the request:
     `git fetch origin && git worktree add ../LexiLingo-wt/<slug> -b <type>/<slug> origin/dev`.
  3. **One request = one PR.** Small UI fixes asked for together may share it. Test what you touched; CI runs the rest.
  4. **Push, PR, wait for CI, merge, follow the deploy, report.** "commit only" / "chưa PR": commit, do not push, give the path.
  5. **After the merge** remove the worktree and the local branch.
  6. **Shipping the owner's own edits**: copy exactly those files into a worktree and list them; ask about anything that looks like a leftover.
  7. **Never rebuild a branch from a whole-tree checkout of an older commit**; rebase or apply `git diff <base>..<tip>`.
     Force-push is denied: a branch gitleaks flags is replaced by a fresh one-commit branch + new PR.
- No direct pushes to `dev` or `main`, no hotfix branches.
- PR title = squash commit = release-notes line: `type(scope): subject` (`feat fix perf refactor docs test chore ci build style revert`).
- Fill the PR template's **Deploy impact**. Compose, `gateway/` and `.env.production*` need `scripts/deploy-one-shot.sh`.
- **Claude may merge its own PRs** once every check is green (none failing or pending) and GitHub reports it mergeable.
  Never bypass a check, never admin-override, never merge someone else's PR. Follow CD and auto-deploy, check prod health.
  Compose, `gateway/`, env, `deploy-one-shot.sh` and prod data changes still need confirmation first.
- Releases only when asked: `scripts/release.sh patch|minor|major`; never bump versions by hand (`scripts/check-versions.sh`).

## Error monitoring

Backend, worker and ai-service errors are grouped in Redis then Postgres and mailed as a digest plus spike alerts; the request path never touches the DB. How it works, the settings and how to mute a group: `docs/operations/ERROR_MONITORING.md`.

## Production Deploy — hard rules

Prod is the LXD container `lexilingo` on the shared OVH VPS (`ovh-vps`), at `/opt/lexilingo`, branch `dev`, docker-compose
with `--env-file .env.production --env-file .env.production.secrets`. How auto-deploy works and the legacy local-build
path: `docs/operations/AUTO_DEPLOY.md`.

- Backend and ai-service deploy themselves from GHCR `sha-<sha>` images (`lexilingo-auto-deploy.timer`); never build on the VPS.
- The VPS checkout is **config and data**: uploaded media and `ai-service/data` are bind-mounted from it. Never delete or
  reset it; move those mounts first.
- For anything auto-deploy does not cover, use `./scripts/deploy-one-shot.sh` (never builds; `--bootstrap-local-build`
  only on a fresh host; `scripts/tests/test_deploy_one_shot.sh`). Rollback = restore `image-tags.env.pre-<ts>` from `.deploy/`.
- Never create a container or snapshot on the prod VPS without a fresh backup and a quiet window (`docs/operations/CAPACITY.md`).

These three mistakes took ai-service down on 2026-08-14 and destroyed the
rollback image. Each is banned on its own:

| Never | Why | Instead |
|---|---|---|
| `--force-recreate` | Destroys the running container *before* the replacement is proven. When the new one failed to start, nothing was left serving. | plain `up -d`; compose recreates only on real change |
| `timeout N …` around a build | The `llama-cpp-python` wheel takes 15-30 min on 2 vCPU. `timeout 240` cancelled it mid-layer, leaving the `:latest` tag pointing at nothing — the rollback image was gone. | no timeout; run detached and poll |
| A long build in a foreground SSH command | The pipe broke mid-build and killed the remote process; the image built but the container never swapped. | `setsid nohup … > /tmp/deploy.log 2>&1 < /dev/null &`, then poll the log |

- Never pipe a build through `| tail -N`; log to a file and tail the file.
- On a locally built host: tag `:rollback` before touching a live service, and build then `up -d` as separate steps.

## Backup & Restore

User data lives in postgres and mongodb only; Redis is cache and is not backed up. Policy, schedule and reasons:
`docs/operations/BACKUP_RESTORE_POLICY.md`.

- Back up with `./scripts/backup-prod.sh`, prove with `./scripts/verify-backup.sh`, restore with `./scripts/restore-prod.sh`.
- Restore verifies before it destroys; never pass `--skip-safety-dump` unless restoring *from* a safety snapshot.
- A dump is not a backup until restored: the weekly verify restores postgres **and** mongo (`VERIFY_MONGO_COLLECTIONS`).
- Size floors are per store and relative (under 50% of the previous good backup fails).
- `OnFailure` goes in `[Unit]`; check with `systemctl show -p OnFailure --value <unit>`.
- MongoDB runs with `--auth`; ai-service connects as `MONGO_APP_USER`; secrets live in `.env.production.secrets`.
- Media and `ai-service/data` are not in the dumps; the off-box copy is the Mac (`scripts/pull-backups-to-mac.sh`, `~/Backups/lexilingo/LAST_RUN`).

## Moving to a new server

Runbook and the inventory of what a server holds outside git: `docs/operations/SERVER_MOVE.md`.

- The Mac copy is the source: `scripts/pull-backups-to-mac.sh` keeps the dumps, media, `ai-service/data` and
  `server-state/` (env, secrets, firebase key, `/var/lib/lexilingo`, alert hooks, ETL and model volumes, edge vhost,
  owners). Trust it only when `~/Backups/lexilingo/LAST_RUN` says `status=ok`.
- Host laid out like ovh-vps: `scripts/server-host-lxd.sh`. Then `scripts/server-push.sh <host> [--lxd lexilingo]`, then
  on the box `server-setup.sh --rehearsal` (no reminder worker, no timers), and without the flag for the real move.
- Anything new kept on the server outside git (a unit, a file in `/var/lib/lexilingo` or `/etc`, a volume, a bind
  mount) goes into `pull_server_state` and `server-setup.sh`, or a move loses it.
- Two servers never run the reminder worker, auto-deploy or backups at the same time.

## Testing

Lessons behind these rules: `docs/ARCHITECTURE.md` → *Testing lessons*.

- Backend: `pytest` from `backend-service/`. Flutter: `flutter test` from `flutter-app/`. AI integration: `pytest tests/trace_cag/`.
- Give each pytest run its own database: `TEST_DATABASE_URL=postgresql+asyncpg://…/lexilingo_<name>_test` (must end in `_test`).
- Patch with `autospec=True`; a mock must not be more permissive than the real callee.
- Money, XP and evidence writes get DB-backed tests, not MagicMock suites.
- A package change is built before it merges ("Flutter Analyze & Test": `pub get --enforce-lockfile`, web build, APK on
  `pubspec.*`/`android/` changes). The iOS app is built and opened on a simulator
  when `pubspec.*`, `ios/` or `integration_test/` change ("Flutter iOS Boot Test", not a required check yet).
- The production backend image must start in CI: "Backend Image Starts" (`scripts/ci/smoke_backend_image.sh`) runs the API and
  both workers with the commands and health checks of `docker-compose.yml`. A new required setting goes into its env block.
- A new partner path goes into `tests/test_integration_partner_routes.py` or `EXTERNAL_ONLY` with a reason.

## Flutter

Incidents behind these rules: `docs/ARCHITECTURE.md` → *Flutter rules and the incidents behind them*.

- Reuse `flutter-app/lib/core/` before writing your own: `showConfirm`, `ViewStateBody`, `PaginatedListController` +
  `PaginatedListView` (`PageFetcher`), `DebouncedSearchField`, `FilterChipBar`/`SegmentedTabs`, `StatCard`, `StatusPill`,
  `AppTextField`, `unwrapEnvelope`/`extractPage`. Tokens: `AppSpacing`, `AppRadius`, `kMinTapTarget`, `context.status`, `AppTextRoles`.
- A new `Card(`, `BoxDecoration(` or `showModalBottomSheet(` under `flutter-app/lib/` needs a line in
  `flutter-app/docs/ui/learner-tactile-style-inventory.json` (`learner_surface_inventory_test.dart`).
- `locale_keys.g.dart` is hand-appended on `dev`; never regenerate it. Keep all 7 UI locales.
- Admin mobile (`features/admin`): no delete, bulk, file-upload or money actions (link to web admin); permissions via
  `AdminPermissions` (UI only); no admin login: it borrows the learner session (`LearnerSessionStore`); exit never logs out.
- One reset point: `UserSessionSync`. A root provider with per-user data gets `reset()` and is registered through
  `UserSessionSync.provider<T>()`; one without goes on the allowlist with a reason (`user_session_sync_guard_test.dart`).
  Stateful GetIt singletons go into the guard's hand-kept list and `_resetServices`.
- An account switch is a sign-out: same reset and `AccountDataCleaner` before `afterSignIn`.
- Every async load that writes provider state checks `ResetEpoch` after each `await`; drop a late response, never re-queue it.
- Storage: a server-data cache is deleted on logout (`AccountDataCleaner`); device-only data is keyed
  `UserScopeService.scopedKey(...)`; legacy global values are claimed once by the first signed-in user.
- Web has no persistent sync queue: pending words stay per user until `quick-save` accepts them; never flush under another account.
- Never show a balance as 0 before it is known (`GamificationProvider.wallet` is null until loaded). The backend does not
  cache `/gamification/wallet` or `/achievements/me`.
- Badge images resolve via `resolveBadgeImage` (asset → `/media/...` → absolute URL → placeholder); `badge_icon` pins `@main`.
- Every read that decides a write uses `freshPreferences()`; queues re-read after each request and remove only what was
  sent (`test/guards/multi_tab_storage_guard_test.dart`).
- `ApiClient` resends a POST only when its handler is safe to repeat (`core/network/repeatable_posts.dart`); a new POST is
  classified there or in `test/guards/repeatable_posts_guard_test.dart`.
- `refreshBackendToken` is the only caller of `/auth/refresh` (guarded); in admin web the one caller is `tryRefreshToken`.
- `StartupSplash` covers the apps while they start and load underneath; it leaves after the intro **and** `markAppReady`. Start-up
  work that navigates goes in `_startUiServices`, never a post-frame callback in `main` (no navigator yet) (`startup_splash_test.dart`).
- The web plays the same animation as a video in the page (`web/splash.js`), up until `markAppReady`; never draw it by script (`main.dart.js`
  blocks the page). A changed file gets a new hashed name (`render_web_video.sh`). Start-up files are preloaded through `data-rel` links in
  `index.html`, only after `main.dart.js` has arrived (`test/web/index_html_test.dart`).
- A screen opened from several places is built through `DeferredScreens` (`core/navigation/deferred_screens.dart`), never directly: a direct
  constructor puts it in `main.dart.js`, which blocks a phone before the first page. `version_web_chunks.py` fails the build above `MAX_MAIN_BYTES`.
- Flutter's own texts and dates come from `appDelegates(context)`, never `context.localizationDelegates` or `initializeDateFormatting`
  (they bring about 80 languages); after an intl upgrade run `tool/generate_date_symbols.py` (`app_localization_delegates_test.dart`).
- The web CSP blocks inline and unlisted scripts: a plugin that injects one needs a same-origin file like
  `web/firebase_loader.js` (`test/guards/web_csp_guard_test.dart`), never `'unsafe-inline'`.
- Size every bundled image for where it is shown (`test/guards/bundled_asset_size_test.dart`). No endless decorative `repeat()` on a long-lived page.

## MCP Tools (use BEFORE grep/read)

Prefer the code-review-graph tools: `semantic_search_nodes` over grep, `get_impact_radius` over manual import tracing,
`detect_changes` + `get_review_context` for review, `query_graph` for callers/callees/tests.

## Code Style

- No comments unless the WHY is non-obvious
- No docstrings beyond a single short line
- Flutter: `Theme.of(context)` tokens only — never hardcode colors or sizes
- Python: type hints on all function signatures
- Async Python: `async def` + `await` everywhere in service/handler layer
