# Production audit fixes — 2026-12-04

This patch addresses the authenticated production audit and the reported Courses
HTTP 429 screen. It preserves the existing visual identity and backend rate limits.

## Behavior

- XP profile, progress summary, weekly progress, streak and user stats project the
  same effective streak: today/yesterday in UTC retain the stored count; older,
  missing or future dates display zero. Historical counters and the existing
  activity/freeze/restore rules are preserved. GET does not spend freezes or reset
  the historical streak. The existing monthly-restore bookkeeping is unchanged.
- Progress cache payloads retain their previous wire shape. A separate UTC-date
  marker rejects yesterday's and legacy undated cached results. Existing base-key
  invalidation still causes a miss, even when its date marker remains. Explicit
  freeze now invalidates progress/streak caches as activity and restore already do.
- Concurrent identical Courses reads share one request. Pagination and distinct
  filters retain their own results; explicit refresh still fetches fresh data.
- GET requests honor the backend's numeric `Retry-After` per API origin, avoiding
  retry bursts. Writes/authentication keep existing server enforcement. Responses
  from an obsolete account session cannot install a cooldown for its successor.
- Login fits signup into the initial normal-size mobile viewport, while small
  screens with enlarged text retain scrolling. Inputs and auth/onboarding controls
  have stable accessibility names; the welcome title is a semantic heading.
- Reader contents/list lines survive both prose normalization and pagination.
  Source offsets retain legacy whitespace lengths for existing bookmarks. The
  page slider announces localized current/total pages.
- Profile statistics show a skeleton until data exists, retry on initial failure,
  and retain loaded statistics while refreshing. Successfully loaded zeros remain
  real zeros.

## Evidence and verification

Production logs confirmed an actual per-client-IP burst across several endpoints,
with successful Courses reads approximately 50 seconds later. They did not show a
shared proxy-IP collision. The changes reduce duplicated reads and repeated retry
traffic; a genuinely exhausted IP budget still returns 429.

Regression tests cover five API streak surfaces, UTC rollover, rollback-compatible
cache payloads, cache invalidation, history/freeze preservation, and normal restore
after resumed activity using real PostgreSQL. Flutter tests cover responsive login,
semantics, profile lifecycle, reader structure/offsets, course races and cooldowns.

Before merging, run backend pytest against an isolated UTF-8 PostgreSQL database
whose name ends in `_test`, Flutter tests, and Flutter analysis using the CI flags.
The regular Ruff baseline and 15 Flutter analyzer diagnostics predate this patch;
none of those Flutter diagnostics are in files changed here.

Local release-build Playwright checks at 1440×1000, 768×1024, 390×844 and 360×800
confirmed signup was visible and no JavaScript page errors occurred. API responses
were fixtures; these checks do not certify authenticated production behavior.
Large-text/keyboard behavior is covered by Flutter widget tests, not a physical
mobile keyboard or screen reader.

## Follow-up: request amplification

A paced production trace measured 50 API requests after one login, including
five vocabulary-stat reads, four proficiency-profile reads and four notification
reads. There were no additional requests during a 15-second idle interval.
The trace did not establish an idle polling loop.

Profile activation called the global progress coordinator, which reloaded all
retained features. Browser resumes also changed the progress revision during
pending reads, forcing refetches. A failed full refresh retried after 3/6/12/24
seconds, amplifying a shared 120/minute and 1000/hour per-IP budget.

The follow-up patch:

- Shares only identical pending GETs, separated by resolved headers, session,
  progress revision and timeout. Responses are not cached after completion;
  writes and custom request-interceptor behavior remain independent.
- Loads Profile locally on passive activation, reusing successful results for
  30 seconds per user/session. Explicit pull/edit retains global refresh.
- Reuses successful global refreshes for two minutes on passive browser resume;
  foreground retries back off by 60/120/240/300 seconds without revision churn.
  Confirmed writes and explicit refresh still synchronize immediately.
- Returns Retry-After for the actual binding minute/hour/sliding-memory budget,
  and exposes retry/budget metadata through CORS. The client also accepts the
  structured retry delay when a gateway hides that header.

Limits, counting of rejected attempts, trusted proxies and fail-closed protection
are unchanged. A full hourly budget can require longer than 60 seconds to reset.

A controlled local-release-build trace against the same production API observed
34 login/Home requests versus 50 in the original production-web trace (32% fewer).
Vocabulary stats and proficiency profile each fell to one request. Three Profile
visits within the freshness window produced 6, 0 and 0 requests; five browser focus
hops and an idle interval produced none. No 429 occurred. This is one before/after
sample, not a production-deployment claim. Chrome web security was disabled only
for this localhost-to-production measurement; CORS was verified separately with
ASGI allowed-origin and disallowed-origin tests. No learning activity was submitted.

## Release verification

Merge/deploy remains an owner action. After deployment:

1. Confirm the deployed revision and run `scripts/smoke-prod.sh` against the API.
2. Compare the account's streak in Home, Profile, Game and all five API surfaces.
3. Navigate normally between Courses and Home; inspect request counts and 429
   handling without flooding production or raising the server limit.
4. Check login/signup at the four viewports, keyboard focus, password toggle and
   checkbox names; check Profile on a slow initial load and retry.
5. Open Alice's reader contents, use the page slider, resize and reopen a bookmark.
6. Inspect backend/AI logs and env/key metadata without printing values.

Do not submit learning activity, purchases or AI calls merely to perform this
read-only verification. Gutenberg fallback, production data, env/key rotation and
RQ6 runs are outside this patch. Restoring a historical streak without resumed
activity remains an existing separate policy issue; this patch does not invent an
activity day or change restoration eligibility.
