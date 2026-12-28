# System audit, 2026-12-28

Seven read-only reviews (backend, AI service, app, admin and contracts, security, production, completeness) of `dev` at
`9b661106b`. Security details and production configuration are kept out of this public file; see the repository's draft
security advisories. Every item below has an issue with the label `audit-2026-12`.

## Verdict

The core is sound: one writer per kind of evidence and XP, lock order, server-side grading, architecture guards, gated
deploys with backup before migrations. No defect broke the core learning flow. Weak spots were the edges: work running
in the API process, pushes, IELTS, voice sessions, and store readiness on iOS.

## Completeness

385 rows of the functional inventory of 2026-12-25, minus 16 that are dead code, development only or documentation
errors: 369. Done = 1, partial = 0.5, missing = 0. Rows already marked done were carried forward, not tested again.

| View | Result |
|---|---|
| Engineering, without items waiting for the owner (keys, flags, product decisions) | 333 / 352 = 94.6% |
| What learners get today | 333 / 369 = 90.2% |

Counted before the fixes; see the recount below. Least complete: social (61%), vocabulary (84%), voice (86%).

## Fixed in this round

#1274 to #1290, and the first security advisory.

## Recount after the follow-up (#1308 to #1318)

Only the rows whose work landed were counted again: deleting a saved word, mistakes from lessons, the learner's day for
word of the day, public profiles, the activity feed, reminders, campaigns, the partner key scope and the grammar library.

| View | Result |
|---|---|
| Engineering | 338.5 / 352 = 96.2% |
| What learners get today | 338.5 / 369 = 91.7% |

The second number needs the owner: store products (D-009), a second LLM provider (D-008), a YouTube key (D-017), Apple
keys (D-023, #1299) and the product decisions in D-013 and D-016. The grammar library counts as built; its lessons stay
hidden until real texts are published.

## What is left

1. Owner: the list above, the apex redirect (D-022), old placement levels (D-012), and for D-010 the approval of the
   first deletion on production and the retention window of the audit log.
2. Waits for data: D-005, D-011, D-014. Waits for LLM quota: D-006, D-015.
3. D-025: drop the old reminder time-zone column in the next contract migration, after the backfill on production.
4. Scale ai-service beyond one process (#1293) only when measured load asks for it.
