# Learner model glossary

One place that defines every term the learner model uses: its range, where it is
defined, who writes it, who reads it, and what it gets confused with. Every
`file:line` below was checked against the tree at the time of writing; lines drift,
so search for the constant name if a line is off.

Paths are relative to the repository root. `bs` = `backend-service/app`,
`ai` = `ai-service/api`.

Contents: 1 Concept state, 2 Two "confidence"s, 3 Skill scores, 4 Levels,
5 state_epoch, 6 Mastery cut-offs, 7 TRACE-CAG overlay, 8 "Review", 9 Delayed retention.

## 1. Concept state (`LearnerConceptState`)

One row per (user, concept). Written only through `record_concept_observation`
(`bs/services/learner_state.py:642`) or the outbox worker via `apply_observation_event`
(`:566`); both call `evolve_state` (`:239`).

| Term | Range / value | Defined | Notes |
|---|---|---|---|
| `ALGORITHM_VERSION` | `"delta-fsrs-v5"` | `bs/services/learner_state.py` | Stamped on every write. v5: a `self_grade` observation is schedule-only (`SCHEDULE_ONLY_FORMATS`). |
| `STUDY_ALGORITHM_VERSION` | `"delta-fsrs-v3"` | `:40` | Used for `eval:` concepts through `algorithm_for` (`:181-185`); the learning-effectiveness study was pre-registered on v3. |
| model default `algorithm_version` | `"bkt-fsrs-v2"` | `bs/models/learner_state.py:38-43` | A placeholder, overwritten on every write. Not the version in use. |
| `mastery_probability` | 0.01 to 0.99 (`MIN_MASTERY`/`MAX_MASTERY`, `:45-46`) | model `:29`, update in `evolve_state` | **Not a Bayesian probability** despite the name: a delta rule, `posterior = prior + evidence * LEARNING_RATE * (target - prior)`, no transition, slip or guess parameters. `LEARNING_RATE` = 0.45 (`:44`). |
| `evidence` | `confidence * (1 - 0.35 * difficulty)` | `:290` in `evolve_state` | On correct non-first answers it is further multiplied by `_spacing_weight`. |
| v3 vs v4 prior | v3: `mastery * R(t)`; v4: `mastery` | `evolve_state` (`prior_mastery`) | v4 does not decay mastery before updating; forgetting lives in R(t) only. |
| `stability_days` | 0.25 to 3650 (`:47-48`) | model `:30` | Days until recall falls to 90%. First value from `_initial_stability` (`:188`), then grows by `STABILITY_GROWTH` 0.45 and `SPACING_BONUS` 1.6 (`:73-76`), shrinks on a lapse by `LAPSE_DECAY` 0.55 (`:77`). |
| `R(t)` (retrievability) | 0 to 1 | `_retrievability` `:158`; constants `FORGETTING_DECAY` -0.5, `FORGETTING_FACTOR` 19/81 (`:66-67`) | `R = (1 + 19/81 * t/S) ** -0.5`, so `R(S) = 0.9 = TARGET_RETENTION` (`:49`). R is P(recall given learned), not P(correct). |
| review interval | days | `_interval_days` `:164` | Exact inverse of R at 0.9, so interval = `stability_days`; floor 0.25. Stored as `next_review_at`. |
| `_spacing_weight` | 0.15 to 1.0 | `:175`; `MASSED_EVIDENCE_FLOOR` 0.15 (`:43`) | `0.15 + 0.85 * min(1, elapsed / interval)`. Applied only to a correct answer that is not the first; a wrong answer always counts in full. Cramming earns little. |
| `difficulty` (concept) | 0 to 1 | model `:31`; steps `DIFFICULTY_EASE_STEP` 0.04, `DIFFICULTY_LAPSE_STEP` 0.08 (`:78-79`) | Per-concept, learned. **Not** `difficulty_level`. |
| `difficulty_level` (exercise) | CEFR `A1`-`C2` | `ExerciseResult` / `bs/services/proficiency_service.py:60` | A property of one exercise; drives skill-score step size (section 3). Unrelated to concept `difficulty`. |
| `FORMAT_CONFIDENCE` | `true_false` .45, `multiple_choice` .65, `matching` .85, `reorder` .9, `fill_blank` / `translate` / `translation` 1.0, `self_grade` .6; default 1.0 (`DEFAULT_FORMAT_CONFIDENCE`) | `:95-108` | Multiplies the observation confidence in `record_concept_observation`. Stands in for a guess parameter. Pass `question_format` wherever it is known. |
| `SKILL_ANCHOR_PREFIX` | `"skill:"` | `:56` | A chat turn's skill payload. Gets no concept row (`apply_observation_event` marks it applied) and is excluded from `/concepts/due`. |
| `CHAT_SOURCE`, `CHAT_ERROR_WINDOW_DAYS` | `"chat"`, 14 | `services/learner_state.py` | Chat events are marked applied without touching a state; `chat_errors` in batch-get counts `incorrect` chat events in the window and feeds the struggling hint and `recent_error_signal`. |
| `STUDY_CONCEPT_PREFIX` | `"eval:"` | `:52` | Owned by the learning-effectiveness study. Excluded from `/concepts/due` and the recommender by `get_due_concepts_for_user` (`:449`). |

Who writes observations (all through `record_concept_observation`, except chat which goes
through the spool and `ingest_observations`):

| `source` | Writer | Base confidence | Format |
|---|---|---|---|
| `lesson_answer` | `bs/routes/learning.py:882` (only when the exercise carries `concept_id`; withheld for free-form writing) | 0.8 | exercise `question_type` |
| `exercise` | `bs/services/exercise_evidence.py` (`record_exercise_results_for_user`) | 0.8 | `question_format` |
| `vocab_review` | `bs/crud/vocabulary.py:672` | from `grade_to_observation` (`:205`) | `self_grade` |
| `game_lapse` | `bs/services/game_fsrs_service.py:70` | grade 1 (`GAME_LAPSE_QUALITY`, `:38`) | none |
| `chat` (always, for this route) | `bs/routes/learner_state.py`, from ai-service | 0.8 on a detected error, 0.6 otherwise (`ai/services/learner_observation_spool.py:622-623`); stored as evidence only, `apply_observation_event` never evolves a state from it (`CHAT_SOURCE`) | none |

Concept ids have one namespace, `canonical_concept_id` (`bs/services/concept_ids.py`):
`grammar:x`, `vocab:x`, `error:x`. KG ids (`concept:grammar.x`) are normalised on write.
Coverage of lesson exercises by `concept_id` is reported by
`scripts/audit_course_content.py --concept-coverage` and as `concept_coverage` in
`course_readiness` (informational, never a publish blocker).

## 2. Two "confidence"s

They share a name and nothing else.

| | Observation confidence | Skill confidence |
|---|---|---|
| Meaning | How decisive one event is, scales the update | How well the learner is measured on a skill (volume) |
| Range | 0 to 1 | 0 to 1 |
| Defined | `grade_to_observation` `bs/services/learner_state.py:205` (0.2 + 0.8 * decisiveness of the 0-5 grade); times `FORMAT_CONFIDENCE` (`:95`) | `ProficiencyService._score_confidence` `bs/services/proficiency_service.py:385`: `min(1, counted exercises / 50)`; `CONFIDENCE_FULL_EXERCISES` = 50 (`:46`) |
| Scope | Per event | Cumulative `exercises_completed`; `conversation_turn` is not counted (`UNCOUNTED_EXERCISE_TYPES`, `:83`) |
| Written by | The writers in section 1 | `record_exercise_results_for_user` (`bs/services/exercise_evidence.py`) |
| Read by | `evolve_state` | `weighted_confidence` (`:363`; a missing measured skill counts as 0, speaking and writing are ignored) feeds the level-check progress display against `LevelThreshold.min_skill_confidence`: A2 0.2, B1 0.35, B2 0.5, C1 0.7, C2 0.85 (`bs/schemas/proficiency.py:155,168,182,197,212`). The promotion exam does not read it. |

Suggestion, not implemented: rename the first `evidence_weight` and the second
`measurement_coverage`. Both are stored and serialised under `confidence`, so the rename
touches schemas and clients.

## 3. Skill scores (CEFR engine, `UserSkillScore`)

Separate from concept state. Fed by `record_exercise_results_for_user`, and only by
server-graded objective evidence (`is_objective_evidence`): self-graded flashcards
(`vocab_review`), chat turns, on-device pronunciation and client-reported results count as
activity only (`SkillDailyStat.attempts`; correct/score/difficulty stay 0 for them). Speaking
and writing are not measured (`UNMEASURED_SKILLS`): no score is written, required or shown;
the old rows were deleted by migration `f7a8b9c0d1e2` (daily attempts kept, graded columns
zeroed), the profile, learner card and recommender skip them anyway and `overall_score` is
recomputed on read; the stored `user_proficiency_profiles.overall_score` is not read by anything.
A flashcard self-grade schedules its concept through `crud/vocabulary.py`, using
`schedule_only` to update FSRS review timing without changing mastery.
`apply_observation_event` marks events with `source="chat"` applied without writing
`LearnerConceptState` or changing the review date.

| Term | Value | Defined |
|---|---|---|
| `SKILL_WEIGHTS` | listening, speaking, reading, writing 0.20 each; vocabulary, grammar 0.10 each | `bs/services/proficiency_service.py:34` |
| `weighted_overall` | weighted mean over measured skills (skills with no score, and speaking and writing, left out, not zero; the other weights renormalise) | `:337`; the one overall score |
| `evidence_ceiling(level)` | what a perfect answer at that level is evidence for: the next level's floor. A1 55, A2 65, B1 72, B2 80, C1 90, C2 100 | `:90` |
| `EASY_ITEM_EXPECTED_SCORE` | 80 | `:57`: below the learner's score, an answer pulls it down in proportion to the shortfall from 80 |
| `MAX_SCORE_STEP` | 0.15 | `:50`: cap on one exercise's step |
| `LEVEL_DIFFICULTY_MULTIPLIER` | A1 0.5, A2 0.7, B1 1.0, B2 1.3, C1 1.6, C2 2.0 | `:60`: scales the step size, not the target |
| Start point | floor of the learner's current level when a skill has no score | `:305-308` |
| Update | one EMA step per exercise; target = `score/100 * evidence_ceiling`; `is_correct` is a label for accuracy stats only | `calculate_skill_score` `:259` |
| `UNCOUNTED_EXERCISE_TYPES` | `{"conversation_turn"}`: counts toward neither volume, accuracy nor confidence | `:83` |
| `UNMEASURED_SKILLS` / `UNVERIFIED_EXERCISE_TYPES` | `{speaking, writing}` / `{vocab_review, conversation_turn, pronunciation, pronunciation_word}`: never evidence | `is_objective_evidence` |

### Feedback mode: formative, never evidence

`LESSON_PRODUCTIVE_GRADING_MODE` is `off | shadow | feedback` (anything else is `off`, logged once).
`shadow` stores the ai-service grade of written and read-aloud lesson answers on
`QuestionAttempt.productive_grade`; `feedback` does the same and also lets the learner read
`GET /learning/attempts/{id}/feedback` (owner only, others 404; 404 `feedback_disabled` in any other mode).
That endpoint is a *view* of the stored grade (`feedback_view`): per criterion a band
(`strong` = rubric 3, `partly` = 2, `focus` = 0-1) and the learner's own quoted words, or for read-aloud
what the recogniser heard and a band (`strong` from 85, `partly` from 70, the grader's pass line).
It never carries a score, pass flag, subscore, reference answer or model name, and it feeds nothing:
`UNMEASURED_SKILLS` and `is_objective_evidence` are unchanged, so these grades are not skill evidence, do
not move a level and are not in `weighted_overall` or the exam. Feedback is formative; evidence needs the
human-label gate first. Test accounts are graded in `feedback` mode (so the owner can check it on prod) but
never enter the monitoring rollup; in `shadow` they are not graded at all.

## 4. Levels

Five different "level" things. Only the first two are CEFR claims.

| Term | Where | Writer | Reader | Notes |
|---|---|---|---|---|
| Working level | `users.level` == `UserProficiencyProfile.assessed_level` | `apply_level_change` (`bs/services/cefr_level_service.py:116`) only; set by a test or by the learner (`PUT /proficiency/level` `bs/routes/proficiency.py:839`, or `level` on `PUT /users/me`, `bs/routes/users.py:175-183`) | Content selection, learner card | What the learner studies at. Practice never moves it; `record_exercise_results_for_user` only copies the profile's value back onto `users.level` when the two disagree (`bs/routes/proficiency.py:692`). |
| Certified level | `users.certified_level` (`bs/models/user.py:54`) | Only a test, only upward (`apply_level_change`); the placement retake raises the working level only | `rank_proficiency_level` (`bs/services/rank_service.py:221`), badges | Rank reads this so editing the profile cannot climb the rank. |
| `level_verified` | derived, `bs/services/cefr_level_service.py:53` | n/a | `/auth/me`, learner card | `false` when the working level is above the certified one. |
| `numeric_level` | `users.numeric_level` (`bs/models/user.py:64`) | `xp_service.py:237`, `ranking_agent/apply.py:457` | Game "Level up" dialog (`flutter-app/lib/features/games/presentation/widgets/level_up_dialog.dart`, takes `int newLevel`) | Gamification level 1, 2, 3...; XP for level n = `floor(100 * n**1.5)` (`bs/services/level_service.py:101`). Not CEFR. |
| XP tier (`LevelTier`) | Backend `LEVEL_TIERS` (`bs/services/level_service.py:23`); Flutter `LevelTiers` (`flutter-app/lib/features/level/domain/entities/level_entity.dart:114`) | Derived from `total_xp` | `/users/me` `xp_derived_cefr_level` / `_name` (`bs/routes/users.py:377`, schema says "diagnostic only", `bs/schemas/level.py:139`) | Named A1-C2 by XP thresholds (0, 1000, 3000, 7000, 15000, 30000) but **is not a CEFR level**; a learner can be tier C1 and working level A2. Owner decision: keep as is. The two copies use different colors (backend A1 `#4CAF50`, Flutter A1 `#8BC34A`, and so on); the thresholds match. |

`apply_level_change` records a `UserLevelHistory` row with `change_type`: `initial`
(first placement), `placement_retake`, `promotion` (level exam), `self_set` (learner
choice) (`:167-173`). `demotion` is never written; old rows remain. After the commit the
caller runs `publish_level_change` (`:203`) to drop the learner card and `rec:insights:`
caches. The certified level rises after placement only through the level exam
(`/proficiency/level-exam/*`), which has no readiness gate: only a 24h cooldown after a
failed or lapsed sitting.

## 5. state_epoch

`LearnerStateProfile.state_epoch`: a per-learner counter used purely as a cache-key
component. It never decays and carries no meaning beyond "something graded changed".

| | |
|---|---|
| Bumped by | `bump_learner_state_epoch` (`bs/services/learner_state.py:535`), called from `apply_observation_event` (`:632`, once per applied non-skill event), `apply_level_change` (`bs/services/cefr_level_service.py:192`), and `PUT /users/me` when `goal`, `interest` or `onboarding_profile` change (`bs/routes/users.py:190`). |
| Keyed on it | `rec:resp:v1:<user>:<surface>:<limit>:<state_epoch>:<interaction_epoch>` (`bs/routes/recommendations.py:35`); ai-service `rec:v1:` (`ai/services/rec_graph/nodes.py:38-49`); TraceCAG personalised artifacts via `_learner_state_epoch` (`ai/services/trace_cag/nodes_v2.py:262`, `cache_utils.py:890`). |
| Not the same | `rec:interaction_epoch:<user>` is a Redis counter bumped by `content_interaction` batches (`bs/routes/product_events.py:74`, prefix `bs/services/recommendation_service.py:44`). Browsing moves it; it does not move `state_epoch`, so TraceCAG's chat cache is not invalidated by browsing. |

## 6. Mastery cut-offs (no shared definition)

Each consumer defines its own thresholds. The struggling hint also uses recent chat
errors and practice activity.

| Consumer | Rule | Defined |
|---|---|---|
| Concept card band | `new` < 0.40, `developing` < 0.70, else `mastered` | `ai/services/trace_cag/concept_cards.py:22-23` |
| "Struggling" hint | First root cause with 2+ chat errors in the past 14 days and a last error in that window, or with 3+ graded practice attempts, mastery < 0.40, and a last interaction in the past 14 days. The current chat turn is stored after the reply. | `struggling_concept` in `ai/services/trace_cag/cache_utils.py` |
| Recommendation reason `gap` | `mastery_gap >= 0.6`, where gap = mean(1 - mastery) over the item's concepts | `ai/services/rec_graph/nodes.py:182`, `scoring.py:78-82` |
| Unseen concept in recommendations | assumed mastery `UNSEEN_MASTERY` = 0.30 | `ai/services/rec_graph/scoring.py:17` |
| Unseen concept in the TRACE-CAG overlay | assumed mastery `prior_mastery` = 0.5 | `ai/services/learner_overlay.py:67` |
| Vocabulary `MASTERED` | `mastery >= 0.85` **and** `stability_days >= 21` | `bs/crud/vocabulary.py:40-41`, applied at `:628` |

Inconsistency to resolve: the same never-seen concept is assumed 0.30 by the
recommender and 0.5 by the TRACE-CAG overlay (and the model's own default row value is
0.5, `bs/models/learner_state.py:29`). A concept can therefore look like a gap in
recommendations and neutral in chat. Not changed here.

## 7. TRACE-CAG overlay (`ai/services/learner_overlay.py`)

```
learner_score = 0.50 * relevance
              + 0.25 * (1 - mastery)
              + 0.15 * forgetting_risk
              + 0.10 * recent_error
              - 0.20 * (1 - prerequisite_readiness)        # :102-106
```

| Term | Definition | Defined |
|---|---|---|
| `forgetting_risk` | `1 - R(t)` on the same power law as the backend (constants duplicated) | `:27` |
| `prerequisite_readiness` | mean `mastery_probability` over the concept's prerequisites that have a state; none measured means 1.0 (no penalty) | `:44` |
| `mastery` | the concept's `mastery_probability`, or `prior_mastery` (0.5) when unseen | `:61-80` |

The knowledge graph has very few `prerequisite_of` edges (24 distinct, 21 target
concepts, per `docs/TRACE_CAG_PIPELINE.md` section 12), so for most chat turns the last
term is 0. Design and metrics: that document, section 12.

## 8. "Review" means five different things

| Meaning | Where | Writes concept evidence? |
|---|---|---|
| Vocabulary SRS flashcard | `bs/routes/vocabulary.py` `submit_review`, `bs/crud/vocabulary.py:672` | Schedule only (`question_format="self_grade"`): moves stability and the review date, never mastery |
| Concept review queue | `GET /concepts/due` (`bs/routes/concepts.py:54`; FSRS `next_review_at`), `get_due_concepts_for_user` | It is the schedule; answering goes through the writers in section 1 |
| Mistake notebook | `PATCH /mistakes/{id}/review` (`bs/routes/mistakes.py:97`) | No. Flips `status` to `reviewed`, bumps `review_count`. |
| Learning-effectiveness practice | `/learning-eval/practice/next`, `/practice/answer` (`bs/routes/learning_eval.py`) | Yes, on `eval:` concepts only, hidden from the general queue |
| Admin lesson review | `POST /admin/lessons/{id}/review` (`needs_review`/`approved`/`legacy`) | No. Editorial approval of content, unrelated to learners. |

## 9. North-star metric: delayed retention

Definition (`bs/services/learning_effectiveness_eval.py:536-612`, `delayed_retention`):
among concept reviews that happened at least `min_gap_days` (default 7) after the
**previous recorded observation of the same (user, concept)**, the share that were
answered correctly, counting only objectively graded reviews. The result carries the
Wilson 95% interval (`wilson_interval`, `:540`), the count `n`, `correct`, `learners`,
and `unknown`.

- **The clock restarts on the last recorded observation of any kind.** A self-graded
  card, a chat turn or a game lapse resets the gap even though none of them is counted
  as a retention outcome. Only the *current* review must be objective; the previous one
  just sets the start of the gap.
- Counted: `source` in `OBJECTIVE_SOURCES = {"lesson_answer"}` (`:536`) and
  `question_format != "self_grade"`. Source and format are stored on
  `LearnerObservationEvent` (`bs/models/learner_state.py:109-110`).
- `unknown`: rows with `source IS NULL` (written before the column existed). Reported,
  not counted.
- Excluded concepts: `NON_LEARNING_PREFIXES = ("eval:", "skill:")` (`:537`).

| Excluded | Why |
|---|---|
| `self_grade` (vocabulary flashcards) | The learner judges themselves; nothing checks an "Easy". |
| `chat` | Never applied to a state at all now. ai-service emits `incorrect` (confidence 0.8) when diagnosis found errors, else `correct` (0.6) (`ai/services/learner_observation_spool.py:622`): no answer was graded, and the absence of a detected error is not a recall. |
| `game_lapse` | Written only on a miss (`GAME_LAPSE_QUALITY`), so every row is a failure; including them biases the rate down. |
| `exercise` (client-reported) | The client reports results, and on a learning concept it is miss-only (pronunciation). |
| `eval:` concepts | The study measures them with its own papers and arm assignment. |
| `skill:` anchors | A skill is not something to recall; there is no concept row. |
| Test-role and non-real accounts | `_population` in `bs/services/learning_outcomes.py:24` (`real_user_clause`, role slug `test` excluded). |

Surface: `learning_outcomes_report` (`bs/services/learning_outcomes.py:47`) behind
`GET /admin/analytics/learning-outcomes` (`bs/routes/analytics.py:434`; params `since`,
`until`, default 90 days), also returning a weekly series and `err_k`. It reads every
observation before `until`, because a review's gap needs the observation before the
window. `eval_learning_outcomes.py` and `/learning-eval` remain the controlled study.
