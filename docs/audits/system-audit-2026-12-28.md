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

Counted before the fixes of this round. Least complete: social (61%), vocabulary (84%), voice (86%).

## Fixed in this round

#1274 to #1290, and the first security advisory.

## Next, in this order

1. Owner: store products and RevenueCat (D-009), a second LLM provider (D-008), the iOS push capability (#1299).
2. Reliability: a second worker (#1292), campaigns from Celery (#1291), reminders that claim before sending (#1305).
3. Learner features: report an AI answer (#1302), delete a saved word (#1300), mistakes from lessons (#1301), profile and feed (#1303).
4. Structure, only when a file is touched: large modules (#1296), import ratchet (#1297), dead chat stack (#1298), one Groq client (#1294), ai-service contract check (#1295).
5. Scale ai-service beyond one process (#1293) only when measured load asks for it.
