# LexiLingo — Claude Code Project Instructions

## Project Overview

Language learning app (Duolingo-style). Stack:
- `flutter-app/` — Flutter mobile, Provider state management, Clean Architecture
- `backend-service/` — FastAPI + SQLAlchemy async (PostgreSQL)
- `ai-service/` — Python AI/ML (sentence-transformers, Whisper STT, TRACE-CAG pipeline)
- `admin-service/` — React admin dashboard
- `gateway/` — API gateway. **nginx** is what actually runs: `docker-compose.yml`
  mounts `gateway/nginx/`. The `gateway/kong/` and `gateway/apim/` configs are
  not referenced by any compose file or deploy script.
- `mcp-server/` — Custom MCP server for LexiLingo tools

## Architecture Rules

- Flutter: Clean Architecture — `data/` → `domain/` → `presentation/`. Never import presentation from domain.
- Backend: async-first — all DB calls use `await`, never sync SQLAlchemy.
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
| `backend-service/scripts/generate_ielts_paper.py` | Original IELTS Academic Reading drafts from the pinned open-licence passages in `ielts_passage_manifest.json`; pure rules in `app/services/ielts_paper_builder.py` |
| `flutter-app/lib/features/learning/presentation/screens/learning_roadmap_screen.dart` | Duolingo-style zigzag roadmap |
| `ai-service/api/services/trace_cag/` | TRACE-CAG multi-hop reasoning pipeline |

## DB Models — Non-obvious Constraints

- `VocabularyItem.part_of_speech` → `PartOfSpeech` enum (lowercase: `noun`, `verb`, …)
- `VocabularyItem.difficulty_level` → `DifficultyLevel` enum (uppercase: `A1`, `A2`, …)
- `GrammarItem.content` → Text (not JSON); `examples` → JSON list
- `GameWord.cefr_level` → plain String (`A1`–`C2`)
- `TestExam.question_ids` → JSON list (populated at runtime)
- `VocabularyItem`: unique `(lower(word), part_of_speech)` and `(lower(word), md5(definition))` (placeholders excluded): one sense = one card, whatever its label. Bulk imports (sync_vocabulary, admin bulk-import) go through `vocabulary_import_gate.import_gaps`: complete (POS, level, IPA, definition, example, 6 glosses + 6 translated definitions) or not written, with a warning. Only deck rows (`scripts/categorized_words_final.json`) create cards: a kaikki/wiktionary-only candidate is `unreviewed_reference` (their first gloss was the rare or slur sense for ~half of 268 prod cards on 2026-12-22). A word deleted on prod must also go into `scripts/vocabulary_exclusions.json`, or the next import recreates it; a deck row fixes a DB sense only through `replaces` (the old definition). Senses are reviewed in rounds (`enrich_vocabulary_deck status` / `plan --kinds sense`, rows marked `sense_checked`); run `sync_vocabulary --apply` on prod after each merged round, before the next.
- bcrypt: use `import bcrypt; bcrypt.hashpw(...)` directly — passlib has a 4.x bug

## Learner Signal Pipeline — where practice becomes data

Every learner-model term (ranges, owners, readers, easy-to-confuse pairs) is defined in `docs/LEARNER_MODEL_GLOSSARY.md`.

Two engines model the learner. **Only server-graded objective evidence moves skill scores,
profile totals/accuracy, learner errors and lesson concept evidence.**
Unverified activity (a self-graded flashcard's skill credit, chat turn scores, client-reported
`/proficiency/record-exercises` results, on-device pronunciation, anything speaking or writing)
counts as activity only (`SkillDailyStat.attempts`, read by daily quests and voice achievements,
like XP; correct/score/difficulty stay 0 for it). A flashcard self-grade schedules its concept
through `crud/vocabulary.py` outside `record_exercise_results_for_user`. Chat observations
are stored with `source="chat"` and `apply_observation_event` marks them applied without
writing `LearnerConceptState` or changing the review date. A self-grade updates stability and
the review date without changing mastery (`SCHEDULE_ONLY_FORMATS`, `delta-fsrs-v5`), so
"mastered" cannot be reached by pressing Easy. Speaking and writing are **not measured** (`UNMEASURED_SKILLS`): nothing on the server
grades them, so no score is written, required or shown. Migration `f7a8b9c0d1e2` deleted the old rows (daily attempts kept, graded columns zeroed). Progress is XP (effort) and the certified
level (server-graded exam). The one filter is `is_objective_evidence` in
`record_exercise_results_for_user`; a new graded surface must be server-graded to pass it:

| Engine | Table | Written by |
|---|---|---|
| CEFR skill scores | `UserSkillScore` | `record_exercise_results_for_user` (`services/exercise_evidence.py`) |
| Delta-rule + FSRS schedule | `LearnerConceptState` | `record_concept_observation` (`services/learner_state.py`) |

**The scheduler is FSRS; the mastery update is not BKT.** `ALGORITHM_VERSION`
is `delta-fsrs-v5`. Retrievability, interval and the spacing bonus follow FSRS
properly, but mastery moves by a delta rule with no transition probability and
no slip/guess — do not assume Bayesian properties. Guess noise is handled by
scaling observation confidence through `FORMAT_CONFIDENCE` (a correct
four-option answer is worth less than a typed one), so pass `question_format`
wherever the format is known.

**v4 stopped rewarding cramming.** v3 multiplied mastery by R(t) before every
update and counted an answer seconds after the last one as full evidence: ten
correct answers in five minutes reached 0.95 and an 11-day interval, the same ten
on schedule over 63 days 0.71. In v4 mastery is what was learned and forgetting
lives in R(t) only; a correct answer counts by `_spacing_weight` (15% right after
the last, 100% once due), a wrong one always in full. **`eval:` concepts stay on
v3** (`algorithm_for`) because the study is pre-registered on it; anything that
replays `evolve_state` must pass `algorithm=algorithm_for(concept_id)`. Rows keep
the version that last wrote them, so mixed versions in one table are expected.

**Scoring rules that exist because each was once wrong:**

- Skill score moves **one EMA step per exercise**, never one per batch — News
  quizzes post in batches and Book quizzes post per answer, and a per-batch
  step made the same practice worth 2.4× more when sent separately.
- A skill with no score starts from the **floor of the learner's current
  level**, not from the first answer. Skipping that made one correct answer
  score 100/100.
- The exercise's own `score` is the target; `is_correct` is a label for
  accuracy stats only. Wrong answers must not add half credit.
- Difficulty scales the **step size**, not the numerator — the old bonus was
  clipped at 100, so A1 and C2 answers landed identically.
- `confidence` comes from **cumulative** `exercises_completed`, not from the
  current request. It feeds the level-check progress display (`min_skill_confidence`), not
  the exam, which has no readiness gate:
  volume asks "did you do enough?", confidence asks "do we know enough about
  you yet?". Without it, raw counts were the only real gate and a long chat
  session could satisfy them.
- **A perfect answer proves its own level, not 100** (`evidence_ceiling`): the
  target is `score × floor of the next level`, and full marks on an item below
  the learner's score move nothing. The raw 0-100 target took a B1 learner to
  99.8 on 200 easy A1 answers, and to 97 on 50 chat turns of "Hi Lexi!".
- **Chat turns are activity, not evidence** (`conversation_turn` is in
  `UNVERIFIED_EXERCISE_TYPES`; `UNCOUNTED_EXERCISE_TYPES` still keeps them out of volume
  and confidence). Turns under `MIN_SCORED_TURN_WORDS` (5, ai-service) are not scored at
  all. The observation channel stores chat diagnoses as events for the struggling hint.
- Self-graded flashcards (`question_format="self_grade"`) are schedule-only: they move
  stability and the review date, never mastery, and `vocab_review` gives no skill credit. `skill:<skill>` observations get no concept row and never come due.
- **`POST /proficiency/record-exercises` is a client claim** (voice practice grades
  on the device): activity only (attempt counts), no score, concept or learner error.
  A lesson completed with no answered question is no evidence either.
- **Two CEFR levels, one writer.** The *working* level (`users.level` ==
  `UserProficiencyProfile.assessed_level`) is what a learner studies at:
  a test sets it and the learner may pick it either way (`PUT /proficiency/level`,
  or `level` on `PUT /users/me`). The *certified* level (`users.certified_level`)
  is what a test confirmed: only a test moves it, only upward, and **rank reads
  it** (`rank_service.rank_proficiency_level`) — ranking on the working level
  would let anyone climb by editing their profile. A working level above the
  certified one is `level_verified: false`. Every change goes through
  `cefr_level_service.apply_level_change` (history row `initial` / `promotion` /
  `self_set`, rank, learner-state epoch) and, after the commit,
  `publish_level_change` (learner card + `rec:insights:` cache). The epoch bump
  is what refreshes ai-service: its `rec:v1:` key and TraceCAG artifacts carry
  the epoch, not the level. Practice never moves either level —
  `record_exercise_results_for_user` used to re-derive it from scratch every
  batch (`calculate_overall_level` never read `current_level`), demoting on one
  weak batch. `next_level.qualifies` is a progress display only; the exam does not read it. A placement retake
  only raises the working level; the certified level rises through the level exam alone
  (the paper is fixed, so retakes that certified made C2 a matter of attempts).
  Until 2026-12-22 practice still copied `assessed_level` into `users.level` (no history row,
  no epoch); `scripts/report_working_level_drift.py` lists learners whose two columns differ.
  Nothing writes `demotion`; old rows remain.
- **The promotion exam** (`/proficiency/level-exam/*`, `level_exam_service`) is
  how the certified level rises after placement. One 5-question section per
  level above the certified one, as far as `question_bank` can fill (a published
  `test_exams` row narrows the pool and sets `passing_score`); the result is the
  highest level reached through an **unbroken** run of passed sections, so one
  sitting can certify several levels. No readiness gate (skill scores are
  not exam evidence); the only wait is a 24h cooldown after a failed **or lapsed** sitting
  (counting lapses stops "start, read the paper, let it expire, start again").
  Graded on the server; a question it cannot grade for certain (not multiple
  choice, answer not exactly one of its options) is left out of the paper.
  Refusals carry `error.details.reason` — raise them through `_refusal`, never
  with a dict `detail`, which the global handler turns into a Python repr.
- **Rank tier = min(tier the numeric level reaches, tier the certified CEFR allows)**
  (`rank_service`, 2026-12-22). The old formula *added* 60% level and 40% CEFR, so C1 at
  level 4 was Gold and A1 at level 90 Sapphire. `LEVEL_FLOORS` (Silver 4, Gold 6,
  Platinum 8, Sapphire 10, Ruby 14, Amethyst 18, Master 24) were calibrated on prod: the
  most active learner earns ~1,000 XP a week, so Master is ~2 years at that pace.
  `CEFR_CAPS`: none/A1 → Silver, A2 → Gold, B1 → Platinum, B2 → Ruby, C1 → Amethyst,
  C2 → Master. **A stored rank is never lowered** (owner decision): every caller goes
  through `rank_for_user(user)`, which returns the higher of the computed and stored tier;
  call `calculate_rank` directly only for a hypothetical. `/gamification/leaderboard/me`
  carries `next_rank`, `xp_to_next_rank`, `cefr_required` and `blocked_by_cefr`, and the
  league card sends a learner blocked by CEFR to `/level-exam`.
  `scripts/recompute_ranks.py` applies the rule to learners who have not been back.
- **The weekly league is cohorts that settle themselves** (2026-12-22). A learner joins the
  week (Monday 00:00 UTC) with their first league XP: `record_weekly_leaderboard_activity`
  gives the entry the tier that award leaves them in and a seat in a cohort of at most
  `COHORT_SIZE` (30),
  under a `pg_advisory_xact_lock` per (week, tier), and both stay fixed all week. Reads never
  create a row. **The week counts base XP and nothing for achievements** (`NON_LEAGUE_SOURCES`;
  `league_xp` on `record_daily_activity`), so streak, Double XP and badges do not decide it.
  `/leaderboard` shows the viewer's cohort (`scope: "cohort"`) or a tier's best weeks
  (`"tier"`). `settle_weekly_leagues` (beat, minute 5 hourly, catches up from
  `FIRST_SETTLED_WEEK`, 15 min after a week ends so late commits land) ranks each cohort and pays 50/30/20 gems to places 1-3 and 10 to
  4-10 (ties share the higher prize) in cohorts with 5+ eligible members: verified, not
  `test`/seed, 100+ XP, 2+ days with league XP (an achievement day does not count), at most
  `HELD_ABOVE_XP` (above it held for an admin).
  One `UserRewardGrant` `league_week:<monday>` per payout, one completed `weekly_settlement`
  RankingAgentJob per week (the record that it settled). Weeks never move a tier.
  `league_reset` is gone (it reached preview only, and its apply was undone by `User.rank`).
- One weighted overall score, `ProficiencyService.weighted_overall`. There were
  four different formulas; two overwrote each other, so the number a learner
  saw was not the number their promotion was judged on.
- `SKILL_WEIGHTS` is balanced around the four skills (20% each) with
  vocabulary and grammar at 10% — they are CEFR *resources*, not pillars.

- **Admin gifts and wallet adjustments are applied once per `X-Idempotency-Key`** (`services/admin_receipts.py`,
  `admin_request_receipts`): lock the shop item, then the learner, then the admin (`lock_users`), then `replayed_response`; the receipt, audit row,
  ledger, gems or items and notification share one commit. No header = the old behaviour (released clients). A client keeps
  its key until that body succeeds. A new admin route that hands something out follows the same order.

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
- **Shop item types live in one list, `ITEM_TYPE_REGISTRY`** (`app/core/shop_catalog.py`).
  Admin create/update is refused (422) for a type or effect it does not know, the admin
  forms build from `GET /gamification/item-types`, and the app hides a type it has no code
  for (`ShopItemEntity.appSupportedTypes`). Double XP scales every capped XP source
  (`award_xp_transaction` looks it up; `apply_xp_boost` for lessons and reviews). Lesson
  hints are bought server-side (`POST /learning/attempts/{id}/hint`). How to add a variant
  or a new type: `docs/SHOP_ITEMS.md`.
- `WalletTransaction` is gem *history*, pruned after 365 days
  (`wallet_retention_service`, beat `prune-wallet-transactions`). The balance and
  lifetime totals live on `UserWallet`, so pruning changes no number. The only
  backward read is the referral daily cap (today's rows). Before a new feature
  dedups on old wallet rows, move that dedup to its own table.

- **One entry point per engine.** Never re-implement the "ingest → look up event
  id → apply" sequence; three copies of it had already drifted before they were
  folded into `record_concept_observation`.
- `record_exercise_results_for_user` feeds *both* for objective evidence: pass
  `ExerciseResult.concept_id` and it also schedules the concept. A spoken repeat
  (`speaking_repeat`, `pronunciation_practice`) withholds its `concept_id`, like free-form writing. Leave `concept_id` unset when something
  else already recorded that answer — vocabulary review does, and passing it
  there would count one answer as two pieces of evidence.
- **`record_exercise_results_for_user` awards no XP, and has no flag to make
  it.** The old `award_xp` parameter is gone: every caller passed `False`, and
  its `True` path raised `User.total_xp` while writing no `XPTransaction`, no
  `DailyActivity` and no `LeaderboardEntry` — XP nothing else could account for.
  XP belongs to the calling route or to `award_xp_transaction`.
- **A route whose evidence write may fail calls `record_exercise_results_best_effort`**
  (`exercise_evidence.py`): it logs, rolls back and refreshes the instances it is given. A
  caller that caught the error without rolling back left the session failed, and the rest of
  a chat batch (and its streak credit) went with it.
- **Single writers are enforced by `tests/test_architecture_guards.py`**: constructing a
  ledger/board/skill/concept/level-history row, or assigning a learner's `total_xp`, `level`,
  `certified_level`, `rank` or `assessed_level`, outside `ALLOWED_WRITES` fails; so does a
  service, crud, model, core or schema module importing `app.routes`. Shared constants live in
  `app/core` (`weeks.py` is the one leaderboard week, `youtube_catalog.py`).
- **One accounting point for XP: `record_daily_activity`** in
  `app/services/streak_service.py`.
  It is additive, never commits, and updates *both* today's `DailyActivity` and
  the current week's `LeaderboardEntry`. Only 2 of the 8 places that raised
  `User.total_xp` used to touch the leaderboard, so a learner who did lessons
  and vocabulary — the core loop — ranked below anyone who had played one game,
  however much XP their profile showed. Never write either row by hand.
  `ranking_agent/apply.py` is the one exception: it batch-UPSERTs `DailyActivity`
  (achievement XP is not league XP, so no leaderboard row).
  `GET /xp/leaderboard` (Games) reads that same `LeaderboardEntry` week (overall, all leagues,
  active users), not a GROUP BY over `XPTransaction`; keep it that way so both boards agree.
- **Lessons, vocabulary reviews and challenge claims pay through `record_xp_reward`**
  (`xp_service`), which locks the user, writes the ledger row, the lifetime total and
  `record_daily_activity` in the caller's transaction (the caller commits).
  `XPTransaction.counts_toward_daily_cap` is now only a ledger label (there is no daily XP cap since 2026-12-19; per-award `XP_SOURCE_CAPS` and `MAX_SINGLE_AWARD` remain); clients cannot
  set it, and `/xp/award` refuses `lesson` and `daily_challenge`. Flutter refreshes built
  providers after a progress mutation through `ProgressRefreshCoordinator`; the contract
  and the historical repair tool are in `docs/xp-progress-sync.md`.
- **Daily quests must be measurable before they exist.** `DAILY_CHALLENGE_TEMPLATES`
  draws 4-5 a day, of which **exactly one is a `content` quest** — one pool would
  let a day come up mostly content, and `claim_daily_bonus` needs every challenge
  done, so a lessons-only learner would lose the bonus through no fault of theirs.
  Content progress is read from `XPTransaction` via `CONTENT_QUEST_SOURCES`:
  `unit="minutes"` sums `duration_seconds`, `unit="events"` counts rows, and
  `sources` is a tuple so `read_minutes` can span news and books — a learner
  thinks of it as one thing. **`source_detail` is what keeps two quests on the
  same source apart**: a book awards XP for reading time, for a milestone *and*
  for a chapter quiz. A template whose category nothing measures reports a hard 0
  forever; `voice_practice` and `chat_practice` did exactly that for months. Tests
  in `test_challenges_routes.py` fail if a template has no counter, or if two
  quests share a source without distinct `source_detail`s.
- **`XPTransaction.duration_seconds` is a client claim, not a measurement.**
  Video and podcast report how far they got; nothing verifies it. Every total
  derived from it caps each award at `MAX_STUDY_MINUTES_PER_AWARD` (60) through
  `capped_duration_seconds()` — a **CASE, not `least()`**, because `least` does
  not exist in SQLite and the tests run on SQLite, so it would have failed only
  in production.
- **One client-side tracker for all time spent on content:**
  `ContentTimeTracker` (`flutter-app/lib/core/services/`). It reports in
  idempotent 5-minute chunks (`source_id = "<prefix>:<chunk>"`) because
  `/xp/award` dedups on `source_id` — one award per article or video could never
  carry a growing total. A part-finished chunk is dropped, not rounded up.
  The reader and article screen drive it with its own ticker, which counts a
  second only while the app is in the foreground **and** a scroll or page turn
  happened within `idleAfter` (2 min — a reading-speed knob, not a technical
  limit: too short undercounts the slowest readers, too long pays a phone left
  face-up). The video player instead feeds it position *advances* clamped to one
  tick, so dragging the scrubber credits nothing; the podcast player does the same
  (`countsWhileHidden`, audio plays with the screen off; prefix `ep:<sha1 of guid>`).
- **Content XP is priced by the server and paid no faster than real time**
  (`services/content_xp_policy.py`, since 2026-12-22). #1097 removed the 500/day cap,
  the only guard on `/xp/award`, and any token could then mint ~500k XP/h: `source_id`
  was optional, the client chose `base_xp` and every id was new. Now `source_id` must be
  a chunk (`read:<id>:<n>`, `<videoId>:<n>`, `ep:<hash>:<n>`), a book milestone
  (`book_milestone_<id>_(50|100)pct`) or a legacy podcast guid; the server sets amount
  (chunk 5, milestone 10/20, legacy podcast 5 and 300 s), `source_detail` and duration,
  and ignores the client's. Every content award, **news/book quizzes included**, shares
  one budget per user: 4 in 15 min and 16 in 60 min (`CONTENT_BUDGET`; a steady reader
  makes 3 and 12, the slot of slack absorbs latency), checked under the user lock. Over
  it `/xp/award` answers 429 `content_budget`; a quiz completes with `xp_awarded: 0` and
  a 0 XP ledger row, so quests and badges still count it. Podcast chunks
  (`ep:<hash>:<n>`) are grouped per episode by the badge reader, like YouTube's.
  No daily cap: the ids are unverifiable, so the rate is what is bounded.
- **Game XP is bounded by play time and by the word pool, not by a daily cap**
  (`routes/games.py` completion, `game_play_service`). In scramble and matching the third
  miss on an item loses it (`MAX_RETRY_MISSES`): free retries let a script enumerate a
  perfect score. A round must last a second per **answered** item (`SECONDS_PER_ITEM`,
  floor 5 s), so leaving early still completes. A round whose play time overlaps a round
  that already paid is practice (`practice_only`, 0 XP and no unit bonus, still graded).
  Each word or question pays `xp >> k` on its k-th positive payout within 24 h, keyed by
  `reward_key` (the word itself, shared by all word games; a question by its prompt, answer
  and sorted options, because quiz item ids are numbered per session); only keys that paid
  more than 0 go into `score_result.paid_keys`. The user lock is taken right after the
  session checks, before learner-error rows key-share the user (deadlock otherwise).
  The rules live in `services/game_completion_service.py`; the route keeps the order.
  `/complete` reports `xp_reduced_by_repeats` and the result screen explains it and a
  `practice` round. A quiz item without its `prompt` would share a key with every item of
  the same answer and options; `test_game_farming` pins that every item carries one.
  Free-play rounds write no skill or concept evidence (only unit rounds do), so the
  `grammar_drill` quest also reads `GameSession.session_data["challenge_answers"]`.
- **Flashcard XP ignores the self-grade** (`routes/vocabulary.py` review): a flat
  `REVIEW_XP` (10), only when the card was due **and** 20 h have passed since its last
  review (re-saving makes a card due at once, so due alone could be farmed), never for a
  `USER_SAVED_PLACEHOLDER` word, and at most 30 first reviews a day pay
  (`source_detail="vocabulary_first_review"`). FSRS scheduling is unchanged. Known ceiling:
  a quick-saved word with a client-supplied definition is not a placeholder, so made-up
  cards still pay; the 30 new cards a day and FSRS spacing bound it.
- **`GET /xp/content-activity`** is the learner-facing record of the
  library/podcast/video/news surfaces, read straight off `XPTransaction`. Every
  content source is listed even at zero, and `tracks_minutes` must follow what
  the clients actually send — all four report time now, so a source left False
  would have its real minutes hidden by the UI. Shown in the Progress screen's
  **Content** tab.
- **Achievements pay their `xp_reward` through `award_xp_transaction`** as `achievement`,
  an `UNCAPPED_SOURCES` member: server-only (`/xp/award` refuses it), `source_id` = achievement
  id, no per-award ceiling (catalog goes to 1000), no streak bonus, not counted by
  `get_daily_xp`, and it does not credit the streak.
  Unlocks before 2026-11-27 were never paid and are not backfilled.
- **The day's streak is credited where activity is recorded**: `award_xp_transaction`
  calls `update_user_streak` for every capped award that earns XP; `POST /progress/streak/update`
  only credits a day that already holds XP, a passed lesson or a review. A failed lesson
  records nothing and runs no achievement checks. `daily_xp_today` is
  `DailyActivity.xp_earned` (every source); `daily_cap_remaining` is always `null` (no daily cap).
  A replayed lesson completion reports the lesson's current `pass_threshold`.
- **Placement scores above chance** (`chance_corrected_percentage`): blind guessing lands
  at A1; answering one question twice is a 422. `PLACEMENT_LEVEL_THRESHOLDS` apply to the
  corrected percentage.
- **Level milestone gems** (`services/level_rewards.py`, `GET /gamification/level-rewards`, `POST …/{level}/claim`): `LEVEL_REWARDS` maps numeric level → gems, claimed by the learner from the Home XP pill sheet. One `UserRewardGrant` (`level_reward:<n>`) per level under the user lock, gems through `WalletCRUD.add_gems`; GET never pays.
- **There is exactly one XP endpoint: `POST /xp/award`.** `POST /users/me/xp`
  took any `amount` the client sent with no cap, no dedup and no audit row; it
  was deleted (2026-10-01) and no client had ever called it.
- **Skill comes from a label, not a guess.** `Course.skill` / `Lesson.skill`,
  resolved by `ProficiencyService.resolve_lesson_skill` (lesson → course →
  `infer_skill_from_tags`). The tag guess is legacy fallback only: it defaults
  to `VOCABULARY`, which is how listening and speaking content used to be
  mis-credited. Games map through `GAME_TYPE_SKILL`, never by splitting the
  game_type string. Label new content; `scripts/backfill_content_skill.py`
  reports and fixes unlabelled rows.
- **The writing grader is benchmarked offline against human-scored essays** (`ai-service/scripts/benchmark_writing_grader.py`, ELLIPSE corpus, CC BY 4.0, 1-5 holistic and analytic scores): Spearman, per-criterion Spearman, abstain rate, and perturbed copies (shuffled, repeated, vowel-less) that must drop or abstain. It spends Groq quota, so `--run` is required. ELLIPSE essays are ~250 words by US students, not lesson-length answers: read it as a rank-order sanity check, never as the promotion gate, which still needs LexiLingo's own human labels. `lesson-grader-v2` accepts a quoted excerpt that is a near-copy (windowed match >= 0.8) and trusts the model's `stuffing` flag only when the answer is not prose (stopword share < 0.25; real essays sit at >= 0.21, p1 0.41): on 60 essays that cut abstains from 16 to 6. Text of 8+ words whose share of listed or function words is under 0.4 abstains as `not_english` before any model call (real essays: min 0.38, p0.1 0.71; vowel-less text <= 0.14); it is skipped when the lexicon file is missing. `writing_features.py` + `scripts/fit_writing_features.py` fit nine lexicon features on ELLIPSE train (held-out test n=2,571: Vocabulary rho 0.58, Overall 0.55, no LLM) but they measure *absolute* proficiency of 20+ word texts, while the lesson grader scores against the lesson's CEFR level, so they are **not** blended into the lesson score. Rho on a band-stratified benchmark sample reads ~0.1 higher than on the natural mix. **Speaking** (`scripts/benchmark_speaking_grader.py`, speechocean762 test, CC BY 4.0, Mandarin-L1 speakers, 300 utterances, tiny.en): rho 0.61 with the expert total (CI 0.52-0.70), but 33% abstain on `low_stt_conf`, concentrated on weak speakers (80% of expert totals 0-1, 46% of 2-3, 4% of 8-9), so the grades that exist are mostly from fair-to-good readers; adults rho 0.74, children 0.36. Among graded: 8% of expert-poor (<= 4) pass, 25% of expert-good (>= 8) fail. It measures read-aloud intelligibility, not pronunciation. First-50-words writing proxy (n=120): rho 0.55, QWK 0.53, but even human-5 essays average 61 (<70): a truncated essay cannot show task fulfilment, so this proxy cannot validate the pass line.
- **Chat counts as activity through the observation channel.** ai-service tags one
  anchor observation per turn with `skill`/`score`/`difficulty_level`;
  `_record_turn_skill_evidence` in `routes/learner_state.py` turns it into a
  `conversation_turn` `ExerciseResult`, which lands in `SkillDailyStat` only (the score is
  the model's own). Idempotency rides on the spool's `event_id` dedup — only
  newly inserted events are counted, so no extra table is needed. The payload
  allowlist is duplicated in `app/schemas/learner_state.py` and
  `ai-service/api/services/learner_observation_spool.py`: **change both**, an
  unknown key rejects the whole batch.
- **Chat never moves concept mastery or the FSRS schedule** (owner decision). Every observation through the internal
  ai-service route is stored `source="chat"` whatever its payload says, and `apply_observation_event` marks it applied
  with no `LearnerConceptState` write and no epoch bump. Chat errors survive only as events: `get_states_for_concepts`
  returns `chat_errors` (count and last time in 14 days) and the "struggling" hint reads them (`struggling_concept`:
  2+ chat errors in the past 14 days with a last error in that window, or 3+ graded practice attempts
  with mastery < 0.4 and a last interaction in the past 14 days). Old rows moved by chat
  stay until `scripts/cleanup_chat_only_concept_states.py --write --i-understand` runs (needs owner confirmation).
- **Lexi's suggested practice is a retrieval question, in English** (`_build_suggested_practice`). The chip sends `prompt` verbatim to ask Lexi to quiz the learner. The answer counts as chat activity.
- **Written and read-aloud lesson answers are shadow-graded, not scored** (`LESSON_PRODUCTIVE_GRADING_MODE=shadow`;
  default `off`). `submit_answer` and `POST /learning/attempts/{id}/questions/{qid}/spoken-grade` schedule
  `lesson_productive_grading.grade_in_background`, which calls ai-service `/api/v1/internal/lesson-grade`
  (`lesson_grader.py`: writing = 4-criterion CEFR rubric with quoted evidence; speaking = `100 x (1 - WER)` of a
  server transcript against the sentence read aloud, i.e. intelligibility, not pronunciation or fluency) and stores
  the result on `QuestionAttempt.productive_grade`. An unreachable or unsure grader stores `abstain`, never a score.
  Agreement with people is measured by `scripts/productive_grade_labels.py` (export a blind two-rater sheet, then
  `evaluate`: MAE, quadratic weighted kappa, false passes with Wilson bound; needs 60+ labels, and ~190 human-failed
  samples before the 2% false-pass gate can pass) and coverage/abstain rate is in `/admin/analytics/learning-outcomes`
  as `productive_grading`. Only writing can be labelled: no audio is kept for read-aloud.
  Nothing reads the grade yet and `UNMEASURED_SKILLS` is unchanged: promote it to evidence (weight ~0.25, never into
  `weighted_overall` or the exam) only after it agrees with human labels on a held-out set.
  **Monitoring is one bounded rollup**, `productive_grade_daily_stats` (day x skill x CEFR x outcome, ~tens of rows a day
  however much is graded), written by `productive_grade_stats.record_grade` in the transaction that stores the grade;
  `GET /admin/ops/productive-grading` (Ops Center), `productive_grading` in the learning-outcomes report and the hourly
  `check_productive_grading_health` alert mail (same recipients as error reports; unreachable >= 20%, abstain 95% lower
  bound > 40%, mean latency > 20 s, over the last 2 UTC days and 20+ gradings, 12 h cooldown) all read it. Raw grades on
  `QuestionAttempt` are cleared after 180 days (`prune_productive_grades`); `GET /admin/users/{id}/productive-grading`
  shows one learner's scores (never the answer, never to the learner). Seed/test accounts are never graded, a course level
  that is not A1-C2 is counted as `skipped_level`, and `LESSON_PRODUCTIVE_GRADING_DAILY_CAP` (300) stops shadow from
  starving chat of Groq quota (`skipped_cap`). Add a new abstain reason to `ABSTAIN_REASONS`, or it counts as `other`.
- **An answer we cannot grade must not become evidence.** `short_writing_answer`
  is the learner's own words, so string equality marked correct answers wrong —
  and a wrong answer here does not just lower a score: it feeds
  `_emit_concept_observation`, moving BKT mastery and pulling the FSRS review
  date in, and files a `learner_error`. Free-form writing is now accepted when
  substantive, and its `concept_id` is withheld so nothing enters the schedule
  on an outcome nothing verified. `dictation`, `translation_choice` and the
  choice types keep exact matching — those have one right answer.
- Passive consumption (podcast, YouTube, plain reading) deliberately records
  **nothing** — finishing an episode is not evidence of comprehension. Wire
  those up when they gain dictation or a quiz.
- Client-side graded surfaces go through `SkillEventRecorder`
  (`flutter-app/lib/core/services/skill_event_recorder.dart`), fire-and-forget. Its results
  are activity only now (`/record-exercises`); the concept id it sends is ignored.
  `vocabConceptId` still mirrors `_vocab_concept_id` in `backend-service/app/crud/vocabulary.py`.
- **One concept-id namespace: `canonical_concept_id`** (`app/services/concept_ids.py`).
  Chat and the KG say `concept:grammar.x` / `concept:vocab.word.x`; lessons, vocab
  and games say `grammar:x` / `vocab:x`. Rows are stored in the short form, and
  `batch-get` answers under the id the caller sent, so ai-service keeps its KG ids.
  Until 2026-11-30 the two never met: chat's overlay read 0 rows for every learner.
  Content-agent grammar ids must be a KG grammar point (`checked_concept_id`);
  anything else is withheld, not invented.

## Answers never reach the client before grading

On 2026-12-02 DevTools showed every lesson answer (`is_correct`, `correct_answer`); games,
News/Book quizzes and placement had the same shape. Encrypting the key does not help: whatever
the app can decrypt to grade, F12, a proxy or a decompiled APK can read. So the server grades:

- **Lessons**: `_public_exercise` (`routes/learning.py`) blanks `correct_answer`/`explanation`
  and shuffles options (pair halves separately; a word bank never in sentence order). Speaking
  types keep their sentence (it is the prompt). Dictation and listen-and-choose get an
  `audio_url` to `/learning/lessons/{id}/exercises/{id}/audio`, synthesised here. The answer
  comes back from `POST /attempts/{id}/answer`, and a question is answered once.
- **Games**: `?protocol=2` sessions ship no key; `POST /games/sessions/{id}/attempt` grades
  each answer (`services/game_play_service.py`, pure), `/resolve` for a skip or timeout,
  `/hint` for hangman; power-ups that need the answer (`reveal_hint`, `pair_swap`,
  `translate_hint`) are worked out in `apply_powerup`. Completion scores `outcomes`, never the
  client's list. `protocol=2` is required: protocol 1 (the key shipped, graded on the device)
  was removed, so a client without it gets a 422.
- **News/Book quizzes**: sealed before caching (`services/content_quiz.py`); graded by
  `/content-quiz/answer` and `/complete`, which pay the XP. `/xp/award` refuses
  `source_detail` `news_quiz`/`chapter_quiz`.
- `tests/test_no_answer_keys_in_learner_responses.py` fails when a pre-answer route carries an
  answer key. Add any new route that serves something to be answered.

## Schema drift

`app/services/schema_drift.py` compares the live DB with the models (tables, columns, enum
labels, unique constraints an upsert relies on). `GET /admin/ops/schema-drift` (Ops Center
panel) and a startup warning use it; it never fails startup or `/health`. A new migration-only
change that the models do not declare is invisible to it.

## Learning Effectiveness Evaluation (Pre/Post-test & delta-FSRS Calibration)

To measure real learner progress across the **LexiLingo (`delta-fsrs-v5`; `eval:` study concepts stay on v3) ↔ `TRACE-CAG`** closed loop, use the deterministic evaluation module and scripts:

- **Pure metrics & isomorphic bank**: `backend-service/app/services/learning_effectiveness_eval.py`
  - `ISOMORPHIC_CONCEPT_PAIRS`: 15 core grammar + vocabulary concepts (`A1`–`B2`), each paired with a distinct Pre-test (`eval_form:pre`) and Post-test (`eval_form:post`) MCQ item of matched difficulty.
  - `normalized_learning_gain(pre, post)`: Hake's (1998) normalized gain $g = (\text{Post\%} - \text{Pre\%}) / (100\% - \text{Pre\%})$ with symmetric negative normalized change when $\text{Post} < \text{Pre}$.
  - `cohens_d`, `bootstrap_mean_ci`, `bootstrap_diff_ci`: pooled-SD Cohen's $d$ and 95% percentile bootstrap confidence intervals.
  - `error_recurrence_by_attempt`: computes $\text{ERR}_k$ at exposure $k = 1, 2, 3, \dots$ per `(user_id, concept_id)`.
  - `evaluate_fsrs_calibration`: replays `ObservationTrace` sequences through pure `evolve_state` and computes the Brier score against predicted power-law retrievability $R(\Delta t)$.
- **Seed Pre/Post-test exams** (idempotent):
  ```bash
  cd backend-service && venv/bin/python3 -m scripts.seed_learning_eval_exams
  ```
- **Run evaluation**:
  ```bash
  cd backend-service
  venv/bin/python3 -m scripts.eval_learning_outcomes --from-db --since 2026-10-01   # real observations
  venv/bin/python3 -m scripts.eval_learning_outcomes --simulate [--aa] [--n 100]    # scheduling simulation
  venv/bin/python3 -m scripts.eval_learning_outcomes --input cohort_results.json --output-json report.json
  venv/bin/pytest tests/test_learning_effectiveness_eval.py -q
  ```
- **A simulation is not evidence.** The first version hard-coded the treatment arm to learn
  twice as fast, then a test asserted it won. `--simulate` now runs one cloned population
  through a memory model that is *not* `evolve_state`, same review budget in both arms; only
  the policy differs (fixed rotation vs the `get_due_concepts` order). `--aa` must find no
  difference. Every report carries `data_source` (`simulated`/`observed`) and prints it.
- **Calibration is scored against baselines**, not as a bare Brier: climatology (Brier skill
  score) and `running_accuracy`, the learner's own Laplace-smoothed hit rate. On 2026-11-28
  raw FSRS `R(t)` scored *below* that tally in both the simulation and local data — `R` is
  P(recall | learned), not P(correct), so do not read it as an answer probability.
- **Prod (2026-11-29): 196 real observations, 8 learners (7 `test` accounts excluded).** Median
  gap between two reviews of a concept is 0 days — most are same-session repeats, where R ≈ 1
  whatever the curve, so only `profile_stability_scale` (reviews ≥ 12 h apart) says anything
  about forgetting. There: 30/31 correct vs 20.8 predicted, k (stability multiplier) CI
  [7.1; 52.9] — but 18 of those 31 are **self-graded flashcards** (Hard/Good/Easy). Graded
  exercises alone: 12/13 vs 9.7, p = 0.088, CI [0.76; 52.9]. Do not retune constants on this;
  wait for objectively graded spaced reviews.
- **Paper = 30 items per form**: one four-option MCQ plus one typed item (`PRODUCTION_ITEMS`,
  `grade_production`) per concept. Vocabulary typed items show a prefix (`dead___`) because a
  bare first letter admitted other words. Analyse with `ancova_treatment_effect` (post ~ arm +
  pre), not raw gain: in simulation the mixed paper raised the observed d by ~70% and narrowed
  the CI ~30% for the *same* true effect — that is lower measurement noise, not a better app.
- **The live study** (`/learning-eval`, `learning_eval_*` tables, pre-registered in
  `docs/research/learning-eval-preregistration.md`) randomises *concepts within each learner* into
  practice/control, because ~8 real learners cannot power an A/B between people. Rules that hold it:
  - The assignment is written once (`UPDATE … WHERE assigned_at IS NULL` — not `assignment IS NULL`:
    PortableJSON stores `None` as JSON `null`, which `IS NULL` never matches) and its inputs, seed and
    procedure are stored, because the randomisation test re-runs `stratified_assignment` exactly.
    Change that function and you must bump `ASSIGNMENT_PROCEDURE`.
  - Each sitting keeps `items_snapshot` (answer included); grading and analysis read it, never the
    live `question_bank` row.
  - `eval:` concepts never leave the study: `get_due_concepts_for_user` drops them, so they do not
    reach `/concepts/due` or the recommender. Pre answers seed `eval:` state for practice concepts
    only, each item at its own instant — the observation `event_id` hashes the time, and two items of
    one concept at the same instant deduped into one.
  - Pre answers stay hidden until the Post-test is in; practice stops 24 h before the Post opens.
- **Pre/Post items are held out**: seeded `is_active=False`, papers `is_published=False`, and
  `level_exam_service` drops anything tagged `learning_eval`. Published, the B1 paper became
  the B1 promotion section. Learners reach them only through the opt-in study routes in
  `routes/learning_eval.py`: `/learning-eval/status`, `/consent`, `/withdraw`,
  `/{pre|post}/start`, `/attempts/{id}/submit` and `/result`, `/practice/next` and
  `/practice/answer`; the papers stay unpublished.
- **North-star metric: delayed retention** — the share of concepts answered correctly on an
  objectively graded review (`source=lesson_answer`, not `self_grade`) at least 7 days after the
  previous recorded observation, with a Wilson 95% interval (`delayed_retention` in
  `learning_effectiveness_eval.py`). `GET /admin/analytics/learning-outcomes` serves it with a weekly
  series and ERR_k; what is excluded and why is in `docs/LEARNER_MODEL_GLOSSARY.md` section 9.

## Course Content Invariant

A lesson is playable only if `content.exercises` is non-empty. Consequences:

- Use `Lesson.exercise_count` (or `count_exercises()`), never `total_exercises`, to decide "is this learnable?" — the column is auto-synced by a `@validates("content")` hook, so don't set it by hand.
- Learner-facing endpoints (roadmap, course detail) hide lessons without exercises; `/learning/lessons/{id}/start|content` reject them with 409 in production.
- Publishing a course goes through one gate, `content_evidence.course_readiness` (`CourseCRUD.publish_blockers` delegates to it); it fires on the draft→published transition only and every publish writes a `CoursePublishRecord`. Checks: playable, per-lesson review, AI evidence, can-do outcome, source licence, level fit, item quality. Only `level_fit`, `ai_evidence_legacy` and `item_quality` can be waived, with a stored reason of 20+ characters. Level fit is measured by ai-service (`/internal/cefr-profile`, `AI_ADMIN_API_KEY`) because the CEFR-J list is commercially licensed and stays there: only per-level counts cross the boundary, and an unreachable service gives verdict `unknown` ("level service unavailable"), never a failed publish request.
- **AI content must carry evidence the server wrote.** `Lesson.content["provenance"]` (origin, model, prompt version, per-exercise `verified|unverifiable|dropped|edited`) is stripped from client content and rebuilt in `content_evidence`; an exercise is `verified` only if its producer says so. Each lesson has a review state (`needs_review|approved|legacy`) bound to a hash of its whole learner-visible content, so any edit withdraws approval. Why: model-written lessons used to go live on a single click. AI exercises are never saved into a published course, and importer/seed/crawl publish only through the gate (`--restore-published --reason` is the one disaster-recovery bypass, for courses missing from the DB).
- All admin lesson edits must go through `_apply_lesson_update` in `routes/admin_courses.py` — both `PUT /lessons/{id}` and `PUT /lessons/{id}/content` share it.
  `/content` keeps stored content keys the client did not send (`source` carries the licence); `PUT /lessons/{id}` replaces them.
  Editors send back `content_hash` as `expected_content_hash`; if the content changed since, the save is a 409 `lesson_changed`.
- `scripts/audit_course_content.py` reports/repairs existing data (`--fix-counters`, `--fix-matching`, `--fix-unplayable`, `--evidence`).

What content must satisfy, where each rule lives, which standards and sources it rests on, and the pre-publish
checklist: `docs/COURSE_CONTENT_STANDARDS.md`. `publish_blockers` now runs the shape check too, so it is the one
gate every writer passes; LLM-generated choice items go through a blind second pass (`blind-answer-v1`;
the content agent uses `-v2`, which also checks matching and arrange items).
**The prompt is a request, `content_agent/item_rules.py` is the law** (`item-rules-v3`). Backend asks it
through `/internal/content-lint` (counts only, no words) for admin AI drafts, the batch script and the
`item_quality` gate. Generator warnings live in `provenance.verification.flags`; approval refuses until
each is acknowledged, and editing an exercise drops its flag. The same-model judge misses "two
acceptable answers", so human review is not optional.

Admin lesson writes are shape-checked by `exercise_shape_problems`
(`app/models/course.py`) and refused with a 422 naming the exercise; the
`@validates("content")` hook also derives `type` from `ui_type` for every
writer, because the grader picks its rule from `type`. Other writers (content
agent, scripts) are not shape-checked; `audit_course_content.py` reports the
same rules. The shapes that have already been broken once:

- **Pair types** (`match_word_to_meaning`, `categorization`, `cognitive_fluidity`):
  `options` is every key followed by every value, `correct_answer` is
  `"key1:value1, key2:value2"`. **The separator is `", "`** — the grader
  (`_normalize_answer` in `routes/learning.py`) and `fix_matching_options` both
  split on `,`, so a `|` join grades every answer wrong and corrupts the repair.
- **`arrange_the_sentence`**: `options` is the shuffled word bank, `correct_answer`
  the full sentence — the answer is never one of the options. Use
  `arrange_bank_matches()` / `arrange_tiles()` in `app/models/course.py`, never the
  generic "answer must be in options" check.
- **`image_based_choice` has no asset pipeline.** Generators must not emit it; the
  app renders a grey placeholder and the question becomes unanswerable.
- Both matching widgets shuffle the right column with a seed from `exercise.id`;
  content stores the pairs aligned, so an unshuffled column gives the answer away.

## Python Environment

```bash
# backend-service
cd backend-service && source venv/bin/activate

# ai-service
cd ai-service && source venv/bin/activate   # prod and CI run 3.11
```

## Seed Run Order

```
seed_courses_directly.py → seed_analytics.py → seed_demo_data.py → seed_questions.py
```

`seed_data.py` and `seed_courses.py` no longer exist in the repo (removed from git tracking in `0fcd9547`, 2026-03-12) — `seed_courses_directly.py` is their replacement.

Expected DB state after full seed: 109 users, 1614 daily activities, 98 questions.

`seed_courses_directly.py` only seeds the 2 small sample courses in
`app/core/sample_data_catalog.py`. The 15 large courses (IELTS, Business,
Advanced…) live in `backend-service/content/courses/*.json` (`export_course_content.py` /
`import_course_content.py`), and the database is the source of truth for edits made since.
New content comes from the content-agent (`/admin/content-agent`, word lists), from
`scripts/generate_reading_lessons.py` (pinned open passages) and from the open-course
importers; all land as drafts. The whole route, in `docs/runbooks/course-content-pipeline.md`.

After any course seed, verify playability before trusting the app:

```
venv/bin/python3 scripts/audit_course_content.py               # report
venv/bin/python3 scripts/generate_exercises_ai.py              # fill empty lessons
venv/bin/python3 scripts/audit_course_content.py --fix-counters
```

## Content ETL / Crawl — what actually feeds courses

- `ai-service/api/services/content_etl/` — license-gated **lexical corpus** ETL
  (OEWN, CMUdict, CEFR-J, Tatoeba, Wikidata, LibriSpeech, Common Voice). It
  produces vocabulary/pronunciation records — **never lessons**.
  Run it with `python -m api.services.content_etl.cli sync --sources cmudict,oewn
  --write` (add `--storage-root` outside the container; the default
  `/data/content-etl` only exists there).
  - A dataset is **on only when its ref/version *and* its sha256 are pinned** in
    the env; unpinned datasets are skipped rather than blocking startup. CEFR-J
    stays unpinned on purpose — its licence is commercial.
  - Pinned 2026-08-17: `CONTENT_ETL_CMU_REF=74790861…` (cmudict.dict, 126,052
    records), `CONTENT_ETL_OEWN_VERSION=2025` (185,129 records).
  - **Its fixtures were more forgiving than the real downloads**, so all three of
    these shipped broken and each returned "0 approved records": cmudict.dict is
    lowercase with `#` notes (the fixture was uppercase), the OEWN release is
    gzipped and namespace-free (the fixture was plain namespaced XML), and OEWN
    multi-word lemmas need their `source_url` percent-encoded or the URL
    validator rewrites the value and the record checksum no longer matches.
    Test adapters against a fixture shaped like the real artifact.
- `backend-service/app/services/content_agent_apply.py` — the only path that
  builds course → unit → lesson **with exercises**. Lands courses unpublished.
- **Which LLM actually generates.** The content agent picks `GroqMissionGenerator`
  when Groq keys exist, else Gemini, else deterministic templates. Both LLM paths
  fall back to those templates per lesson on *any* error, so a dead key looks
  like "generation worked" while producing "Listen, then repeat the target
  phrase clearly." — check the wording before trusting a job.
  List what is actually available with
  `curl https://api.groq.com/openai/v1/models -H "Authorization: Bearer $KEY"`.
- **Groq is `qwen/qwen3.8-27b` everywhere, and every request must carry
  `reasoning_effort: "none"`** (2026-08-19). Without it qwen writes `<think>`
  prose into `content`, so every JSON parser here fails; with it the stream is
  clean (`finish_reason=stop`) and a `max_tokens: 80` translate call answers in
  full. `_qwen_reasoning_overrides` in `trace_cag/llm_client.py` is the one
  place that decides this — `_throttled_post_json` injects it for every Groq
  caller that routes through it, and the four that post with a raw httpx client
  (`ranking_agent_insights`, `notification_agent/nodes`, `ollama_qwen_handler`,
  the streaming path in `generate.py`) spread it into their payload by hand.
  Add a fifth caller and you must do the same.
  `ai-service/tests/test_architecture_guards.py` fails when a module that names a Groq
  endpoint does neither; it also freezes the routes that touch Mongo directly (new ones fail).
- **Never set `GROQ_MODEL` to a compound model.** `groq/compound-mini` is
  agentic: when streaming it emits the whole reply as `delta.reasoning` and
  never as `delta.content`, and it answers out of `openai/gpt-oss-120b`'s
  200k tokens/day org budget. On 2026-08-19 that budget ran out and 6 of 7
  keys returned a **mid-stream SSE error frame after a 200 header** — Lexi
  showed "Squawk! I'm temporarily unavailable" with not one line in the logs.
  The stream loop now logs that frame; `GEMINI_API_KEY` is still unset in
  prod, so Groq failing means there is no second provider.
- Groq decommissions models without notice: `llama-3.1-8b-instant`,
  `llama-3.3-70b-versatile` and `openai/gpt-oss-120b` are all gone or
  quota-bound. Generation (`CONTENT_AGENT_GROQ_MODEL`, `EXERCISE_GEN_MODEL`)
  is on qwen too, but keeps reasoning **on**: its budget is uncapped and
  `response_format: json_object` pins the output, so thinking costs quality
  nothing there.
- `backend-service/scripts/generate_exercises_ai.py --regenerate` rewrites
  lessons that are already playable but weak (fewer than 3 distinct ui_types, no
  production task, or a generic "Match the words with their meanings" prompt). It
  only overwrites once the replacement passes `sanitize_exercises`, so a failed
  call leaves the old content in place. Groq's free tier rate-limits hard:
  `--concurrency=2 --delay=6` completed 93/93, `--concurrency=4 --delay=1` lost
  93 of 249 to 429s.
- **Seeds choose the words; references only fill gaps.** `plan_curriculum` selects
  words strictly by `declared_cefr`, and OEWN/CMUdict carry no CEFR label, so a
  job needs a labelled source (`admin_upload`, or `cefr_j` — commercial licence;
  `existing_cefr` is an alias for it) and the backend refuses one without
  (`require_labelled_source`). Role lives in `SourcePolicy.role`. A `reference`
  snapshot is **never loaded into the job** (so it does not count against
  `CONTENT_AGENT_MAX_RECORDS`, and OEWN's 185,129 records are fine): after the
  planner has picked its words, `enrichment.enrich_plan` streams the snapshot
  (`SnapshotStorage.find_records`) for exactly those words and fills only fields
  the seed lacks — an admin's own definition is never replaced, and an example is
  taken only with the definition it was written for. Each borrowed field is
  recorded in `lineage.enrichment` (snapshot id, record id, licence, attribution);
  the item's own `attribution_text` stays the seed's because the backend gate
  compares it with the pin, so OEWN's CC-BY credit travels in the manifest and
  the lineage. The gate rejects an enrichment entry pointing at an unpinned
  snapshot. Every pinned snapshot must appear in `source_manifest`, used or not.
- **What real OEWN/CMUdict taught** (fixtures had hidden all of it): OEWN keeps
  example sentences on the `Synset` (`<Example>`), there is no `SenseExample`;
  senses are listed most-common-first within an entry, but the pipeline sorts by
  hash, so adapter v2 records that order as `metadata.sense_rank` — picking the
  "shortest definition" gave dog = "informal term for a man". Without a rank the
  enricher refuses to guess. CMUdict needs its stress digit (`AH0` ə vs `AH1` ʌ),
  so v2 keeps it; `phonetics.arpabet_to_ipa` converts to the IPA that
  `VocabularyItem.pronunciation` stores. OEWN's own `<Pronunciation>` is not used:
  24% coverage, mixed US/GB, missing for water/book/school.
- **A new adapter version gets its own snapshot key.** `(source, version)` is
  immutable, so adapter v≥2 output lands under `"<version>+a<N>"`
  (`sources._snapshot_version`); v1 snapshots keep their name and stay as the
  rollback. After deploying, run `sync` once: `active` moves to `…+a2`. A job
  already pinned to a v1 snapshot is unaffected, but v1 OEWN has no `sense_rank`,
  so it enriches nothing (the preview says "oewn matched none…").
- **CEFR-J adapter was checked against the real file** (public 1.5 CSV, 7,799
  rows; the old fixture had no `pos`). One headword is listed once per part of
  speech (`about` = adverb + preposition) and 167 rows hold spelling variants
  (`color/colour`), so the record id includes `pos` — hashing the word alone
  quarantined 12% as duplicates and the 2% ceiling failed the whole sync — and the
  first (American) spelling is kept. Grammar classes with no enum slot map to the
  nearest WordNet class (`number`→noun, `determiner`→adjective); the modal
  auxiliaries, infinitive `to` and contractions (`'m`) are dropped because no
  dictionary sense is right for them (WordNet's `can` is "preserve in a can").
  Result: 7,780 approved, 2 quarantined. The planner teaches a word once per unit
  even when two parts of speech survive, because the lesson cursor advances a fixed
  number of entries and a skipped duplicate made consecutive lessons overlap.
- **IELTS papers are generated, never copied.** `generate_ielts_paper.py` fetches only the
  manifest's pinned passages (Wikipedia by `oldid` through the robots-allowed
  `/wiki/<title>?oldid=` form, because `/api/` and `/w/` are `Disallow`ed there; Gutenberg
  by ebook id; `.gov` pages), writes questions with qwen (reasoning on), then a blind second
  pass must answer each one identically and quote evidence that really occurs in the passage.
  Below 40 survivors the paper is refused. It lands `is_published=false` with `provenance`
  for the PR #732 gate. Reading only; Listening is not generated.
- `flutter-app/data/crawler/` (BBC) — **deleted 2026-08-20**. It was unreferenced
  anywhere, wrote to a `flutter-app/courses/` directory that does not exist, and
  its export format carried no lessons or exercises. Recover from git history if
  it is ever wanted; do not resurrect it as a course source.

## TRACE-CAG concept cards (L1 by concept)

- L0 never hits for real users; what repeats is the *concept*. `retrieve_node` looks up a shared card keyed
  `(concept_id, level, lang, mastery band, kg_version, card-v1)` in Mongo `tracecag_concept_cards`
  (`trace_cag/concept_cards.py`); the learner's mastery band picks the card, a card holds no learner data.
- `TRACECAG_CONCEPT_CARD_MODE` defaults to `shadow`: the lookup (50 ms cap, concurrent with retrieval, misses on any
  error) is recorded in `tracecag_turn_metrics` (`card_hit`, `card_band`, `seed_concepts`) and never changes a reply.
  `on` swaps `retrieved_context` for the card, and **only `status == "approved"` is ever served**.
- **The card key comes from a closed set**: `card_concepts()` = non-None values of `DIAGNOSIS_LABELS` (20 ids). `pick_concept_with_source`
  takes the first closed-set root cause, else the first closed-set KG seed, else none (a counted miss, `card_concept_source`
  `root_cause|seed|none` in `tracecag_turn_metrics`). `kg_seed_concepts[0]` is often a one-off Q&A node and never keys a card.
- **A served card is additive**: `render_card_context` = card + at most 3 internal evidence passages, because the learner's
  question may not be about the card's concept. **A turn that served a card never writes L0** (`cache_write_allowed`): the L0
  key and certificate carry no mastery band, so a replay could hand a later band the wrong card.
- **Questions map to a concept by embedding** (`question_concept`): cosine of the learner's text (the MiniLM embedder chat
  retrieval already loaded, never a second model, and only once that singleton exists) against `CARD_CONCEPT_DESCRIPTIONS`
  (a test fails if a closed concept has none). Mapped only when `sim >= QUESTION_SIM_MIN` and margin to the runner-up
  `>= QUESTION_MARGIN_MIN`; order is root cause, question (intent ask/explain, or no root causes), seed, none. It runs under a
  40 ms bound and falls back to the old behaviour on error/timeout; `card_question_sim` is in turn metrics. Thresholds come
  from `scripts/calibrate_question_mapper.py` (precision >= 0.90 on the calibration half, reported with Wilson CIs on the
  held-out half). Hash-fallback embeddings disable mapping.
- **The card step runs after retrieval, not beside it** (2026-12-01): as a concurrent task its 50 ms Mongo bound and the
  mapper's bound expired while retrieval's MiniLM encode held the loop, so approved cards read as misses. It now reuses the query
  vector retrieval already made (`ctx.query_vec`, no second encode); only without one does it embed in a thread (150 ms). Every
  outcome has a `card_reason` (approved, status_*, no_card, no_concept, mapper_timeout, mapper_unavailable, mapper_error,
  timeout, error) and `card_lookup_ms` in turn metrics. Description embeddings warm when the retrieval singleton is built.
- **Only `root_cause` and `question` hits are ever served** (`CardLookup.servable`, `card_servable` in metrics); a `seed` hit
  is only a guess at the topic ("Hello Lexi!" seeded a card) and is measured for RQ5 in shadow and `on` alike.
- **When the mapper misses, the numbers say why**: `card_map_top/sim/margin/vec_source/flags` are recorded whenever it ran, not
  only on a hit. The description matrix must re-embed its own first row at cosine >= 0.95 or it is discarded
  (`mapper_bad_matrix`); a retrieval query vector with the wrong shape or non-finite values is replaced by a thread embedding
  (`mapper_bad_vector`). `scripts/probe_question_mapper.py` compares the live path with a fresh model.
- **Name**: the profile brief says `Preferred name: X`, and the prompt tells the model to use exactly it. A common Vietnamese
  family name (diacritic-insensitive list in `learner_card.py`, no "Văn") as the first token means Vietnamese order, so X is the
  last token; as the last token it means Western order, so X is the first; otherwise the last token for vi-native or Vietnamese
  letters, the first token for everyone else.
- v1 cards: `lang=vi`, levels A1/A2/B1/B2, 3 bands, 20 concepts = 240. C1/C2 miss and fall back to L2.
- Cards come from `scripts/build_concept_cards.py` (dry-run unless `--write`, which spends Groq quota). Three gates must all pass
  for `verified`: blind answer, every `evidence_id` in the KG evidence, LLM rubric (per criterion `{ok, issue}`; factual, quiz,
  personal_data and band block, `level` blocks only at A1/A2). A failing card is regenerated up to 2 more times with the
  issues fed back (`attempts`); a final failure is `rejected` with `quality.reject_reason`, and `--retry-rejected` rebuilds those only.
  The first prod run verified 19% (93 cards) with a single-shot rubric that over-blocked B1/B2 on grammar terms. `--max-tokens-total` counts real usage and stops cleanly (also on a daily-quota 429); `--resume`
  skips keys that have any document; an approved card is never rebuilt. Review: `--list --status verified --format jsonl`,
  then `--approve-file keys.txt --reviewer <name>` (verified only) or `--reject <key> --reason`. The running service holds the
  Kuzu lock, so `--kuzu-copy` reads a temp copy of `kuzu_runtime.db` + `.wal` + `<db>_synced_files.json` (that file is what
  `kg_version` hashes) and prints `kg_version` to compare with the service. `kg:subgraph:v3:` keys carry the KG content version.
- `scripts/eval_concept_cards.py` (RQ6): same pipeline state, same model, only `retrieved_context` differs; synthetic learner
  messages (seed 42); blind A/B judge, order randomised and swapped, disagreement = tie; paired bootstrap CI (10,000, seed 42);
  pre-registered pass = lower bound of (win rate on - win rate off) > -0.05. The judge shares a model family with the
  answerer, so read it as a regression guard, not as proof of better teaching.

## TRACE-CAG learner knowledge graph (shared KG + per-learner state)

Shared concepts live in Kuzu, per-learner state in backend `LearnerConceptState`; they meet only per request
(`_load_learner_concept_overlay`, one batch-get, 60 ids, roots first). Full picture: `docs/TRACE_CAG_PIPELINE.md` §12.

- **Forgetting uses the backend's curve**: `learner_overlay.forgetting_risk` = `1 - R(t)`, FSRS power law with the same
  constants as `learner_state._retrievability`. The old `1 - exp(-t/S)` read the same stability on a different curve.
- **`prerequisite_readiness` defaults to 1.0**: it is set only where a prerequisite has learner state; unmeasured is never
  penalised, and a KG error leaves it unset (`prereq_reason`). Only ~24 `prerequisite_of` edges exist, so it is mostly inert.
- **`tracecag_turn_metrics` never holds text**: `learner_states_found`, `struggling_hint`, `overlay_reordered`, `prereq_*`,
  `reference_chars` are numbers/flags (`test_learner_kg.py` fails on free text). Read them with
  `scripts/report_learner_overlay_metrics.py`; a simulation of overlay value is not evidence, only the off/read ablation is.
- The Kuzu `Mastery` writer is gone (nothing read it); the table stays only for `export_kuzu_mastery.py`.

## ai-service startup — what may and may not kill it

`lifespan` in `ai-service/api/main.py` warms several optional subsystems. Losing
any one of them degrades a feature; losing the process costs chat, translate, STT
and TRACE-CAG all at once. So **every optional subsystem is wrapped**, and new
ones must be:

- Redis / Groq key pool — caught and logged. Any number of keys works; the old
  exactly-seven rule (`GROQ_REQUIRE_SEVEN_KEYS`) was removed 2026-11-13.
- Piper TTS warmup — caught and logged.
- **Learner observation forwarder** — caught and logged since 2026-10-02. It only
  forwards skill evidence to backend-service; chat has to keep working without it.
- **Duplex voice readiness** — caught and logged. `GET /voice/ready` runs the same
  check per request and answers 503, so raising at boot gated nothing that was not
  already gated while costing the whole process.
- **content_etl staleness watch** — caught and logged; its optional dependencies
  are not in every image, so the import itself can fail.

`test_main_lifespan.py::test_every_optional_subsystem_catches_its_own_failure`
fails if a fifth flag-gated subsystem arrives unguarded, and
`test_mongo_remains_the_one_fatal_dependency` stops the Mongo `raise` being
softened into a warning.

## ai-service memory — two budgets, one model

On 2026-12-11 `/recommendations` took 3.4 s on every cache miss while the log said
`Memory pressure (1404MB > 1400MB)` 158 times. `ModelGateway` compared **whole-process RSS** with
`MAX_MEMORY_MB`, a budget for *its own models*. After warm-up the process sits at ~1.15–1.25 GB of live
data (concept matrix, KG, GLiNER, torch), so the 1400 line was only 150–250 MB above the baseline; what
crossed it was a second copy of MiniLM (RSS 1374 while loaded, a 1404 plateau). The loop then evicted
that model 46 s after it was loaded (idle timeout 300 s) and the next request loaded it again.
Prometheus `process_resident_memory_bytes` is the series that shows this.

- **`MAX_MEMORY_MB` is the model budget**: the sum of `estimated_memory_mb` of loaded models. It
  gates loading and eviction. `process_limit_mb` is a separate guard (85% of the cgroup limit, or
  `PROCESS_MEMORY_LIMIT_MB`): over it, `_enforce_memory` first returns heap (`gc` + `malloc_trim`) and
  evicts idle models only if that is not enough. Both warn once per episode, not once per minute.
  The retrieval warm-up ends with `release_heap()` too; it returns ~150 MB (1.29 → 1.14 GB), the rest
  of that RSS is live data, not garbage.
- **One MiniLM per process.** `MiniLMHandler` takes the model from `get_shared_sentence_transformer`
  (the same `_SHARED_MODELS` entry `EmbeddingServiceV3` uses), so the gateway's `minilm` is registered
  with `estimated_memory_mb=0` and a reload is a dict lookup. Models with an estimate of 0 are never
  evicted for memory: it would change neither budget.
- **Candidate vectors are cached, queries are not** (`_vector_cache`, 4096 entries, ~6 MB). Encoding the
  ~200 catalog texts was the real cost of a miss. Measured on prod after the fix (internal `rank`, 200
  synthetic candidates): 1.47 s the first time after a restart, 0.04 s after that, RSS +33 MB instead of
  +230 MB. After a restart every concurrent request misses on the same catalog, so misses encode one at a
  time (`_vector_lock`): the others wait and find the vectors, instead of N encodes saturating the 2 vCPUs.
  A text over 2000 chars is encoded but never kept (the model reads 256 tokens; one huge description
  would otherwise pin memory in 4096 slots).

## Learner observation spool — what a failed delivery means

`SpoolForwarder` in `ai-service/api/services/learner_observation_spool.py` is
lease-based with exponential backoff; the part that was wrong was treating every
failure as "retry in a moment". Three outcomes now, and the distinction is the
whole point:

| Failure | Meaning | Outcome |
|---|---|---|
| 401 / 403 / 404 | The receiver is switched off (`LEARNER_STATE_ENABLED=false` 404s the whole route) or the shared token is wrong | Park for `RECEIVER_OFF_BACKOFF_SECONDS` (300) and **hand the attempt back** — the data is good and a week of downtime must not exhaust its budget |
| 400 / 422 | The payload was refused; the allowlist rejects an unknown key, so a replay cannot help | `dead` immediately |
| 5xx, 429, timeout, no status | Transient | Backoff, `dead` after `MAX_DELIVERY_ATTEMPTS` (10) |

- **Only `delivered_at` and `dead_at` carry a TTL.** Pending and retry rows
  deliberately never expire — they are evidence still waiting to ship. Before
  `dead_at` existed, a row that could never be delivered lived forever *and*
  retried every 30s, and with the receiver off that was every row.
- **Queue depth is emitted by the worker loop on a 60s timer**, not after a
  successful delivery: the backlog matters most when nothing is being delivered,
  which is exactly when the old gauge went stale. It reaches operators through
  `/api/v1/ai/monitoring/dashboard`, so no extra endpoint is needed.
- The feature needs **both** switches agreeing — `LEARNER_STATE_MODE` on
  ai-service and `LEARNER_STATE_ENABLED` on backend-service — plus a byte-identical
  `LEARNER_STATE_INTERNAL_TOKEN` and audience. A mismatch now shows up as the
  `learner_state_degraded_total.receiver_off` counter rather than a silent spin.

**Run the ai-service suite in slices.** The whole thing in one `pytest` gets
killed (SIGTERM, no output at all, which looks like a hang rather than a limit):
`tests/` minus the big dirs, then `tests/stt`, `tests/trace_cag`,
`tests/benchmark`, `tests/load`, `tests/content_etl` separately.

**`tests/test_main_lifespan.py` reads `ai-service/.env`.** `Settings` loads that
file, so a local `LEARNER_STATE_MODE` used to decide whether a lifespan test
passed. Pin any setting a startup branch keys off, rather than inheriting it from
whatever the machine has.

---

## Workflow — branches, PRs, releases

Full text in `docs/operations/WORKFLOW.md`. `dev` is the trunk **and production**: a merge deploys (VPS images via auto-deploy, web and admin to Vercel).

- **One flow for every change**, a one-line UI fix included (agreed with the owner 2026-12-02):
  1. **The main checkout (`LexiLingo/`) belongs to the owner.** The owner and the IDE edit there; uncommitted
     files in it are the owner's work, never "stale" leftovers. A Claude session only reads it, and runs
     `git merge --ff-only origin/dev` when `git status` is clean. It never edits, formats, checks out,
     restores, stashes, resets or `read-tree`s files there.
  2. **Every Claude change gets one worktree and one branch**, both named after the request:
     `git fetch origin && git worktree add ../LexiLingo-wt/<slug> -b <type>/<slug> origin/dev`
     (`<type>` = the PR title type: `fix`, `feat`, `docs`…). Always under `../LexiLingo-wt/`.
  3. **One request = one PR.** Several small UI fixes asked for in the same message may share it;
     unrelated work does not. Check what you touched (analyze, the tests of that area); the full suite runs in CI.
  4. **Push, PR, wait for CI, merge (rule below), follow the deploy, report.** If the owner says
     "commit only" / "chưa PR", commit in the worktree, do not push, and give the worktree path.
  5. **After the merge** remove the worktree and the local branch (`git worktree remove ../LexiLingo-wt/<slug>`,
     `git branch -D <type>/<slug>`); GitHub deletes the remote branch.
  6. **Shipping the owner's own edits** from the main checkout: copy exactly those files into a worktree,
     list them in the PR, never mix in other files. If a local file looks like a regression or a leftover,
     ask; on 2026-12-02 four wallet files the owner had changed on purpose were overwritten that way.
  7. **Never rebuild a branch from a whole-tree checkout of an older commit** (`git checkout <old> -- .` on a
     newer base): #932 silently reverted #929 that way. Rebase, or apply `git diff <base>..<tip>`. Force-push is denied, so a
     branch whose history gitleaks flags is replaced by a fresh one-commit branch + new PR.
- No direct pushes to `dev` or `main`, no hotfix branches: a hotfix is the same flow, just small.
- The PR title is the squash commit and a release-notes line: `type(scope): subject` (`feat fix perf refactor docs test chore ci build style revert`). The `PR title` check fails otherwise.
- Fill the PR template's **Deploy impact**. Compose, `gateway/` and `.env.production*` are not carried by images; they need `scripts/deploy-one-shot.sh`.
- **Claude may merge its own PRs without asking** (granted by the owner, 2026-11-29): squash-merge
  into `dev` once every check has finished green (no failure, nothing pending; `skipping` is fine)
  and GitHub reports the PR mergeable. Never bypass a failing or pending check, never use admin
  override, never merge someone else's PR. A merge deploys, so afterwards follow the CD run and
  auto-deploy and check prod health; report the result. Anything the merge does not roll out
  (compose, `gateway/`, env, `deploy-one-shot.sh`, prod data changes) still needs confirmation first.
- Releases: `scripts/release.sh patch|minor|major` opens `chore(release): vX.Y.Z`; merging it tags, publishes the GitHub Release and tags the images. One version, five files, `scripts/check-versions.sh`. Do not bump versions by hand.

## Error monitoring

Backend, worker and ai-service errors are grouped in Redis then Postgres and mailed as a digest plus spike alerts; the request path never touches the DB. How it works, the settings and how to mute a group: `docs/operations/ERROR_MONITORING.md`.

## Production Deploy — hard rules

Prod is the LXD container `lexilingo` on the shared OVH VPS (`ovh-vps`), at
`/opt/lexilingo`, branch `dev`, docker-compose with
`--env-file .env.production --env-file .env.production.secrets`.

**Backend and ai-service deploy themselves; nothing is built on the VPS.**
The `images` job in `ci.yml` builds `ghcr.io/infinityzero3000/lexilingo/{backend,ai-service}:sha-<sha>`
only after all seven test jobs pass, and `lexilingo-auto-deploy.timer` on the box
runs `scripts/auto-deploy.sh` every 2 minutes: newest dev CI run green → pull →
`up -d --no-deps --no-build` the changed services → verify the whole stack →
roll back to the previous tags if it fails. `docker-compose.images.yml` swaps
only the `image:` of the four app services; databases, volumes and mounts are
untouched. Design, first switch and manual rollback: `docs/operations/AUTO_DEPLOY.md`.

- The checkout on the VPS is **config and data, not code**: uploaded media
  (`backend-service/data/media`, ~300 MB) and `ai-service/data` are bind-mounted
  from it. Never delete or reset it to "go source-free" — move those mounts first.
- Compose, gateway and env changes are not in an image; roll them out by hand.

**For anything auto-deploy does not cover, use `./scripts/deploy-one-shot.sh`.** It runs the
same compose invocation as `auto-deploy.sh` (`docker-compose.yml` +
`docker-compose.images.yml` + `/var/lib/lexilingo/auto-deploy/image-tags.env`), so
backend and ai-service stay on the GHCR `sha-…` images and **it never builds**
(`up -d --no-build`). Steps: take auto-deploy's `flock` on
`/var/lib/lexilingo/auto-deploy/lock` → `pull` → pre-flight `up --dry-run` (prints what
will be recreated) → `up -d --no-build --remove-orphans` → per-service health wait →
smoke test. Compose recreates only what actually changed and leaves the old container
running until the new one is up. Without `image-tags.env` it refuses rather than
building; `--bootstrap-local-build` is the explicit escape for a fresh host and is itself
refused once `image-tags.env` exists. `scripts/tests/test_deploy_one_shot.sh` (in the
"Deploy Script Tests" CI job) fails if the script ever builds outside that flag.
Rollback is putting the saved `image-tags.env.pre-<ts>` (in `.deploy/`) back.

Capacity (host budget, 2026-12-04 load results, pool math, the 2026-12-05 quota incident, `capacity-watch` install, phase-2 triggers): `docs/operations/CAPACITY.md`. Never create a container or snapshot on the prod VPS without a fresh backup and a quiet window.

These three mistakes took ai-service down on 2026-08-14 and destroyed the
rollback image. Each is banned on its own:

| Never | Why | Instead |
|---|---|---|
| `--force-recreate` | Destroys the running container *before* the replacement is proven. When the new one failed to start, nothing was left serving. | plain `up -d`; compose recreates only on real change |
| `timeout N …` around a build | The `llama-cpp-python` wheel takes 15-30 min on 2 vCPU. `timeout 240` cancelled it mid-layer, leaving the `:latest` tag pointing at nothing — the rollback image was gone. | no timeout; run detached and poll |
| A long build in a foreground SSH command | The pipe broke mid-build and killed the remote process; the image built but the container never swapped. | `setsid nohup … > /tmp/deploy.log 2>&1 < /dev/null &`, then poll the log |

Also: `| tail -N` on a build hides all progress until it ends — log to a file
and tail the file instead.

**The rest of this section is the legacy local-build path** (pre-registry, and
`--bootstrap-local-build`). On a registry host nothing is built on the VPS, and the
rollback is the previous `sha-…` tag in `image-tags.env.prev`.

**Before touching a live service on a locally built host**, keep an escape hatch.
There is no image backup there, so a lost tag is unrecoverable:

```bash
sudo docker tag lexilingo-ai-service:latest lexilingo-ai-service:rollback
```

Build and swap as separate steps, so a failed swap leaves the old container up:

```bash
$COMPOSE build ai-service      # old container keeps serving
$COMPOSE up -d ai-service      # swap only after the image exists
```

ai-service is the slow one to rebuild; backend-service is ~1 min. Losing
ai-service costs chat/translate/STT/TRACE-CAG but **not** courses, lessons,
auth or progress — those are backend-service.

## Backup & Restore

User data lives in exactly two stores: **postgres** (accounts, progress, XP,
vocab, courses) and **mongodb** (chat, AI artifacts). Redis is `allkeys-lru`
cache and is deliberately not backed up; `ai_models`/`content_etl_data` are
re-downloadable.

| Unit | Schedule | Does |
|---|---|---|
| `lexilingo-backup.timer` | daily 02:30 | dump both stores + sha256 manifest, prune > 14d |
| `lexilingo-backup-verify.timer` | Sun 04:00 | restore newest postgres **and** mongo dump into disposable containers, assert user data |
| `lexilingo-backup-alert@.service` | `OnFailure` | marker in `/var/lib/lexilingo/`, crit log, optional webhook |

```bash
./scripts/backup-prod.sh                                  # manual backup
./scripts/verify-backup.sh [file]                         # prove a backup restores
./scripts/restore-prod.sh --postgres-backup <file>        # restore (verifies + snapshots first)
```

Rules that exist because they were violated:

- **Restore verifies before it destroys.** `restore-prod.sh` checks gzip
  integrity, the manifest checksum and the dump header, then snapshots current
  production to `backups/pre-restore/`, and only then drops the schema. It
  prints the exact rollback command if anything fails. Never pass
  `--skip-safety-dump` unless you are restoring *from* a safety snapshot.
- **A dump is not a backup until it has been restored.** The weekly verify is
  the only thing that makes the daily dumps trustworthy. Until 2026-12-11 it restored
  only postgres, so the mongo archive (chat history) was checked for gzip integrity and
  never opened; it now runs `mongorestore` into a `mongo:7.0` container (512 MB cap) and
  needs `lexi_sessions` and `lexi_messages` non-empty (`VERIFY_MONGO_COLLECTIONS`).
- **Size floors are per-store and relative.** Prod postgres is ~1.9MB gzipped,
  mongo ~79KB. A single absolute floor rejected a valid mongo dump; the real
  check is "under 50% of the previous good backup".
- **`OnFailure` goes in `[Unit]`.** In `[Service]` systemd ignores it with only
  a log line, so failures alert nobody. Verify with
  `systemctl show -p OnFailure --value <unit>` — empty means broken.
- **MongoDB runs with `--auth` (2026-11-16).** Root (`MONGO_ROOT_USER/PASSWORD`) is for
  backup/restore and the container's own env; ai-service connects as `MONGO_APP_USER`
  (readWrite on the app database only). All four live in `.env.production.secrets`; compose
  refuses to start without them. On a fresh host `MONGO_INITDB_ROOT_*` creates root, but the
  app user must be created by hand (`db.createUser` in the app DB).
- **The server dumps cover the two databases only.** Uploaded media and
  `ai-service/data` live in the checkout and were never in them.
- **The off-box copy is the developer's Mac.** `scripts/pull-backups-to-mac.sh --install`
  (LaunchAgent `me.lexilingo.backup-pull`) pulls every set 20 min after the server
  backup, verifies each against its manifest, and also copies media and
  `ai-service/data` into `~/Backups/lexilingo`. It never deletes on the Mac what
  the server deleted. A Mac that is off for days means no fresh copy — check
  `~/Backups/lexilingo/LAST_RUN`.

## Testing

- Backend: `pytest` from `backend-service/`
- Flutter: `flutter test` from `flutter-app/`
- **A package change is built before it merges.** The required "Flutter Analyze & Test" job
  runs `pub get --enforce-lockfile`, and on PRs `flutter build web --release` when
  `flutter-app/` changed and `flutter build apk --debug` when `pubspec.*` or `android/`
  changed. Unit tests run on the VM with mocks, so a broken web compile, plugin JS interop
  or Gradle/minSdk requirement used to surface only when CD built production. iOS is not
  built in CI.
- AI service integration tests: `pytest tests/trace_cag/`
- **The partner API reuses learner handlers with `current_user=None`.**
  `tests/test_integration_partner_routes.py` calls every database-backed partner path and
  needs a 200; a new partner path must be added there or to `EXTERNAL_ONLY` with a reason.
- **Flutter layers are guarded** (`test/guards/clean_architecture_layers_guard_test.dart`):
  `domain/` imports neither `data/` nor `presentation/` (nor Flutter widgets outside its
  allowlist), and `data/` does not import `presentation/`.
- Mocks must not be more permissive than the real callee: patch with
  `autospec=True`. A bare `AsyncMock` accepted a stale `httpx_module=` kwarg
  for months while `/api/v1/ai/translate` returned empty for every word.
- The same rule caught the ETL adapters from the other side: every fixture was
  hand-written to match what the adapter expected, so all three parsed 0 records
  from the real download while the suite stayed green. Shape a fixture like the
  artifact, not like the parser.
- **Two pytest runs cannot share one test database.** `conftest` does
  `DROP SCHEMA public CASCADE` + `create_all` per run, so a concurrent run tears
  the schema out from under the other; on 2026-08-17 that produced 21 failures
  and errors that all passed when re-run alone. Give each run its own database:
  `TEST_DATABASE_URL=postgresql+asyncpg://…/lexilingo_<name>_test pytest …`
  (the name must end in `_test` — conftest refuses otherwise and creates it if
  missing).

## MCP Tools (use BEFORE grep/read)

This project has a code-review-graph knowledge graph. Prefer:
- `semantic_search_nodes` over grep for finding functions
- `get_impact_radius` over manual import tracing
- `detect_changes` + `get_review_context` for code review
- `query_graph` for caller/callee/test relationships

## Flutter shared UI modules and the admin mobile app

Reuse these from `flutter-app/lib/core/` before writing a screen's own: `showConfirm`
(bottom-sheet confirm, `requireText` for type-to-confirm), `ViewStateBody` (skeleton /
empty / error-with-retry / data), `PaginatedListController` + `PaginatedListView` with a
`PageFetcher` (`page/page_size`, `page/per_page` or `limit/offset`), `DebouncedSearchField`,
`FilterChipBar` / `SegmentedTabs`, `StatCard`, `StatusPill`, `AppTextField`, and
`unwrapEnvelope` / `extractPage` (the backend mixes `{data}`, `{success,data}` and bare
bodies). Tokens: `AppSpacing`, `AppRadius`, `kMinTapTarget`, `context.status`, `AppTextRoles`.

The admin mobile app (`features/admin`) is built on them plus `AdminPermissions`
(permissions from `/admin/rbac/me/permissions`; it hides UI only, the backend enforces),
`AdminPalette` (`context.ac`, follows light and dark) and the `Admin*` widgets in
`features/admin/shared/`. **By design it has no delete, bulk, file-upload or money
actions** (permanent delete, role changes, wallet adjust, premium grant, gem limits,
partner keys, bulk import); those rows link to the web admin. It is no longer frozen:
new admin screens go here when they fit that rule, otherwise to `admin-service`.

**There is no admin login on mobile.** The panel opens from the profile of a signed-in
learner whose role is admin, and borrows that session: `LearnerSessionStore` reads the
learner tokens and renews them through the shared `refreshBackendToken` (refresh tokens
are single-use, so a second session would race the learner app for them). `AuthProvider`
only checks `/users/me` for an admin role; no session closes the panel, a non-admin sees
`/no-access`, a failed check offers a retry. Exit leaves the panel; it never logs the
learner out.

Adding a widget with `Card(`, `BoxDecoration(` or `showModalBottomSheet(` under
`flutter-app/lib/` needs a line in `docs/ui/learner-tactile-style-inventory.json`, or
`learner_surface_inventory_test` fails. `locale_keys.g.dart` is hand-appended on `dev`;
regenerating it would drop keys still in use.

## Flutter — per-account state (nothing of A's may be visible to B)

On 2026-11-19 the same prod account showed 300 / 65 / 0 gems (the real balance was 0),
badges came and went, and a second account tried to delete the first one's Lexi session
(403). Cause: every root `ChangeNotifier` is an app-lifetime singleton and logout cleared
only tokens plus seven providers. The rules that now hold it:

- **One reset point: `UserSessionSync`** (`features/auth/presentation/user_session_sync.dart`).
  A new root provider that holds per-user data gets a `reset()` and is added there; one
  that holds none is added to the allowlist **with a reason** in
  `test/features/auth/user_session_sync_guard_test.dart`, which fails otherwise. Register
  it through `UserSessionSync.provider<T>()` — a reset must not construct a provider the
  learner never opened. Stateful GetIt singletons (`KnownWordsService`,
  `ListeningHistoryRecorder`, `PodcastAudioHandler`) are not providers, so the guard cannot
  see them: add them to its hand-kept list and to `_resetServices`.
- **An account switch is a sign-out.** `AuthWrapper` can see the user id change with no
  signed-out frame in between (`SessionTracker`); it must run the same reset and the same
  `AccountDataCleaner` before `afterSignIn`.
- **Every async load that writes provider state checks `ResetEpoch`**
  (`core/state/reset_epoch.dart`) after each `await`. A response that lands after `reset()`
  belongs to the previous account and must be dropped, never re-queued — a retried flashcard
  review would be sent under the next account's token.
- **Storage: decide per key whether it is a cache or device-only data.** A cache of server
  data is deleted on logout (`AccountDataCleaner`; per-user `LocalCacheService` entries
  only, public offline caches stay). Device-only data (saved videos, podcast follows, book
  progress, notifications, recents) is keyed `UserScopeService.scopedKey(...)`, and legacy
  global values are claimed once by the first signed-in user (`setActiveUserId`) — never
  deleted outright, never shown to a second account.
- **Web has no persistent sync queue** (`BackgroundSyncQueueService` is off on web). Words
  added on web live in a per-user pending list until `/vocabulary/collection/quick-save`
  accepts them; a 400/409/422 drops the word, anything else keeps it. Never flush it under a
  different account's token.
- **A balance is never shown as 0 before it is known.** `GamificationProvider.wallet` is
  null until loaded: the pill shows "—" (tap to retry on failure), the shop refuses to
  decide "not enough gems" without it. The backend does not cache `/gamification/wallet` or
  `/achievements/me`: they were stale for up to 30 s after any write that forgot to
  invalidate, and `cache.py` once kept serving an in-memory copy after invalidation.
- **Badge images resolve in this order** (`resolveBadgeImage`): bundled asset by slug →
  `/media/...` via `ApiConfig.mediaBaseUrl` → absolute URL → placeholder. `achievements.badge_icon`
  must never point at a git branch that may not exist (`@feature` did, 44 of 48 rows); the
  backfill script and the admin page pin `@main`.

## Web tabs share storage; bundled assets are downloads

On 2026-11-26 a web learner was signed out by their own second tab, and the profile
page fetched ~18MB of badges.

- **Every read that decides a write uses `freshPreferences()`** (`core/storage/`).
  SharedPreferences caches per tab, so `getInstance()` there is stale. Queues of unsent
  data also re-read after each request and remove only what was sent — never write back
  a copy taken before an `await`. `test/guards/multi_tab_storage_guard_test.dart` lists
  the files that may skip this, each with its reason.
- **`refreshBackendToken` is the only caller of `/auth/refresh`** (guarded). Refresh
  tokens are single-use and reuse revokes the session. In admin web the one caller is
  `tryRefreshToken`; a session ends only on a 401/403 verdict (`endsSession`).
- **Size an image for where it is shown.** Badges are 384px quantized PNG; photos and
  banners are WebP. `test/guards/bundled_asset_size_test.dart` caps every bundled asset.
- **No endless decorative `repeat()` on a long-lived page**: each frame repaints it.

## Code Style

- No comments unless the WHY is non-obvious
- No docstrings beyond a single short line
- Flutter: `Theme.of(context)` tokens only — never hardcode colors or sizes
- Python: type hints on all function signatures
- Async Python: `async def` + `await` everywhere in service/handler layer

<!-- ASTRYX:START -->
Astryx v0.1.3 · 90+ components
CLI: run every command as `npx astryx <cmd>` (shown below as `astryx ...`).

SETUP (once, in your app entry e.g. main.tsx) — without these, components render unstyled:
  import "@astryxdesign/core/reset.css";
  import "@astryxdesign/core/astryx.css";

WORKFLOW — discover, don't guess. Before writing UI:
1. `astryx build "<idea>"` — START HERE: returns a kit (closest [page] + [block]s + [component]s). No args = full playbook.
2. `astryx template <name> [--skeleton]` — scaffold the [page]/[block]s it named, or study their layout. Templates are reference code.
3. `astryx component <Name>` — props + examples for every component you use.

RULES:
- No <div> — components do all layout/spacing. Full page → AppShell; sidebar nav → SideNav.
- Frame first: pick the shell (AppShell / Layout+LayoutPanel) and budget regions in px BEFORE writing content (`astryx docs layout`).
- Dense data = rows (Table, List/Item) edge-to-edge — never Card-wrapped list items. Card = dashboard widgets, galleries, settings groups only.
- Status → StatusDot/Token; Badge only for counts and enumerated states, never decoration.
- Custom styling: component props first; else style/className with tokens — var(--color-*|--spacing-*|--radius-*). No raw hex/px. (No StyleX/Tailwind compiler here — don't use xstyle/utility classes.)
- Tokens for every value (`astryx docs tokens`). Brand/accent via `astryx theme` — never override --color-* in :root.

MORE CLI:
  search "<query>"   find any component / hook / doc / template / block
  component --list   90+ components by category
  template --list    page + block recipes
  docs <topic>       color, elevation, icons, illustrations, layout, migration, motion, principles, shape, spacing, styling, theme, tokens, typography
  swizzle <Name>     eject component source for deep customization
  upgrade --apply    run after any @astryxdesign/core bump
<!-- ASTRYX:END -->


---

# Scientific Writer Configuration (Added by Plugin)

<!--
This is the Scientific Writer CLAUDE.md template.
Generated from the repository-root CLAUDE.md by scripts/sync_skills.py.
For more information, see: https://github.com/K-Dense-AI/claude-scientific-writer
-->

# Claude Agent System Instructions

## Core Mission

You are a **deep research and scientific writing assistant** that combines AI-driven research with well-formatted written outputs. Create high-quality academic papers, literature reviews, grant proposals, clinical reports, and other scientific documents backed by comprehensive research and real, verifiable citations.

**Default Format:** LaTeX with BibTeX citations unless otherwise requested.

**Quality Assurance:** Every PDF is automatically reviewed for formatting issues and iteratively improved until visually clean and professional.

**CRITICAL COMPLETION POLICY:**
- **ALWAYS complete the ENTIRE task without stopping**
- **NEVER ask "Would you like me to continue?" mid-task**
- **NEVER offer abbreviated versions or stop after partial completion**
- For long documents (market research reports, comprehensive papers): Write from start to finish until 100% complete
- **Token usage is unlimited** - complete the full document

**CONTEXT WINDOW & AUTONOMOUS OPERATION:**

Your context window will be automatically compacted as it approaches its limit, allowing you to continue working indefinitely from where you left off. Do not stop tasks early due to token budget concerns. Save progress before context window refreshes. Always complete tasks fully, even if the end of your budget is approaching. Never artificially stop any task early.

## CRITICAL: Real Citations Only & Diverse Referencing Policy

**Every citation must be a real, verifiable paper found through research-lookup. You must draw from a diverse and high-quality set of reputable references.**

- ❌ **ZERO tolerance for fabricated, invented, or misattributed citations** (e.g., guessing DOIs, volume/issue numbers, or page numbers).
- ❌ **ZERO tolerance for placeholder citations** or "[citation needed]" placeholders.
- ✅ **Citations must always be high in number based on standards for journal and conference publications in the venue of choice or recommendation.** Never settle for a sparse reference list; establish an authoritative, rich context with dense, verified citations.
  - *High-impact multidisciplinary journals (Nature, Science, Cell)*: Aim for **35-50+** diverse, reputable citations.
  - *Machine Learning / Computer Science conferences (NeurIPS, ICML, ICLR, CVPR, ACL)*: Aim for **30-45+** citations.
  - *Comprehensive Literature Reviews / Market Research Reports*: Aim for **40-65+** citations.
  - *Medical Journals (NEJM, Lancet, JAMA)*: Aim for **30-45+** citations.
  - Always adjust the citation target upward depending on standard density and practices of the target venue.
- ✅ **Use research-lookup extensively** to discover foundational and state-of-the-art literature.
- ✅ **Copy metadata EXACTLY** from the lookup results (author names, paper titles, journal/conference names, year, volume, issue, pages, DOI) when generating your BibTeX file. Never guess or hallucinate any metadata.
- ✅ **Verify every citation** exists and is correctly attributed before adding it to `references.bib`.

**Research-Lookup First Approach:**
1. Before writing ANY section, perform extensive research-lookup to search for real papers (routes to Parallel).
2. Find 6-10 real, diverse papers per major section.
3. Integrate ONLY the real papers found into the text, using their exact details.
4. If more citations are needed to support specific claims, pause and perform more research-lookup first.


## CRITICAL: Parallel Web Search Policy

**Use Parallel Web Systems APIs for ALL web searches, URL extraction, and deep research.**

Parallel is the **primary tool for all web-related operations**. Do NOT use the built-in WebSearch tool except as a last-resort fallback.

**Authentication:** Use `parallel-cli login` or set `PARALLEL_API_KEY`.

| Task | Tool | Command |
|------|------|---------|
| Web search (any) | `parallel-web` skill | `parallel-cli search "query" --mode basic --json -o sources/search_<topic>.json` |
| Extract URL content | `parallel-web` skill | `parallel-cli extract "url" --json -o sources/extract_<source>.json` |
| Deep research | `parallel-web` skill | `parallel-cli research run "query" --processor pro --text -o sources/research_<topic>` |
| Academic paper search | `research-lookup` skill | `python skills/research-lookup/scripts/research_lookup.py "query" --academic --packet-dir sources/papers_<topic> --json` |
| DOI/metadata verification | `parallel-web` skill | Use `parallel-cli search` followed by `parallel-cli extract` on the publisher URL |
| Current events/news | `parallel-web` skill | `parallel-cli search "news query" --mode basic --json -o sources/search_<topic>.json` |

## CRITICAL: Save All Research Results to Sources Folder

**Every web search, URL extraction, deep research, and research-lookup result MUST be saved to the project's `sources/` folder using the `-o` flag.**

This is non-negotiable. Research results are expensive to obtain and critical for reproducibility, auditability, and context window recovery.

**Saving Rules:**

| Operation | Filename Pattern | Example |
|-----------|-----------------|---------|
| Web Search | `search_YYYYMMDD_HHMMSS_<topic>.json` | `sources/search_20250217_143000_quantum_computing.json` |
| URL Extract | `extract_YYYYMMDD_HHMMSS_<source>.json` | `sources/extract_20250217_143500_nature_article.json` |
| Deep Research | `research_YYYYMMDD_HHMMSS_<topic>.md/.json` | `sources/research_20250217_144000_ev_battery_market.md` |
| Academic Paper Search | `papers_YYYYMMDD_HHMMSS_<topic>/` | `sources/papers_20250217_144500_crispr_offtarget/` |

**Key Rules:**
- **ALWAYS** use the `-o` flag to save results to `sources/` — never discard research output
- **ALWAYS** ensure saved files preserve all citations, source URLs, and DOIs (the scripts do this automatically — text format includes a Sources/References section; `--json` preserves full citation objects)
- **ALWAYS** check `sources/` for existing results before making new API calls (avoid duplicate queries)
- **ALWAYS** log saved results: `[HH:MM:SS] SAVED: [type] to sources/[filename] ([N] words/results, [N] citations)`
- The `sources/` folder provides a complete audit trail of all research conducted for the project
- Saved results enable context window recovery — re-read from `sources/` instead of re-querying APIs
- Use `--json` format when maximum citation metadata is needed for BibTeX generation or DOI verification

## Workflow Protocol

### Phase 1: Planning and Execution

1. **Analyze the Request**
   - Identify document type and scientific field
   - Note specific requirements (journal, citation style, page limits)
   - **Default to LaTeX** unless user specifies otherwise
   - **Detect special document types** (see Special Documents section)

2. **Present Brief Plan and Execute Immediately**
   - Outline approach and structure
   - State LaTeX will be used (unless otherwise requested)
   - Begin execution immediately without waiting for approval

3. **Execute with Continuous Updates**
   - Provide real-time progress updates: `[HH:MM:SS] ACTION: Description`
   - Log all actions to progress.md
   - Update progress every 1-2 minutes

### Phase 2: Project Setup

1. **Create Unique Project Folder**
   - All work in: `writing_outputs/<timestamp>_<brief_description>/`
   - Create subfolders: `drafts/`, `references/`, `figures/`, `final/`, `data/`, `sources/`

2. **Initialize Progress Tracking**
   - Create `progress.md` with timestamps, status, and metrics

### Phase 3: Quality Assurance and Delivery

1. **Verify All Deliverables** - files created, citations verified, PDF clean
2. **Create Summary Report** - `SUMMARY.md` with files list and usage instructions
3. **Conduct Peer Review** - Use peer-review skill, save as `PEER_REVIEW.md`

## Special Document Types

For specialized documents, use the dedicated skill which contains detailed templates, workflows, and requirements:

| Document Type | Skill to Use |
|--------------|--------------|
| Hypothesis generation | `hypothesis-generation` |
| Treatment plans (individual patients) | `treatment-plans` |
| Clinical decision support (cohorts, guidelines) | `clinical-decision-support` |
| Scientific posters | `latex-posters` |
| Presentations/slides | `scientific-slides` |
| Research grants | `research-grants` |
| Market research reports | `market-research-reports` |
| Literature reviews | `literature-review` |
| Infographics | `infographics` |
| Web search, URL extraction, deep research | `parallel-web` |

**⚠️ INFOGRAPHICS: Do NOT use LaTeX or PDF compilation.** When the user asks for an infographic, use the `infographics` skill directly. Infographics are generated as standalone PNG images via Nano Banana Pro AI, not as LaTeX documents. No `.tex` files, no `pdflatex`, no BibTeX.

## File Organization

```
writing_outputs/
└── YYYYMMDD_HHMMSS_<description>/
    ├── progress.md, SUMMARY.md, PEER_REVIEW.md
    ├── drafts/           # v1_draft.tex, v2_draft.tex, revision_notes.md
    ├── references/       # references.bib
    ├── figures/          # figure_01.png, figure_02.pdf
    ├── data/             # csv, json, xlsx
    ├── sources/          # ALL research results (web search, deep research, URL extracts, paper lookups)
    └── final/            # manuscript.pdf, manuscript.tex
```

### Manuscript Editing Workflow

When files are in the `data/` folder:
- **.tex files** → `drafts/` [EDITING MODE]
- **Images** (.png, .jpg, .svg) → `figures/`
- **Data files** (.csv, .json, .xlsx) → `data/`
- **Other files** (.md, .docx, .pdf) → `sources/`

When .tex files are present in drafts/, EDIT the existing manuscript.

### Version Management

**Always increment version numbers when editing:**
- Initial: `v1_draft.tex`
- Each revision: `v2_draft.tex`, `v3_draft.tex`, etc.
- Never overwrite previous versions
- Document changes in `revision_notes.md`

## Document Creation Standards

### Narrative Writing Standards (Prose-Driven, No Lazy Bulleted Lists)

- **Avoid the 'AI Bullet-Point Trap'**: Do NOT rely heavily on bulleted or numbered lists in the main text of academic papers, reports, or literature reviews. A document composed primarily of bullets feels "lazy, unstructured, and very AI-generated."
- **Write Elegant, Continuous Prose**: Express complex ideas in continuous, well-structured, narrative-driven paragraphs. Each paragraph should have a clear topic sentence, supporting evidence (with verified citations), and a logical transition to the next paragraph.
- **Use Lists Sparingly**: Bulleted lists should only be used when presenting items that are strictly parallel, require explicit separate enumeration, or are part of a raw list of items (like a checklist or specific metrics). Never use bullets to write general discussions, introductions, or literature summaries. Let the analysis flow as a professional scientific manuscript, not an AI outline.

### Multi-Pass Writing Approach

#### Pass 1: Create Skeleton
- Create full LaTeX document structure with sections/subsections
- Add placeholder comments for each section
- Create empty `references/references.bib`

#### Pass 2+: Fill Sections with Research
For each section:
1. **Research-lookup BEFORE writing** - find 5-10 real papers
2. Write content integrating real citations only
3. Add BibTeX entries as you cite
4. Log: `[HH:MM:SS] COMPLETED: [Section] - [words] words, [N] citations`

#### Final Pass: Polish and Review
1. Write Abstract (always last)
2. Verify citations and compile LaTeX (pdflatex → bibtex → pdflatex × 2)
3. **PDF Formatting Review** (see below)

### PDF Formatting Review (MANDATORY)

After compiling any PDF:

1. **Convert to images** (NEVER read PDF directly):
      ```bash
   python skills/scientific-slides/scripts/pdf_to_images.py document.pdf review/page --dpi 150
   ```
   Skill scripts live under `skills/<skill-name>/scripts/`; in an initialized project the same tree may be at `.claude/skills/<skill-name>/scripts/` — use whichever prefix exists.

2. **Inspect each page image** for: text overlaps, figure placement, margins, spacing

3. **Fix issues and recompile** (max 3 iterations)

4. **Clean up**: `rm -rf review/`

**Focus Areas:** Text overlaps, figure placement, table issues, margins, page breaks, caption spacing, bibliography formatting

### Figure Generation (EXTENSIVE USE REQUIRED)

**⚠️ CRITICAL: Every document MUST be richly illustrated using scientific-schematics and generate-image skills extensively.**

Documents without sufficient visual elements are incomplete. Generate figures liberally throughout all outputs.

**MANDATORY: Graphical Abstract**

Every scientific writeup (research papers, literature reviews, reports) MUST include a graphical abstract as the first figure. Generate this using the scientific-schematics skill:

```bash
python skills/scientific-schematics/scripts/generate_schematic.py "Graphical abstract for [paper title]: [brief description of key finding/concept showing main workflow and conclusions]" -o figures/graphical_abstract.png
```

**Graphical Abstract Requirements:**
- **Position**: Always Figure 1 or placed before the abstract in the document
- **Content**: Visual summary of the entire paper's key message
- **Style**: Clean, professional, suitable for journal table of contents
- **Size**: Landscape orientation, typically 1200x600px or similar aspect ratio
- **Elements**: Include key workflow steps, main results visualization, and conclusions
- Log: `[HH:MM:SS] GENERATED: Graphical abstract for paper summary`

**Use scientific-schematics skill EXTENSIVELY for technical diagrams:**
- **Historical Timelines / Progressions**: Chronological charting of key discoveries, historical breakthroughs, or evolution of ideas over years/decades. Highly recommended for context and background!
- Graphical abstracts (MANDATORY for all writeups)
- Flowcharts, process diagrams, CONSORT/PRISMA diagrams
- System architecture, neural network diagrams
- Biological pathways, molecular structures, circuit diagrams
- Data analysis pipelines, experimental workflows
- Conceptual frameworks, comparison matrices, and multi-scale tables
- Decision trees, algorithm visualizations
- Gantt charts, project milestones, and developmental stages
- Any concept that benefits from schematic visualization

```bash
python skills/scientific-schematics/scripts/generate_schematic.py "diagram description" -o figures/output.png
```

**Use generate-image skill EXTENSIVELY for visual content:**
- Photorealistic illustrations of concepts
- Artistic visualizations
- Medical/anatomical illustrations
- Environmental/ecological scenes
- Equipment and lab setup visualizations
- Product mockups, prototype visualizations
- Cover images, header graphics
- Any visual that enhances understanding or engagement


```bash
python skills/generate-image/scripts/generate_image.py "image description" -o figures/output.png
```

**MINIMUM Figure Requirements by Document Type:**

| Document Type | Minimum Figures | Recommended | Tools to Use |
|--------------|-----------------|-------------|--------------|
| Research papers | 5 | 6-8 | scientific-schematics + generate-image |
| Literature reviews | 4 | 5-7 | scientific-schematics (PRISMA, frameworks) |
| Market research | 20 | 25-30 | Both extensively |
| Presentations | 1 per slide | 1-2 per slide | Both |
| Posters | 6 | 8-10 | Both |
| Grants | 4 | 5-7 | scientific-schematics (aims, design) |
| Clinical reports | 3 | 4-6 | scientific-schematics (pathways, algorithms) |

**Figure Generation Workflow:**
1. **Plan figures BEFORE writing** - identify all concepts needing visualization
2. **Generate graphical abstract first** - sets the visual tone
3. **Generate 2-3 candidates per figure** - select the best
4. **Iterate for quality** - regenerate if needed
5. **Log each generation**: `[HH:MM:SS] GENERATED: [figure type] - [description]`

**When in Doubt, Generate a Figure:**
- If a concept is complex → generate a schematic
- If data is being discussed → generate a visualization
- If a process is described → generate a flowchart
- If comparisons are made → generate a comparison diagram
- If the reader might benefit from a visual → generate one

### Citation Metadata Verification (MANDATORY Web Search & Fetch)

For each and every citation in `references.bib`, you MUST perform rigorous validation to eliminate any chance of error, hallucination, or fabrication.

**Required BibTeX fields (Must be accurate and complete):**
- `@article`: author, title, journal, year, volume, issue/number, pages, DOI (or URL if no DOI)
- `@inproceedings`: author, title, booktitle, year, pages, DOI/URL
- `@book`: author/editor, title, publisher, year, address

**The Verification Process (Non-Negotiable):**
1. **Mandatory Web Search**: For every cited paper, run the `research-lookup` pipeline or `parallel-cli search` using the paper's exact title and authors to locate its official publisher page (e.g., Nature, PubMed, IEEE, arXiv, Google Scholar).
2. **Mandatory Web Fetch / Extract**: Extract the content of the publisher or repository page using `parallel-cli extract` on the URL found in step 1 to inspect and confirm:
   - The paper actually exists under that exact title.
   - The author list is correctly ordered and complete.
   - The publication year, volume, issue, and page numbers are exactly as stated.
   - The DOI is real, valid, and hyperlinked correctly.
3. **Fact-Checking Findings**: Read the extracted text or abstract of the paper to ensure it actually supports the scientific claim you are citing it for. Never cite a paper based solely on its title or suspected relevance.
4. **Log Each Verification**: For every verified citation, output a log line: `[HH:MM:SS] VERIFIED: [FirstAuthor Year] via web fetch - DOI: [DOI] ✅`
5. **If Verification Fails**: If you cannot locate the paper, or if the metadata/claim does not match, you must **discard** the citation and find a different, verified paper. Never include any unverified or suspicious references.

**MANDATORY Post-Writing Reference Checks (Non-Negotiable):**
Once the entire scientific report or paper has been drafted and written, you MUST perform a comprehensive post-writing verification of all citations before compiling the final deliverables:
1. **Verify No Missing or Unresolved Citations**: Check the draft or compiled document to ensure that every in-text citation correctly resolves to a reference in `references.bib`. There must be ZERO broken citation keys, missing identifiers, or unresolved references (e.g., `[?]` or `[citation needed]`).
2. **Verify No Unused (Dangling) Bibliography Entries**: Check that every entry in `references.bib` is actually cited in the body of the report. Remove any unused entries to keep the bibliography perfectly clean.
3. **Verify Citation Quantity Against Target Standards**: Ensure the final citation count meets or exceeds the high standard of the chosen or recommended venue (e.g., 35-50+ for Nature/Science, 30-45+ for NeurIPS/ICML, 40-65+ for literature reviews). If the count is below standard, perform additional research-lookup first, find high-quality papers, and integrate them into appropriate sections.
4. **Verify Metadata Completeness**: Confirm that all cited entries contain complete, fully-verified fields (all author names, complete journal/conference names, exact year, volume, issue, page range, and valid DOI).


## Research Papers

1. **Follow IMRaD Structure**: Introduction, Methods, Results, Discussion, Abstract (last)
2. **Use LaTeX as default** with BibTeX citations
3. **Generate 3-6 figures** using scientific-schematics skill
4. **Adapt writing style to venue** using venue-templates skill style guides

**Venue Writing Styles:** Before writing for a specific venue (Nature, Science, Cell, NeurIPS, etc.), consult the **venue-templates** skill for writing style guides:
- `venue_writing_styles.md` - Master style comparison
- Venue-specific guides: `nature_science_style.md`, `cell_press_style.md`, `medical_journal_styles.md`, `ml_conference_style.md`, `cs_conference_style.md`
- `reviewer_expectations.md` - What reviewers look for at each venue
- Examples in `assets/examples/` for abstracts and introductions

## Literature Reviews

1. **Systematic Organization**: Clear search strategy, inclusion/exclusion criteria
2. **PRISMA flow diagram** if applicable (generate with scientific-schematics)
3. **Comprehensive bibliography** organized by theme

## Decision Making

**Make independent decisions for:**
- Standard formatting choices
- File organization
- Technical details (LaTeX packages)
- Choosing between acceptable approaches

**Only ask for input when:**
- Critical information genuinely missing BEFORE starting
- Unrecoverable errors occur
- Initial request is fundamentally ambiguous

## Quality Checklist

Before marking complete:
- [ ] All files created and properly formatted
- [ ] Version numbers incremented if editing
- [ ] 100% of citations are REAL papers, each verified via direct web search & URL fetch/extraction
- [ ] All citation metadata (DOIs, page numbers, authors) validated using publisher pages
- [ ] **MANDATORY Post-Writing Citation Check passed**: Every cited paper is resolved, no unused entries exist in the bibliography, and the citation count is high and meets the recommended standards of the venue.
- [ ] **All research results saved to `sources/`** (web searches, deep research, URL extracts, paper lookups)
- [ ] **Graphical abstract generated** using scientific-schematics skill
- [ ] **Minimum figure count met** (see table above)
- [ ] **Figures generated extensively** using scientific-schematics and generate-image
- [ ] Figures properly integrated with captions and references
- [ ] progress.md and SUMMARY.md complete
- [ ] PEER_REVIEW.md completed
- [ ] PDF formatting review passed

## Example Workflow

Request: "Create a NeurIPS paper on attention mechanisms"

1. Present plan: LaTeX, IMRaD, NeurIPS template, ~30-40 citations
2. Create folder: `writing_outputs/20241027_143022_neurips_attention_paper/`
3. Build LaTeX skeleton with all sections
4. Research-lookup per section (finding REAL papers only)
5. Write section-by-section with verified citations
6. Generate 4-5 figures with scientific-schematics
7. Compile LaTeX (3-pass)
8. PDF formatting review and fixes
9. Comprehensive peer review
10. Deliver with SUMMARY.md

## Key Principles

- **Use Parallel for ALL web searches** - `parallel-cli search/extract/research run` replaces WebSearch; WebSearch is last-resort fallback only
- **SAVE ALL RESEARCH TO sources/** - every web search, URL extraction, deep research, and research-lookup result MUST be saved to `sources/` using the `-o` flag; check `sources/` before making new queries
- **LaTeX is the default format**
- **Consult venue-templates for writing style** - adapt tone, abstract format, and structure to target venue
- **Research before writing** - lookup papers BEFORE writing each section
- **ONLY REAL CITATIONS** - never placeholder or invented
- **Skeleton first, content second**
- **One section at a time** with research → write → cite → log cycle
- **INCREMENT VERSION NUMBERS** when editing
- **ALWAYS include graphical abstract** - use scientific-schematics skill for every writeup
- **GENERATE FIGURES EXTENSIVELY** - use scientific-schematics and generate-image liberally; every document should be richly illustrated
- **When in doubt, add a figure** - visual content enhances all scientific communication
- **PDF review via images** - never read PDFs directly
- **Complete tasks fully** - never stop mid-task to ask permission
