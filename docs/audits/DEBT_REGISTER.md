# Debt register

One row per shortcut that was left on purpose or found and not yet fixed. Add a row when you leave
one behind; close it (status `closed <date> #PR`) in the PR that fixes it. How to use it:
`.claude/skills/lexilingo-change/SKILL.md` §7. The `kaiser` agent's periodic audits land here too.

History: [technical-debt-register-2026-12-14.md](technical-debt-register-2026-12-14.md) — all 14 findings
(BE-01…AD-04) were fixed in that round and are not repeated here; only its residual deploy caveat is (D-001).

| id | area | debt | why it exists | how to close | opened | status |
|---|---|---|---|---|---|---|
| D-001 | ai-service | A chat retry can still create a duplicate record when MongoDB saved the turn but Redis did not record the reply, or the write outlived the 120 s claim. Redis loss makes idempotent chat requests answer 503. | AI-01 fixed the read-or-claim race; Redis and MongoDB still write separately (2026-12-14 register, "Lưu ý khi triển khai"). | Make the Mongo write conditional on the claim (idempotency key stored with the message, unique index) so a retry is a no-op. | 2026-12-14 | open |
| D-002 | backend | `MAX_SINGLE_AWARD`, `STREAK_MULTIPLIERS` and `XP_SOURCE_CAPS` are defined twice, in `app/routes/xp.py` (51-70) and `app/services/xp_service.py` (26-36), and `_calculate_streak_multiplier` in the route duplicates the service's; `tests/test_xp_routes.py` tests the route copy. | The constants moved into the service and the route kept its copies. | Import them from `xp_service` in the route, point the tests at the service. | 2026-12-24 | closed (#1198) |
| D-003 | backend | No guard catches a duplicated UPPER_CASE constant (D-002 went unnoticed). | Guards so far cover writers and imports, not constants. | AST test: an UPPER_CASE name assigned in two `app/` modules fails unless allowlisted with a reason. | 2026-12-24 | open |
| D-004 | backend | `POST /admin/questions/bulk-import` (CSV) creates `question_bank` rows that are active (`is_active` defaults to True) with no provenance or review state. | The importer predates reviewed AI questions. | Once the reviewed question bank lands: imported rows land inactive with `review_state` and a provenance entry, or are refused when AI-tagged. | 2026-12-24 | open |
| D-005 | backend | No per-item statistics for exam questions (facility, discrimination). | Too few responses per item to read them yet. | Compute once an item has 30+ responses; flag items that are too easy, too hard or discriminate negatively for review. | 2026-12-24 | open |
| D-006 | learning feedback | Writing and read-aloud feedback tips are static i18n strings per criterion and band, not written for the answer. | Out of scope for the first feedback release; an LLM tip needs its own abstain and quality gate. | LLM-written tip that quotes the answer, behind the grader's abstain rules and a daily cap. | 2026-12-24 | open |
| D-007 | analytics | Delayed retention has no "awaiting" count: concepts whose 7-day review is not yet due look the same as no data. | The north-star metric only counts reviews that happened. | Add `awaiting` (concepts with a qualifying observation whose next review is not due) to `delayed_retention` and the admin report. | 2026-12-24 | open |
| D-008 | ops | One LLM provider in prod: `GEMINI_API_KEY` is unset, so Groq failing leaves chat, content and grading with no fallback. | Only Groq keys are provisioned. | Provision Gemini (or another provider) in `.env.production.secrets` and verify the fallback path end to end. | 2026-12-24 | open |
| D-009 | ops / payments | The RevenueCat key is unset on prod, so in-app purchases cannot work. | Store products are not set up yet. | Set the key and products, test a sandbox purchase on Android and iOS. | 2026-12-24 | open |
| D-010 | data | Eighteen tables grow without retention: every `open:` entry in `app/core/table_growth.py` (the original nine plus nine found when the registry was built). | Each has readers that must move before pruning. | Follow [DATA_RETENTION.md](../operations/DATA_RETENTION.md) per table; the growth registry marks them `open:DATA_RETENTION#<anchor>`. | 2026-12-24 | open |
