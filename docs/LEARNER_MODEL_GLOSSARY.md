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
| `lesson_answer` | `bs/routes/learning.py:882` (only when the exercise carries `concept_id`; withheld for free-form writing) | 0.8; a correct answer after a hint also times `HINTED_CORRECT_WEIGHT` (0.45) | exercise `question_type` |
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
| `UNMEASURED_SKILLS` / `UNVERIFIED_EXERCISE_TYPES` | `{speaking, writing}` / `{vocab_review, conversation_turn, pronunciation, pronunciation_word, news_quiz, book_quiz, lesson_hinted}`: never evidence (content quizzes until a calibrated generator) | `is_objective_evidence` |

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
| Certified level | `users.certified_level` (`bs/models/user.py:54`) | Only the level exam, only upward (`apply_level_change`); placement, first sitting included, sets the working level only | `rank_proficiency_level` (`bs/services/rank_service.py:221`), badges | Rank reads this so editing the profile cannot climb the rank. |
| `level_verified` | derived, `bs/services/cefr_level_service.py:53` | n/a | `/auth/me`, learner card | `false` when the working level is above the certified one. |
| `numeric_level` | `users.numeric_level` (`bs/models/user.py:64`) | `xp_service.py:237`, `ranking_agent/apply.py:457` | Game "Level up" dialog (`flutter-app/lib/features/games/presentation/widgets/level_up_dialog.dart`, takes `int newLevel`) | Gamification level 1, 2, 3...; XP for level n = `floor(100 * n**1.5)` (`bs/services/level_service.py:101`). Not CEFR. |
| XP tier (`LevelTier`) | Backend `LEVEL_TIERS` (`bs/services/level_service.py:23`); Flutter `LevelTiers` (`flutter-app/lib/features/level/domain/entities/level_entity.dart:114`) | Derived from `total_xp` | `/users/me` `xp_derived_cefr_level` / `_name` (`bs/routes/users.py:377`, schema says "diagnostic only", `bs/schemas/level.py:139`) | Named A1-C2 by XP thresholds (0, 1000, 3000, 7000, 15000, 30000) but **is not a CEFR level**; a learner can be tier C1 and working level A2. Owner decision: keep as is. The two copies use different colors (backend A1 `#4CAF50`, Flutter A1 `#8BC34A`, and so on); the thresholds match. |

`apply_level_change` records a `UserLevelHistory` row with `change_type`: `initial`
(first placement), `placement_retake`, `promotion` (level exam), `self_set` (learner
choice) (`:167-173`). `demotion` is never written; old rows remain. After the commit the
caller runs `publish_level_change` (`:203`) to drop the learner card and `rec:insights:`
caches. The certified level rises only through the level exam
(`/proficiency/level-exam/*`), which has no readiness gate: only a cooldown after a failed or
lapsed sitting that grows with failures in a row (24h, 72h, then 7 days), and no
question the learner met in the last 30 days is drawn again (`pool_exhausted`).

## 5. state_epoch

`LearnerStateProfile.state_epoch`: a per-learner counter used purely as a cache-key
component. It never decays and carries no meaning beyond "something graded changed".

| | |
|---|---|
| Bumped by | `bump_learner_state_epoch` (`bs/services/learner_state.py:535`), called from `apply_observation_event` (`:632`, once per applied non-skill event), `apply_level_change` (`bs/services/cefr_level_service.py:192`), and `PUT /users/me` when `goal`, `interest` or `onboarding_profile` change (`bs/routes/users.py:190`). |
| Keyed on it | `rec:resp:v1:<user>:<surface>:<limit>:<state_epoch>:<interaction_epoch>` (`bs/routes/recommendations.py:35`); ai-service `rec:v1:` (`ai/services/rec_graph/nodes.py:38-49`); TraceCAG personalised artifacts via `_learner_state_epoch` (`ai/services/trace_cag/nodes_v2.py:262`, `cache_keys.py` (`_profile_epoch`)). |
| Not the same | `rec:interaction_epoch:<user>` is a Redis counter bumped by `content_interaction` batches (`bs/routes/product_events.py:74`, prefix `bs/services/recommendation_service.py:44`). Browsing moves it; it does not move `state_epoch`, so TraceCAG's chat cache is not invalidated by browsing. |

## 6. Mastery cut-offs (no shared definition)

Each consumer defines its own thresholds. The struggling hint also uses recent chat
errors and practice activity.

| Consumer | Rule | Defined |
|---|---|---|
| Concept card band | `new` < 0.40, `developing` < 0.70, else `mastered` | `ai/services/trace_cag/concept_cards.py:22-23` |
| "Struggling" hint | First root cause with 2+ chat errors in the past 14 days and a last error in that window, or with 3+ graded practice attempts, mastery < 0.40, and a last interaction in the past 14 days. The current chat turn is stored after the reply. | `struggling_concept` in `ai/services/trace_cag/struggling.py` |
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

## 9b. The learner's day

| Term | Meaning | Where |
|---|---|---|
| learner day | The calendar date in the learner's zone (`users.timezone`, default `LEARNER_DEFAULT_TIMEZONE`). Streak, daily quests, the daily reward, `DailyActivity`, `SkillDailyStat.day` and `XPTransaction.learner_day` are keyed by it. | `app/core/learner_time.py` (`LearnerClock.today`, `bounds(day)`) |
| `CUTOVER` | 2026-12-28 17:00 UTC (midnight in Hanoi). Before it everyone's day is the UTC date; the day that contains it is short, never skipped or counted twice. | `learner_time.CUTOVER` |
| `previous_timezone` / `timezone_effective_at` | The zone in force before the last change and the instant it switched. A westward change waits for the new zone's next midnight, so no day repeats. NULL `timezone_effective_at` means UTC until `CUTOVER`. | `set_learner_timezone` |
| `as_day` | Maps a stored date written under the previous zone into the current one, so a zone change neither breaks nor buys back a streak. | `LearnerClock.as_day` |
| zone-change cooldown | 72 h after a change takes effect; another change is answered with the current zone and `timezone_change_available_at`. | `TIMEZONE_CHANGE_COOLDOWN` |
| league week | Still Monday 00:00 **UTC**, from the award instant, never from the learner day. | `week_start_of` |

## 10. Why these rules exist (learner signal and scoring)

_Moved verbatim from `CLAUDE.md` on 2026-12-24: CLAUDE.md keeps the rule, this keeps the reason. Bracketed numbers are line ranges of `CLAUDE.md` at commit `c7bb6abf`._

[45-150]

### Learner Signal Pipeline — where practice becomes data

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
  not exam evidence); the only wait is a cooldown after a failed **or lapsed** sitting
  (counting lapses stops "start, read the paper, let it expire, start again"), 24h, 72h
  then 7 days for failures in a row. Only passed sections reveal their key, and a question
  seen in the last 30 days is never drawn again.
  Graded on the server; a question it cannot grade for certain (not multiple
  choice, answer not exactly one of its options) is left out of the paper.
  Refusals carry `error.details.reason` — raise them through `_refusal`, never
  with a dict `detail`, which the global handler turns into a Python repr.

[179-183]

- One weighted overall score, `ProficiencyService.weighted_overall`. There were
  four different formulas; two overwrote each other, so the number a learner
  saw was not the number their promotion was judged on.
- `SKILL_WEIGHTS` is balanced around the four skills (20% each) with
  vocabulary and grammar at 10% — they are CEFR *resources*, not pillars.

[216-237]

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

[342-344]

- **Placement scores above chance** (`chance_corrected_percentage`): blind guessing lands
  at A1; answering one question twice is a 422. `PLACEMENT_LEVEL_THRESHOLDS` apply to the
  corrected percentage.

[349-439]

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
  Agreement with people is measured from blind human labels collected in the admin tool (Productive labels page,
  `/admin/productive-labels`): a rater sees the CEFR level, the prompt and the answer, never the model grade, the
  learner or another rater's label; answers come in random order (abstains are never served, since they cannot enter the
  agreement; an answer rated once by someone else is served first, so two raters overlap), and the report is a separate
  page (`/admin/productive-labels/report`) that a rater should not be allowed to open while labelling. The first rating snapshots the answer into `productive_label_items` (prompt, answer
  text, grade, and a `calibration` or `holdout` split fixed by learner: `sha256(salt:user_id) % 100 < 30` is holdout);
  `productive_labels` holds one immutable rating per rater, four criteria 0-3 or `unratable`. The `evaluate` command of
  `scripts/productive_grade_labels.py` and `GET /admin/productive-labels/report` read the same aggregates: MAE, quadratic
  weighted kappa, false passes with Wilson bound, rater kappa, and `promotion_verdict`
  (`insufficient` under 60 labelled held-out items of the current grader and rubric version, or under 30 the grader passed
  or 30 people failed, `failed`, `inconclusive`, `passed`). `passed` needs 30+ items rated by two people with rater
  kappa >= 0.6 as well as the gates; one rater can never pass, and ~190 human-failed samples are needed before the 2%
  false-pass gate can pass (until then a missing false pass reads `inconclusive`, not `failed`). The verdict is computed
  on request and not stored. The "current" grader is read off the newest stored writing grade (the backend holds no
  version constant). Coverage/abstain rate is in `/admin/analytics/learning-outcomes` as `productive_grading`.
  Only writing can be labelled: no audio is kept for read-aloud. Labels survive the 180-day prune (scores and the
  grade snapshot stay), `answer_text` does not (it is cleared 180 days after the learner wrote it, `answered_at`); deleting a learner deletes their items and labels.
  Not wired yet: promotion would add exercise type `productive_graded` (weight 0.25) to `is_objective_evidence`, only
  when mode is `on` and the verdict is `passed`, and `QuestionAttempt.productive_grade_consumed_at` would mark a grade
  as counted. It never enters `weighted_overall` or the exam.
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
  **nothing** — finishing an episode is not evidence of comprehension. News and
  book quizzes exist but are activity only until their items come from a
  verified generator.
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

### Answers never reach the client before grading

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


## 11. History: learning-effectiveness evaluation

_Moved verbatim from `CLAUDE.md` on 2026-12-24: CLAUDE.md keeps the rule, this keeps the reason. Bracketed numbers are line ranges of `CLAUDE.md` at commit `c7bb6abf`._

[448-515]

### Learning Effectiveness Evaluation (Pre/Post-test & delta-FSRS Calibration)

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
