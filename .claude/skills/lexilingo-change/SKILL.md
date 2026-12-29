---
name: lexilingo-change
description: "Use before planning, building or reviewing any LexiLingo change: one-entry-point table, definition of done per layer, data-growth, LLM-caller, docs, PR and debt rules."
---

# LexiLingo change checklist

`CLAUDE.md` holds the rules. This skill is the order to apply them in. Read it before you
plan, before you write code, and again before you review a diff.

## 0. Start

1. Work in your own worktree, never in the owner's checkout:
   `git fetch origin && git worktree add ../LexiLingo-wt/<slug> -b <type>/<slug> origin/dev`.
2. State the plan and the files you expect to touch. Wait for approval before anything
   destructive or production-affecting (prod data, env, compose, `gateway/`).
3. Before writing a new path for something that already happens elsewhere, find its row in
   the table below. If a row exists, call that entry point. If none fits, say so in the plan.
4. Use the code-review-graph tools (`semantic_search_nodes`, `query_graph` callers_of /
   tests_for, `get_impact_radius`) before grepping.

## 1. One entry point per concern

Never re-implement one of these. Extend it, or call it.

| Concern | Entry point (file) | Guard that enforces it |
|---|---|---|
| Pay XP for a lesson, review or challenge claim | `record_xp_reward` (`backend-service/app/services/xp_service.py`) | `tests/test_architecture_guards.py` (`ALLOWED_WRITES`) |
| Any other XP award (capped sources, achievements) | `award_xp_transaction` (`app/services/xp_service.py`); HTTP: only `POST /xp/award` | `tests/test_architecture_guards.py` |
| Daily activity row + weekly board row | `record_daily_activity` (`app/services/streak_service.py`) | `tests/test_architecture_guards.py` |
| Weekly league seat | `record_weekly_leaderboard_activity` (`app/services/streak_service.py`) | none — convention |
| Streak credit | `update_user_streak` via `award_xp_transaction` (`app/services/streak_service.py`) | `tests/test_streak_update_guard.py` |
| Skill scores from graded answers | `record_exercise_results_for_user` (`app/services/exercise_evidence.py`); fallible callers use `record_exercise_results_best_effort` | `tests/test_architecture_guards.py` |
| Concept mastery / FSRS schedule | `record_concept_observation` (`app/services/learner_state.py`) | `tests/test_architecture_guards.py` |
| Is this answer evidence? | `is_objective_evidence`, `UNMEASURED_SKILLS` (`app/services/proficiency_service.py`) | none — convention |
| Working or certified level change | `apply_level_change` then, after commit, `publish_level_change` (`app/services/cefr_level_service.py`); only the level exam passes `certified=` | `tests/test_architecture_guards.py` (`ALLOWED_WRITES`, `test_only_a_test_moves_the_certified_level`) |
| Rank tier | `rank_for_user` (`app/services/rank_service.py`) | `tests/test_architecture_guards.py` (`user.rank` writers) |
| Overall proficiency score | `ProficiencyService.weighted_overall` (`app/services/proficiency_service.py`) | none — convention |
| Which skill a lesson trains | `ProficiencyService.resolve_lesson_skill` (`app/services/proficiency_service.py`) | none — convention |
| Concept ids | `canonical_concept_id` (`app/services/concept_ids.py`) | none — convention |
| Publish a course | `content_evidence.course_readiness` via `CourseCRUD.publish_blockers` (`app/services/content_evidence.py`) | none — convention |
| Admin lesson edit | `_apply_lesson_update` (`app/routes/admin_courses.py`) | none — convention |
| Exercise shape | `exercise_shape_problems` (`app/models/course.py`) | none — convention |
| Learner-facing exercise payload | `_public_exercise` (`app/routes/learning.py`) | `tests/test_no_answer_keys_in_learner_responses.py` |
| Shop item types and effects | `ITEM_TYPE_REGISTRY` (`app/core/shop_catalog.py`) | `tests/test_shop_item_registry.py` |
| Admin hand-outs (gifts, wallet adjust) | `lock_users` + `replayed_response` (`app/services/admin_receipts.py`) | none — convention |
| Exclude seed/test accounts from metrics | `analytics_user_clause` / `role_test_account_ids` (`app/core/real_users.py`) | `tests/test_architecture_guards.py` (`test_test_accounts_are_filtered_in_one_place`) |
| Is this user premium now (read or write an entitlement) | `EntitlementService.is_active` / `require_premium` (`app/services/entitlement_service.py`, `app/core/dependencies.py`) | `tests/test_architecture_guards.py` (`test_premium_is_decided_in_one_place`) |
| Name or show one learner to another | `public_profile` (`app/core/public_profile.py`), `social_profiles` (`app/services/social_profiles.py`) | `tests/test_architecture_guards.py` (`test_other_learners_are_named_through_public_profile`) |
| Tell followers about a moment | `social_feed.publish_*` (`app/services/social_feed.py`) | `tests/test_architecture_guards.py` (`ALLOWED_WRITES`) |
| Text of an exception that is stored, answered or logged | `error_message` (`core/error_text.py` in backend-service and ai-service, change both); logs go through `install_safe_log_records` | `tests/test_error_text.py` in both |
| API refusals with a reason | `refusal` (`app/core/refusal.py`) | none — convention |
| Row lock for read-check-write (user row first, then the child row) | `lock_users` / `lock_row` (`app/core/db_locks.py`) | `tests/test_architecture_guards.py` (`SITTING_LOCKS`, sitting paths only) |
| Daily quest counters | `DAILY_CHALLENGE_TEMPLATES` + `CONTENT_QUEST_SOURCES` (`app/routes/challenges.py`) | `tests/test_challenges_routes.py` |
| Content XP pricing and budget | `CONTENT_BUDGET` (`app/services/content_xp_policy.py`) | none — convention |
| Client-claimed durations (`*_ms`, `*_seconds`, `duration*`, `time_spent*`) | declare `le=`/`lt=` on the request field (`app/schemas`, request models in `app/routes`) | `tests/test_architecture_guards.py` (`test_client_claimed_durations_are_bounded`) |
| Module constants (CEFR levels, endpoints, paths) | define once and import (`app/core/cefr.py`, `app/core/llm_endpoints.py`, `app/core/media_paths.py`) | `tests/test_architecture_guards.py` (`test_module_constants_are_defined_once`) |
| Live DB vs models | `app/services/schema_drift.py` | `tests/test_schema_drift.py` |
| LLM quota (abuse ceiling + Free cap) | `enforce_llm_quota` (`ai-service/api/core/quota_guard.py`); one shared counter `llm.free_tier`, charged per chat turn and per duplex voice turn (ticket only checks). A route reaching an `LLM_ENTRYPOINTS` name charges it or is classified in `LLM_QUOTA_EXEMPT` (admin/internal, or abuse ceiling only by design); add a new LLM service to `LLM_ENTRYPOINTS` | `ai-service/tests/test_architecture_guards.py` (`test_every_route_reaching_an_llm_is_classified`) |
| Groq request options | `_qwen_reasoning_overrides` / `_throttled_post_json` (`ai-service/api/services/trace_cag/llm_client.py`) | `ai-service/tests/test_architecture_guards.py` |
| Shape of an ai-service answer the app reads | `answers` / `event_stream` (`ai-service/api/models/app_contract.py`) | `ai-service/tests/test_app_contract.py` |
| Optional ai-service subsystem at boot | `lifespan` (`ai-service/api/main.py`) | `ai-service/tests/test_main_lifespan.py` |
| Observation payload allowlist | `app/schemas/learner_state.py` **and** `ai-service/api/services/learner_observation_spool.py` | none — change both by hand |
| Per-account reset (Flutter) | `UserSessionSync` (`flutter-app/lib/features/auth/presentation/user_session_sync.dart`) | `test/features/auth/user_session_sync_guard_test.dart` |
| Late async writes after logout | `ResetEpoch` (`flutter-app/lib/core/state/reset_epoch.dart`) | none — convention |
| Token refresh | `refreshBackendToken` (`flutter-app/lib/core/di/core_di.dart`) | `test/guards/multi_tab_storage_guard_test.dart` |
| Storage read that decides a write | `freshPreferences()` (`flutter-app/lib/core/storage/fresh_preferences.dart`) | `test/guards/multi_tab_storage_guard_test.dart` |
| Time spent on content | `ContentTimeTracker` (`flutter-app/lib/core/services/content_time_tracker.dart`) | none — convention |
| Client-graded activity | `SkillEventRecorder` (`flutter-app/lib/core/services/skill_event_recorder.dart`) | none — convention |
| Progress refresh after a mutation | `ProgressRefreshCoordinator` (`flutter-app/lib/core/services/progress_refresh_coordinator.dart`) | none — convention |
| Shared widgets (confirm, list, states) | `flutter-app/lib/core/` (`showConfirm`, `ViewStateBody`, `PaginatedListView`, …) | `test/core/navigation/learner_surface_inventory_test.dart` (inventory only) |
| Flutter layer direction | `data/` → `domain/` → `presentation/` | `test/guards/clean_architecture_layers_guard_test.dart` |
| Flutter cross-layer imports | baseline that only shrinks (`flutter-app/test/guards/import_ratchet_baseline.json`) | `test/guards/import_ratchet_guard_test.dart` |
| Bundled image size | `flutter-app/assets/` | `test/guards/bundled_asset_size_test.dart` |

A row marked "none — convention" is a candidate for a guard. If your change makes it easy to
break, add the guard or a `DEBT_REGISTER.md` row (section 7).

## 2. Definition of done, per layer

**backend-service**
- Async all the way: `async def` + `await`; no sync SQLAlchemy.
- Migrations are expand-only, with a `downgrade()` that undoes exactly one step; contract in a later PR.
- Models declare what the migration adds, so `schema_drift` stays clean.
- Money, XP and evidence writes have a test against a real database, not a MagicMock suite.
  Run it on its own DB: `TEST_DATABASE_URL=…/lexilingo_<slug>_test`.
- Patch with `autospec=True`. Shape fixtures like the real artifact.
- SQL is portable to SQLite (tests) and Postgres (prod): CASE, not `least()`.
- A new route that serves something to be answered goes into `test_no_answer_keys_in_learner_responses.py`.
- Refusals go through `refusal`; never a dict `detail`.
- A new partner path goes into `test_integration_partner_routes.py` or `EXTERNAL_ONLY`.

**ai-service**
- Routes → services → handlers; no business logic in routes.
- A new optional subsystem catches its own failure in `lifespan`; Mongo stays the only fatal one.
- Observation payload keys change in both allowlists in the same PR.
- Run the suite in slices (`tests/` minus big dirs, then `stt`, `trace_cag`, `benchmark`, `load`, `content_etl`).

**flutter-app**
- `flutter analyze` and the tests of the area you touched.
- A root provider with per-user data gets `reset()` in `UserSessionSync`; async loads check `ResetEpoch` after each `await`.
- A new `Card(`, `BoxDecoration(` or `showModalBottomSheet(` gets a line in `flutter-app/docs/ui/learner-tactile-style-inventory.json`.
- `Theme.of(context)` tokens only. New strings in all 7 locales (`assets/i18n/*.json`); append `locale_keys.g.dart` by hand.

**admin-service**
- `tsc -b` and `vitest run` (Vitest) pass.
- React Query keys carry every filter, so an old response never overwrites a new filter.
- New strings in `src/lib/i18n/en.ts` and `vi.ts`.

## 3. Data growth

- Every new table or growing column gets an entry in `backend-service/app/core/table_growth.py`
  (`catalog`, `bounded_per_user`, `rollup`, `pruned:<beat entry>` or `open:DATA_RETENTION#<anchor>`);
  `tests/test_table_growth_registry.py` fails otherwise. An `open:` table needs its own numbered
  section in `docs/operations/DATA_RETENTION.md`.
- Prefer a bounded rollup (one UPSERT row per user, day, key) over an append-only log.
- A pruned table names its beat task; never prune `xp_transactions` with a plain DELETE.

## 4. New LLM caller

- Groq requests carry `_qwen_reasoning_overrides`: route through `_throttled_post_json`, or spread it by hand.
- Put a daily cap on anything that runs per learner action, so it cannot starve chat of quota.
- When unsure, abstain and record why; never guess a score or an answer.
- A fallback logs what failed; a template fallback must not look like a success.
- A script that spends quota is dry-run by default (`--write` / `--run` to spend), with a token or call ceiling.

## 5. Docs

- `CLAUDE.md` is rules only: an order, at most three lines, naming the test or function that holds it.
- The story (incident, numbers, dates) goes into the PR body and the area doc the rule points to
  (`docs/LEARNER_MODEL_GLOSSARY.md`, `docs/xp-progress-sync.md`, `docs/runbooks/course-content-pipeline.md`,
  `docs/TRACE_CAG_PIPELINE.md`, `docs/operations/*`).
- Never delete a rule while moving text; move it.

## 6. Pull request

- Title `type(scope): subject` (`feat fix perf refactor docs test chore ci build style revert`).
- Fill **Deploy impact** and the three checkboxes (growth registry, debt register, CLAUDE.md rule).
- Report the tests you ran and their real result; never claim a check you did not run.
- Merge only with every check green; never release unless asked (`scripts/release.sh`).

When you review a diff (yours or another agent's):
1. `detect_changes` + `get_review_context`; list the concerns from section 1 the diff touches.
2. For each, confirm the diff calls the entry point rather than writing the row or field itself.
3. Check the layer's definition of done (section 2) item by item; a missing test is a finding.
4. Check every new table, column, LLM call and route against sections 3 and 4 and the answer-key guard.
5. Check that `CLAUDE.md` changes are rules, and that moved text was moved, not dropped.
6. Report findings with file and line; separate real risks from style.

## 7. Debt

- A shortcut you leave behind gets a row in `docs/audits/DEBT_REGISTER.md` (area, debt, why, how to close).
- Fixing a listed debt closes its row in the same PR.
- The `kaiser` agent audits periodically; its findings land in the same register.
