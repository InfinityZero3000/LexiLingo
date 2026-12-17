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
