# XP and progress synchronization

## Data contract

The backend owns earned XP. Flutter never adds a displayed reward to a second
local total. `User.total_xp` is lifetime XP; `DailyActivity.xp_earned` is the
projection for a UTC calendar day; rolling seven-day activity is the sum of the
last seven UTC days. Weekly leaderboards use Monday-start UTC weeks. These
periods are deliberately different. CEFR skill evidence is distinct from the
numeric XP level.

A successful lesson, review or challenge claim records its completion/SRS,
ledger reward, lifetime total and daily/leaderboard projections in one database
transaction. All writers lock the user first and refresh the identity map.
First-pass lessons use the lesson ID; challenge claims use challenge/date;
reviews use a per-rating UUID retained by the Flutter delivery queue through
retries. Retrying one review is idempotent; reviewing a word again is a new event.
Generic XP clients cannot grant server-owned lesson/challenge/game/achievement
rewards. The trusted ledger field `counts_toward_daily_cap` preserves each
source's existing cap policy without accepting policy flags from clients.

The root Flutter `ProgressRefreshCoordinator` receives successful progress
mutation responses from the injected API client. It refreshes already built
providers; unopened pages load their first server snapshot normally. Writes
which complete during a refresh cause another pass. GETs spanning a mutation
refetch before delivering a response. Reads and retries keep their original
account epoch, including across token refresh; an old account's operation cannot
be dispatched under the next account's credentials. Generic public-content cache
TTLs are not used for mutable XP/leaderboard/proficiency snapshots.

Foreground, tab/route return and pull-to-refresh also reconcile retained state.
Failures keep the last successful data and expose a retry banner. The weekly
chart updates its animation when values change; its summary is labelled as
seven-day XP rather than lifetime XP.

## Unit milestones

Completing every playable lesson in a unit credits 10 gems to the learner's
wallet. A learner who finished before this feature can pass any lesson in that
unit again to collect the reward. Reading a roadmap never changes the balance.
The next lesson opens under the existing prerequisite rules regardless of game
participation.

Once the unit reward exists, the learner can open Word Scramble from the roadmap.
The client requests `GET /api/v1/games/word-scramble?protocol=2&unit_id=<uuid>`.
The server sets the course CEFR level and picks five words from the game catalog.
Three server-graded correct answers earn five additional gems. A skip or rescued
miss can restore XP under the usual game rules, but does not add a correct answer.

The server records one grant per account and unit for each of `unit_complete`
and `unit_scramble`. The grant, wallet credit and completion commit together.
Lesson completion reports `unit_gems_awarded`. Game completion reports
`bonus_gems_awarded`. Retrying the same game session returns its
original amount with `already_awarded`. Replaying a lesson completion returns
zero new gems. Neither retry changes the balance. After a lost response,
read the wallet and the roadmap's `reward_claimed` and
`bonus_claimed` flags to reconcile the UI. Clients hide this feature when the
server omits `reward_gems`.

See `backend-service/tests/test_unit_milestones.py` for the HTTP and database
checks, including concurrent completion and transaction rollback.

## Deployment and historical reconciliation

1. Back up the database, then run `alembic upgrade head` before deploying backend
   code. Migration `c2d4e6f8a013` adds the non-null trusted cap-policy field with
   a true default, preserving legacy ledger treatment.
2. Deploy the backend, then the Flutter app. Existing review clients may omit
   `review_id`; new clients send it for retry idempotency.
3. Audit a small account sample before applying historical repairs:

   ```sh
   python -m scripts.reconcile_rewards --user-id UUID
   python -m scripts.reconcile_rewards --user-id UUID --apply --report-file /secure/path/reward-repairs.jsonl
   ```

   Commands run from `backend-service` with the normal database configuration.
   Without `--user-id`, the tool processes up to `--limit` accounts (default1000),
   discovering them in batches of `--batch-size` (default100). Each account is
   committed separately. Protect reports as account data.
4. The report is fsynced before each apply commit and followed by a commit
   receipt. Review unresolved entries separately. The tool never increments or
   resets lifetime XP and never fabricates timestamps for unexplained balances.
   It backfills unambiguous missing ledger events and repairs projections only
   when evidence explains the account. Attempt-only lesson candidates require
   exact agreement between account XP and the complete ledger/candidate total;
   otherwise they are reported as `unconfirmed_lesson_credit`. Exact agreement
   is still a consistency check, not independent proof of an old payment, so
   review historical source evidence before applying. Repeated apply does not duplicate rows.
5. To preview rollback from a report:

   ```sh
   python -m scripts.reconcile_rewards --undo-report /secure/path/reward-repairs.jsonl
   python -m scripts.reconcile_rewards --undo-report /secure/path/reward-repairs.jsonl --apply --report-file /secure/path/reward-undo.jsonl
   ```

   Undo locks and verifies account/ledger/projection after-values before changing
   anything. Changed data is refused for manual review; subsequent activity must
   never be overwritten. Account XP and non-XP activity counters are preserved.

No production migration or historical repair is performed merely by adding this
code. Real-time updates from another device and a new offline conflict-resolution
protocol are outside this change; another device catches up on its next refresh
or foreground.

## Acceptance checks

- Open Home and Profile, complete a first-pass lesson and a game, then revisit
  both without pulling refresh. Lifetime totals, numeric level, today and the
  matching seven-day bars must agree with the corresponding API periods.
- Replay a completed lesson and retry the same claim/completion; no duplicate
  reward. Review the same word twice with different event IDs; both count.
- Complete activity while old GETs are in flight; return to a category, course
  detail, Progress and leaderboard. Retained results must converge to the new
  server values, without changing the selected league during background refresh.
- Fail a refresh, then reconnect/foreground/retry. Retain old numbers while
  showing failure; clear the failure only after successful reconciliation.
- Switch accounts while connectivity, headers or a401 refresh are pending. No
  old-user mutation may be sent with the new token and no old response may land.
- PostgreSQL regressions cover mixed-source concurrency, rollback/retry,
  idempotency, cached reads after commit, UTC boundary/period agreement and
  reconciliation dry-run/apply/guarded undo. Flutter regressions cover the event
  coordinator, HTTP races, review IDs and mounted chart value changes.

## Verification on 2026-11-29

- PostgreSQL: the original targeted88-test selection passed. A broader101-test
  run found one obsolete test assertion about an omitted source ID; after
  correcting it, the final service/integrity31-test selection passed. The
  additional challenge/review/ranking23-test selection also passed. Selections
  overlap; these are not totals for the entire backend test suite.
- The new migration passed upgrade/downgrade/upgrade on a disposable PostgreSQL
  database; the Alembic graph has one head. The complete old migration history
  was not replayed as part of that smoke test.
- Flutter:67 synchronization regressions passed in the main checkout. The course
  detail suite passed again after the final loading-state adjustment. Analyzer
  reported no errors with existing nonfatal diagnostics allowed.
- A full Flutter sweep reached2273 passed/1 skipped and found2 failures: the old
  empty-streak-on-error expectation (updated and passing in the final focused
  suite), and the preexisting missing `startLearning.errorBody` translation key
  in the course detail screen. That unrelated translation remains unchanged.
- Code/security review findings were addressed and rechecked. Production
  migration, historical repair and device-level manual acceptance checks were
  not executed.

## Why these rules exist (XP, rank, league, quests, content XP)

_Moved verbatim from `CLAUDE.md` on 2026-12-24: CLAUDE.md keeps the rule, this keeps the reason. Bracketed numbers are line ranges of `CLAUDE.md` at commit `c7bb6abf`._

[151-178]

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
  4-10 (ties share the higher prize) in cohorts with 3+ eligible members: verified, not
  `test`/seed, 100+ XP, 2+ days with league XP (an achievement day does not count), at most
  `HELD_ABOVE_XP` (above it held for an admin).
  One `UserRewardGrant` `league_week:<monday>` per payout, one completed `weekly_settlement`
  RankingAgentJob per week (the record that it settled). Weeks never move a tier.
  `league_reset` is gone (it reached preview only, and its apply was undone by `User.rank`).

[185-188]

- **Admin gifts and wallet adjustments are applied once per `X-Idempotency-Key`** (`services/admin_receipts.py`,
  `admin_request_receipts`): lock the shop item, then the learner, then the admin (`lock_users`), then `replayed_response`; the receipt, audit row,
  ledger, gems or items and notification share one commit. No header = the old behaviour (released clients). A client keeps
  its key until that body succeeds. A new admin route that hands something out follows the same order.

[238-341]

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
  `ContentTimeLedger` keeps, per learner and content, the next free id and the chunks not
  paid yet. An id answered 409 was used by an earlier visit or another device, so the next
  free one is searched with a doubling step (ids need not be contiguous); a chunk that met a
  network failure or 429 is retried every 5 minutes and on the next visit, up to 24 h. The
  same id is sent again after a lost reply, and then a 409 means it was paid, which is why
  `/xp/award` is not on the `ApiClient` resend list.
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
  (`routes/game_sessions.py` completion, `game_play_service`). In scramble and matching the third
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

[345-348]

- **Level milestone gems** (`services/level_rewards.py`, `GET /gamification/level-rewards`, `POST …/{level}/claim`): `LEVEL_REWARDS` maps numeric level → gems, claimed by the learner from the Home XP pill sheet. One `UserRewardGrant` (`level_reward:<n>`) per level under the user lock, gems through `WalletCRUD.add_gems`; GET never pays.
- **There is exactly one XP endpoint: `POST /xp/award`.** `POST /users/me/xp`
  took any `amount` the client sent with no cap, no dedup and no audit row; it
  was deleted (2026-10-01) and no client had ever called it.
