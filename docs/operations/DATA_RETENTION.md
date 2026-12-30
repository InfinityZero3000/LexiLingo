# Data retention — what grows without bound, and what must move before it can be pruned

Status: **implemented 2026-12-28 as one rule per table in `services/retention_service.py`** (beat `prune-old-rows`, 04:30
UTC), except the tables kept on purpose (sections 5 and 13-17).
Deletion is **on** since 2026-12-29 (`RETENTION_DELETE_ENABLED` defaults to true). To stop it, set the variable to `false`
in `.env.production` and recreate the worker: the task then only logs how many rows are past their window. A rule that
would touch more than 1,000 rows and more than 20% of its table is refused, and a refused or failed rule fails the task,
which reaches Ops Center and the error mail. A refused rule stays refused: check its window, then raise the limit in a
PR, and resolve the error group so the next one is mailed again. The sections below keep the analysis; where a window differs from the
proposal, this table wins:

| Table | What goes | Note |
|---|---|---|
| `learner_errors` | after 90 d | |
| `question_attempts` | answers of attempts started over 90 d ago | an answer holding a productive grade waits until that is cleared (180 d) |
| `lesson_attempts` | after 400 d | the activation funnel looks back 365 d; a pass with no `LessonCompletion` row is kept. An open lesson is resumed for 30 d, then starts again |
| `vocabulary_reviews` | after 180 d | |
| `game_sessions` | never finished: 14 d; `session_data`: 30 d after the end | the finished row stays (small): `games_completed` counts it, and a game that paid nothing has no ledger row |
| `notifications` | read 90 d, unread 180 d | |
| `activity_feeds` | after 90 d | |
| `content_quiz_attempts` | after 180 d | the XP ledger still refuses to pay the same quiz twice |
| `reminder_deliveries` | after 90 d | the dedupe key only matters on its own day |
| `mistake_notebook_entries` | all but the newest 1,000 of each learner | |
| `ai_answer_reports` | after 180 d | at most 20 new reports per learner and day |
| `audit_logs` | after 400 d | owner decision 2026-12-29; for a longer record, export the CSV in the admin audit page first |
| `api_cache_entries` | not refreshed for 400 d, never `books_quiz` | captions and news quizzes are declared fresh for a year; a book quiz is generated once per chapter and kept |

Facts below come from the code on `dev` as of 2026-12-09 (file:function given for every reader). Row counts per
action are what the code writes; no production volumes were measured for this document.

Every table in the schema must declare how it grows in `backend-service/app/core/table_growth.py`
(`catalog`, `bounded_per_user`, `rollup`, `pruned:<beat entry>`, `kept:DATA_RETENTION#<heading>` or `open:DATA_RETENTION#<heading>`);
`tests/test_table_growth_registry.py` fails for a table with no entry, a `pruned:` entry whose beat task does not
exist, or an `open:`/`kept:` entry whose heading is missing here. A new table that grows with usage gets a numbered
section below saying what must move before it can be pruned.

## Tables that already have retention (the pattern to mirror)

| Data | Window | Where | Why it is safe |
|---|---|---|---|
| `ExerciseAttempt` | 90 d | `app.tasks.skill_history.prune_exercise_attempts` (02:45) | write-only log; `SkillDailyStat` keeps one row per user/day/skill |
| `WalletTransaction` | 365 d | `wallet_retention_service` / `prune-wallet-transactions` (03:05) | balance and lifetime totals live on `UserWallet` |
| `product_events` | 90 d | `feature_processor.EVENT_RETENTION_DAYS`, `prune-product-events` (03:45) | recommender reads the newest 60 d |
| Refresh tokens | spent + 1 d grace | `app.tasks.auth_tokens.prune_refresh_tokens` (02:15) | rotation writes a row per refresh |
| Learner observations | payload 90 d, audit 365 d; pending/retry/dead rows never expire | `learner_state.cleanup_learner_observations` (02:30) | evidence still waiting to ship is kept |
| `admin_request_receipts` | none; one small row per keyed admin gift or wallet adjustment | `services/admin_receipts.py` | a row only matters while a client may still resend; safe to delete after a few days if it ever grows |
| `notification_campaign_recipients` | 90 d after the campaign ended | `app.tasks.notification_campaign.prune_campaign_recipients` | the totals stay on the job (`delivery_stats`); a retry only makes sense while the campaign is recent |
| Ops error counts | 30 d | `ops_errors.RETENTION_DAYS` | digest mail carries the history |

The shape to copy: a Celery beat task, deletion in batches of a few thousand primary keys with one commit per
batch (`PRUNE_BATCH_SIZE = 5000`, short statements on a 2-vCPU box), a `cutoff` in the result, and a precondition
that the long-term number already lives in another table.

Two things hold for every table below:

- All of them reference `users` with `ON DELETE CASCADE` (`audit_logs` uses `SET NULL`), so account deletion
  already removes a learner's rows; retention is about the learners who stay.
- A prune is a `DELETE ... WHERE <time> < cutoff`. **Only the indexes below make that cheap.** Tables with no index
  on their time column (`lesson_attempts`, `question_attempts`, `learner_errors`, `notifications`) need an additive
  Alembic migration (expand-only, `CREATE INDEX CONCURRENTLY` style) *before* the prune task ships, or each batch
  scans the table.

---

## 1. `question_attempts`

**Written:** one row per submitted answer in a lesson, `POST /learning/attempts/{id}/answer`
(`routes/learning.py`, the `QuestionAttempt(...)` insert). A lesson of N exercises writes N rows; a retried
question writes another. The heaviest per-action table after `exercise_attempts`: it stores `user_answer` and
`correct_answer` as text.

**Shadow-grade columns (2026-12-21):** `productive_grade` / `productive_graded_at` are cleared to NULL after 180 days by
`prune_productive_grades` (daily 03:20 UTC, 5,000 rows a batch, partial index `ix_question_attempts_productive_graded_at`);
the row and its `user_answer` stay under this section's own plan. What survives is `productive_grade_daily_stats`
(day, skill, CEFR level, outcome; counts and sums only), bounded by days, not by answers. Answers a human rated in the
label tool are snapshotted into `productive_label_items` at the first rating (`catalog`: they grow with admin labelling,
not with usage), so nothing needs exporting before a grade ages out; `prune_productive_grades` also clears
`answer_text` there 180 days after the learner wrote the answer (`answered_at`, not the rating) and keeps the scores, the grade snapshot and the labels.

**Readers (all scoped to one `lesson_attempt_id`, never a time range):**
- `routes/learning.py` start/resume: distinct answered `question_id`s of the open attempt.
- `routes/learning.py` answer: the previous row for the same question (one answer per question).
- `routes/learning.py` completion: every row of the attempt, last answer wins.
- Seed script only: `scripts/seed_empty_tables_and_crawl.py`.

**Totals elsewhere:** `lesson_attempts.score / correct_answers / hints_used / time_spent_ms / xp_earned`, plus
`LessonCompletion.best_score`; per-answer skill evidence goes to `exercise_attempts` (90 d) and the concept state.

**Proposed window:** 90 d for rows of a *finished* `lesson_attempt`, same as `ExerciseAttempt`. For an unfinished
attempt: close it after 30 d idle (`finished_at` set, `passed` false) and let it fall into the same rule.
No reader looks at a finished attempt's answers after completion.

**Move first:**
1. Unfinished attempts are resumable forever (`start` reuses an open attempt while `lives_remaining > 0`).
   Pruning answers of an open attempt would re-offer answered questions with the lives and score unchanged.
   So: the idle-close step above has to ship first, and the prune must join to `lesson_attempts.finished_at`.
2. An index on `question_attempts.created_at` (or prune through `lesson_attempts`, which has no time index either).
3. Deleting a `lesson_attempts` row cascades to its answers, so if `lesson_attempts` is pruned (section 2) this
   table follows for free; prune it separately only if `lesson_attempts` keeps its 365 d.

**Risk:** low. `user_answer` is learner free text, so a window is also a privacy property.

## 2. `lesson_attempts`

**Written:** one row per lesson start (`routes/learning.py`, `LessonAttempt(...)`; a resume reuses the open row);
updated per answer and at completion.

**Readers:**
- `routes/learning.py`: by attempt id and user, plus the open attempt of a lesson (`finished_at IS NULL`).
- `services/item_effects_service.py`: the user's open attempt (hints/lives items).
- `routes/challenges.py` daily quests: `xp_earned` and `time_spent_ms` summed for **today**.
- `services/lessons_completed.py: count_completed_lessons`: passed attempts, **all time** (a UNION with
  `LessonCompletion` and `UserProgress`, de-duplicated by lesson).
- `routes/analytics.py` admin funnel (`_funnel_conditions`: `lesson_started`, `lesson_completed`) — existence
  of any / any passed attempt, **all time**.
- `routes/analytics.py` course and lesson analytics: `avg(score)`, `avg(time_spent_ms)`, attempt/pass counts,
  **all time**, finished attempts only.
- `services/reward_reconciliation.py`: every passed attempt of one user, **all time**, to rebuild a missing
  ledger row (a repair tool run per user on demand).

**Totals elsewhere:** `LessonCompletion` (unique per user+lesson, `best_score`, `is_passed`),
`UserProgress` (status per lesson), `DailyActivity.lessons_completed`, the XP ledger.

**Proposed window:** 365 d for finished attempts; open attempts handled by the idle-close rule above.

**Move first:**
- `count_completed_lessons` and the funnel already fall back to `LessonCompletion` / `UserProgress`; confirm
  with a one-off query that no user has a passed `lesson_attempts` row without a `LessonCompletion` row (legacy
  data) before pruning, otherwise their completed-lessons count would drop.
- Admin analytics averages become "last 12 months". That is a visible change in `/admin` analytics; decide
  whether all-time is wanted (then a per-lesson summary table is needed, not this prune).
- `reward_reconciliation` can no longer rebuild ledger rows older than the window. Acceptable if the repair is
  only needed for recent drift; say so in its docstring when this ships.
- Time-column index (see above).

**Risk:** medium, because of the all-time readers above. Do it after `question_attempts`.

## 3. `learner_errors`

**Written:** one row per *wrong* graded answer, on every graded surface: `record_exercise_results_for_user`
(`services/exercise_evidence.py`, called from lessons, games, vocabulary, content quizzes and chat evidence) and per wrong
game item at completion (`routes/game_sessions.py`). Via `learner_error_service.record_learner_error`, best effort.
Stores `submitted_answer`, `correct_answer`, a JSON `context` (lesson/course/concept ids).

**Readers:** only `services/learning_eval_service.py` (learning-study withdrawal): it loads **all of the user's
errors** and deletes those whose `context.concept_id` starts with the `eval:` prefix. Nothing else reads the
table; the code says so itself (`proficiency.py`: "a column nothing reads yet").

**Totals elsewhere:** the same wrong answers are in `exercise_attempts` (90 d) and the concept state
(`LearnerConceptState`, observation events). The diagnosed `error_type` exists only here.

**Proposed window:** 90 d (same answers, same window as `ExerciseAttempt`); keep `error_type` aggregates if a
reader appears later (a monthly `(user, skill, error_type, count)` table) — none exists now.

**Move first:** a time-column index (only `user_id`, `source` and `(user_id, source)` are indexed). Optional but
worthwhile: filter the withdrawal's `eval:` errors in SQL instead of loading every row of the user; pruning also
shrinks that list.

**Risk:** low. Free-text answers make this the table where a window matters most for privacy. If the learning
study (`/learning-eval`) needs error history across its Pre/Post gap, check that gap is under 90 d first
(`docs/research/learning-eval-preregistration.md`); nothing in code reads it for analysis today.

## 4. `vocabulary_reviews`

**Written:** one row per flashcard/review submission (`crud/vocabulary.py: submit_review`, called from
`POST /vocabulary/review/{user_vocabulary_id}`). Six small columns; the highest-frequency per-learner table for an active reviewer.

**Readers:**
- `routes/vocabulary.py` review: `db.get(VocabularyReview, review_id)` — **idempotent replay** of a review the
  client already sent (offline queue), by primary key, any age; and "paid today" (`reviewed_at >= today`).
- `routes/challenges.py` daily quests: count of today's reviews.
- Tests and seeds only otherwise. No history screen, no admin report.

**Totals elsewhere:** `UserVocabulary.total_reviews / correct_reviews / streak / next_review_date / status`,
`DailyActivity.vocabulary_reviewed`, FSRS state in `LearnerConceptState`. `ease_factor_after` / `interval_after`
are frozen "for audit continuity" (comment in `submit_review`), not read.

**Proposed window:** 180 d. Readers need at most a day; the replay lookup needs "as long as a client can hold an
offline queue" (days), so 180 d is wide.

**Move first:** nothing. `reviewed_at` is indexed. Confirm the offline queue drops items older than the window
(the web queue is per-user pending words, not reviews).

**Risk:** low. A replay older than the window would be treated as a new review (one extra XP-eligible review at
most; the per-card daily payout rule still applies).

## 5. `xp_transactions`

**Written:** one row per XP award, through `record_xp_reward` (`services/xp_service.py`): lessons, vocabulary,
games, news/book/video/podcast chunks, challenge claims, achievements; plus `ranking_agent/apply.py`
(`achievement_batch`). A 0-XP row is still written when the daily cap is hit, because the row is the replay guard.

**Readers:**
- `xp_service.get_daily_xp` (today, capped sources) and `routes/challenges.py` content quests (today).
- `services/nurture_service.py` streak-risk: any row since the learner's local midnight.
- `routes/xp.py` profile: newest 20; content-activity: `days` up to 90 (the learner "Content" tab).
- `routes/admin_user_support.py`: count and newest N for support.
- **Every award:** the unique index `uq_xp_transactions_user_source_ref (user_id, source, source_id)` and the
  pre-check in `award_xp_transaction` / `record_xp_reward`. `source_id` is the article, video, game session,
  lesson attempt, achievement or review id, so this is what stops XP being earned twice for the same thing.
- `services/reward_reconciliation.py`: the **whole** ledger of a user must sum to `users.total_xp`
  (`ledger_total + candidate_total != account_total` aborts the repair).
- (`GET /xp/leaderboard` read it until the leaderboard moved to `LeaderboardEntry`.)

**Totals elsewhere:** `users.total_xp`, `DailyActivity.xp_earned`, `LeaderboardEntry.xp_earned` — but not the
per-source history, the dedup keys, or the reconciliation identity.

**Proposed window:** **none for now. Do not prune.** Deleting an old row re-opens its `source_id` (a news
article, video, achievement or lesson attempt could be paid again if the client replays it) and breaks the
ledger = balance identity the reconciliation tool relies on. Rows are narrow (one per award, not per answer).

**If size ever forces it** (decide at a row count, e.g. several million, not by age): either (a) partition by month
and archive cold partitions, keeping a permanent `(user_id, source, source_id)` key table for the dedup, or (b)
replace rows older than 400 d with one `archive_rollup` row per user carrying their summed amount (keeps the
identity), after copying the dedup keys. Both need the owner's sign-off; neither is a plain `DELETE`.

**Side finding (cheap, separate PR):** the model declares `source` indexed twice (`index=True` and
`Index("idx_xp_transactions_source")`, both in the baseline migration) and a single-column `user_id` index next to
`(user_id, created_at)`: write amplification on the hottest write path.

**Risk:** high if pruned naively; none if left alone.

## 6. `game_sessions`

**Written:** one row per game started (`crud/games.py: create_game_session`); updated on every attempt/resolve
(`session_data` JSON holds the sealed item list, per-item outcomes and power-up state for `protocol=2` sessions),
and at completion. Sessions that are started and never finished stay with their full `session_data`.

**Readers:**
- `routes/game_sessions.py`: by session id (and user) while a session is open or being completed.
- `services/achievement_checker_service.py`: `count(*)` of the user's sessions with `completed_at` set and
  `xp_awarded` true, **all time** (`games_completed` achievement progress).
- `services/reward_reconciliation.py`: all awarded sessions of one user, **all time**.
- No history list or admin report.

**Totals elsewhere:** the XP ledger has one `source='game'` row per awarded session (`source_id` = session id);
`UserAchievement` holds what is already unlocked.

**Proposed window:** abandoned sessions (`completed_at IS NULL`): 14 d. Completed sessions: strip
`session_data` (set to NULL) after 30 d; the row stays.

**Not deleted:** `games_completed` counts finished games, including those that paid no XP. Only paid games have a
ledger row, so reading the ledger instead lowered 14 learners' counts (2026-12-28). A round completed with no
answer and no XP keeps `xp_awarded` false and is not counted.

**Risk:** low.

## 7. `audit_logs`

**Written:** mostly admin actions, plus account events (a row per time-zone change, Apple sign-in links): one row per successful admin write request (`AdminAuditMiddleware`), plus admin
logins and refusals (`routes/auth.py: _audit_admin_login`) and explicit `record_admin_action` calls. Volume tracks
the number of admins, not learners. Rows carry `ip_address`, `user_agent` and a `details` text with emails.

**Readers:** `routes/rbac.py` audit-log list, filters, CSV export (up to `_CSV_MAX_ROWS`) and the dashboard's last
10. Filters by date range, action, resource, user; `details`/`resource_id` free-text search is `ILIKE` (a scan).

**Totals elsewhere:** none; the log is the record.

**Window:** 400 d (13 months), then deleted. The reason is privacy, not growth: the rows outlive the account (`user_id`
is `SET NULL` on deletion) and hold IP, user agent and email. There is no automatic archive on purpose, since one would
keep that personal data after the window. The admin audit page exports CSV by date range (10,000 rows a file). The oldest
row on production is from 2026-07-04, so nothing is due before August 2027.

**Risk:** a deletion here is a compliance decision, not a performance one. Lowest priority.

## 8. `activity_feeds`

**Written:** by `services/social_feed.py` only: XP level ups, unlocked badges, streak milestones and weekly league
places. Badges granted in bulk by the ranking agent write none, so one run cannot flood the feed.

**Readers:** `GET /gamification/feed` (`SocialCRUD.get_activity_feed`): newest first for the user and the people
they follow, `limit <= 50` with `offset`, no date filter.

**Totals elsewhere:** `LeaderboardEntry` (`league`, `is_promoted`, `is_demoted`) holds the same fact per week.

**Proposed window:** 90 d.

**Move first:** nothing. `created_at` is indexed.

**Risk:** very low; deep pagination loses entries older than the window.

## 9. `notifications`

**Written:** the in-app inbox: nurture emails/pushes (`nurture_service`: D1, D3 once, streak-risk daily, weekly
summary), vocabulary reminders (`reminder_service`), starter reward, "new follower" (`routes/gamification.py`),
admin gift messages (`user_management`). Up to a few rows per active learner per day.

**Readers:** `routes/notifications.py` list (`limit <= 100`, `offset`, newest first, no date filter), mark read,
delete one / delete all. `nurture_service` reads **today's** nurture rows (daily send budget) and the dedupe key
for the current period.

**Totals elsewhere:** none needed. Dedupe keys are per day or ISO week; D1/D3 are one-shot but only eligible 24-96 h
after signup, so an old row cannot cause a re-send.

**Proposed window:** read notifications 90 d, unread 180 d.

**Move first:** an index on `created_at` (only `user_id` and `(user_id, is_read)` exist). The unique
`(user_id, type, dedupe_key)` index is the only constraint; it needs no change.

**Risk:** low. Visible effect: very old inbox items disappear; a learner can already delete them all.

## 10. `content_quiz_attempts`

One row per (user, news/book quiz key) with the answers JSON (`routes/content_quiz.py`), so it grows with every quiz a
learner opens. Not yet analysed: confirm what reads it besides the quiz routes and whether finished rows can lose `answers` after the XP is paid.

## 11. `reminder_deliveries`

One row per user, channel and reminder period (`reminder_service`, UNIQUE `dedupe_key`), so it grows with active learners x days.
Only the dedupe key for the current period is read; an old row can go once its period has passed. Not yet analysed beyond that.

The word of the day adds one row per learner and day (`reminder_type = word_of_day`), its claim against a second push.

## 12. `mistake_notebook_entries`

A learner's captured wrong answers (question, selected and correct answer text) from quizzes, games, reading and voice
practice (`mistake_notebook_service`); no per-user cap found. The learner-visible list is the reader, so a cap or window
is a product decision first.

## 13. `ielts_attempts`

One row per IELTS sitting with `answers` JSON. Learner-visible history, so a window is a product decision.

## 14. `ielts_gradings`

One row per graded writing/speaking part, holding the learner's `submission_text` (free text, so a window is also a privacy property). Follows `ielts_attempts` (FK).

## 15. `level_exam_attempts`

One row per promotion-exam sitting; rate-limited by the cooldown after a failed or lapsed sitting (24 h, 72 h, then 7 days in a row), so growth is slow.
The `sections` question ids are also the 30-day no-repeat record (`seen_question_times`), so keep at least 30 days.
`sections` and `answers` carry the paper snapshot; the result and certified level live on `users`.

`retry_at` is fixed when a sitting closes. `exam_item_exposures` holds one row per question shown (at most 10 per sitting):
shown, answered, correct, and the hash of the text shown. It is the calibration data for adaptive testing, so it is kept.

## 16. `level_assessment_tests`

One row per placement test (retakes allowed), with per-skill scores. Slow growth; `users.level` and `certified_level` hold the outcome.

## 17. `user_level_history`

One row per level change (`initial`, `promotion`, `self_set`). Tiny and slow, but a learner who toggles their working
level adds a row each time; no cap.

## 18. `api_cache_entries`

Third-party response cache keyed by API, topic and date (`news:en:technology:2026-02-24`); expiry is only a freshness check, rows are
never evicted. Grows with days, not learners. A prune of entries older than their `db_ttl` x N is safe, since a miss refetches.

---

## Priority

| # | Table | Proposed window | Must move first | Effort | Why this order |
|---|---|---|---|---|---|
| 1 | `learner_errors` | 90 d | time index | small | write-only, free-text answers, written on every graded surface |
| 2 | `question_attempts` | 90 d (finished attempts) | idle-close of open attempts, time index | small-medium | per-answer volume, resume rule is the only trap |
| 3 | `game_sessions` | abandoned 14 d; strip `session_data` 30 d | — | medium | bulky JSON on rows nobody reads again |
| 4 | `vocabulary_reviews` | 180 d | none | small | no reader older than a day; index exists |
| 5 | `notifications` | read 90 d / unread 180 d | time index | small | user-visible inbox, steady growth |
| 6 | `activity_feeds` | 90 d | none | trivial | tiny, one writer |
| 7 | `lesson_attempts` | 365 d | legacy-completion check, analytics decision, time index | medium | all-time analytics and reconciliation readers |
| 8 | `audit_logs` | 400 d | done | medium | privacy, not capacity |
| 9 | `xp_transactions` | **do not prune** | rollup + permanent dedup keys | large | the dedup guard and the balance identity |

Suggested sequencing: 1, 2 and 4 can share one PR shape (a `retention_service` per table next to
`wallet_retention_service`, a beat entry between 02:15 and 03:45, a test that seeds rows either side of the cutoff
and asserts both the deleted and the kept set). 3 and 7 each need a reader moved first and should be their own PRs.

## Bounded growth rules (from CLAUDE.md)

_Moved verbatim from `CLAUDE.md` on 2026-12-24: CLAUDE.md keeps the rule, this keeps the reason. Bracketed numbers are line ranges of `CLAUDE.md` at commit `c7bb6abf`._

[190-202]

**Data growth is bounded on purpose:**

- Tables with no retention yet (`question_attempts`, `learner_errors`, `vocabulary_reviews`,
  `xp_transactions`, `lesson_attempts`, `game_sessions`, `audit_logs`, `activity_feeds`, `notifications`):
  readers, proposed windows and what must move before pruning are in `docs/operations/DATA_RETENTION.md`.
  `xp_transactions` is the dedup guard and the balance ledger — never prune it with a plain DELETE.
- `ExerciseAttempt` is a write-only detail log. Nothing reads it back; it is
  pruned after 90 days by `app.tasks.skill_history.prune_exercise_attempts`.
- `SkillDailyStat` is what survives — one row per (user, day, skill), merged
  with an UPSERT, so a day costs at most six rows however much someone
  practises. Read history from here, not from the attempts table.
- `UserSkillScore.trend` reads `score_7d_ago`/`score_30d_ago`, which nothing
  wrote until `snapshot_skill_scores` ran weekly. Two columns, no history table.

[210-214]

- `WalletTransaction` is gem *history*, pruned after 365 days
  (`wallet_retention_service`, beat `prune-wallet-transactions`). The balance and
  lifetime totals live on `UserWallet`, so pruning changes no number. The only
  backward read is the referral daily cap (today's rows). Before a new feature
  dedups on old wallet rows, move that dedup to its own table.
