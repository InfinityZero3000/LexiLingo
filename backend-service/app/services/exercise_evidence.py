"""Turns graded exercises into activity, skill scores, learner errors and concept observations."""

import asyncio
import logging
from typing import List, Optional, Sequence
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from datetime import datetime, timezone

from app.models.user import User
from app.models.proficiency import (
    UserSkillScore,
    ExerciseAttempt,
    SkillDailyStat,
    SkillType as ModelSkillType,
)
from app.schemas.proficiency import (
    ProficiencyLevel,
    ExerciseResult,
    GradedBatch,
    SkillType,
)
from app.services.proficiency_service import (
    LEVEL_DIFFICULTY_MULTIPLIER,
    ProficiencyService,
    answer_counts,
    counts_as_exercise,
    is_objective_evidence,
)
from app.services.learner_error_service import record_learner_error
from app.services.learner_state import record_concept_observation
from app.services.lessons_completed import count_completed_lessons
from app.clients.ai_service_client import diagnose_error, invalidate_learner_card
from app.services.cefr_level_service import (
    get_or_create_profile,
)


logger = logging.getLogger(__name__)

# Wrong answers per call that get an ai-service diagnosis; the rest are filed undiagnosed.
MAX_DIAGNOSED_PER_CALL = 3


async def roll_up_daily_stats(
    db: AsyncSession,
    user_id,
    results: List[ExerciseResult],
) -> None:
    """Fold this batch into one row per (user, day, skill).

    The per-answer ExerciseAttempt rows are pruned after 90 days; this is what
    survives, so anything that wants long-term history reads it instead of the
    raw log. A result that is not objective evidence adds to `attempts` only
    (effort), never to correct / score / difficulty. One UPSERT per skill touched, whatever the batch size — a learner
    who answers 200 questions in a day still costs at most six rows.
    """
    if not results:
        return

    today = datetime.now(timezone.utc).date()
    buckets: dict[str, dict[str, float]] = {}
    for exercise in results:
        bucket = buckets.setdefault(
            exercise.skill.value,
            {"attempts": 0, "correct": 0, "score_sum": 0.0, "difficulty_sum": 0.0},
        )
        if not is_objective_evidence(exercise):
            bucket["attempts"] += 1
            continue
        answered, correct = answer_counts(exercise)
        bucket["attempts"] += answered
        bucket["correct"] += correct
        bucket["score_sum"] += exercise.score * answered
        bucket["difficulty_sum"] += answered * LEVEL_DIFFICULTY_MULTIPLIER.get(
            exercise.difficulty_level, 1.0
        )

    # This function runs against SQLite in unit tests as well as PostgreSQL in
    # production, and the postgresql dialect's insert() emits SQL SQLite
    # rejects. Both dialects expose the same on_conflict_do_update API, so pick
    # by bind; anything else falls back to a plain read-modify-write.
    dialect = db.bind.dialect.name if db.bind is not None else "postgresql"
    if dialect == "postgresql":
        upsert = pg_insert
    elif dialect == "sqlite":
        from sqlalchemy.dialects.sqlite import insert as sqlite_insert

        upsert = sqlite_insert
    else:
        upsert = None

    if upsert is None:
        for skill_value, bucket in buckets.items():
            skill = ModelSkillType(skill_value)
            row = await db.scalar(
                select(SkillDailyStat).where(
                    SkillDailyStat.user_id == user_id,
                    SkillDailyStat.day == today,
                    SkillDailyStat.skill == skill,
                )
            )
            if row is None:
                db.add(
                    SkillDailyStat(
                        user_id=user_id,
                        day=today,
                        skill=skill,
                        attempts=bucket["attempts"],
                        correct=bucket["correct"],
                        score_sum=bucket["score_sum"],
                        difficulty_sum=bucket["difficulty_sum"],
                    )
                )
            else:
                row.attempts += bucket["attempts"]
                row.correct += bucket["correct"]
                row.score_sum += bucket["score_sum"]
                row.difficulty_sum += bucket["difficulty_sum"]
        return

    for skill_value, bucket in buckets.items():
        statement = upsert(SkillDailyStat).values(
            user_id=user_id,
            day=today,
            skill=ModelSkillType(skill_value),
            attempts=bucket["attempts"],
            correct=bucket["correct"],
            score_sum=bucket["score_sum"],
            difficulty_sum=bucket["difficulty_sum"],
        )
        await db.execute(
            statement.on_conflict_do_update(
                index_elements=["user_id", "day", "skill"],
                set_={
                    "attempts": SkillDailyStat.attempts + statement.excluded.attempts,
                    "correct": SkillDailyStat.correct + statement.excluded.correct,
                    "score_sum": SkillDailyStat.score_sum + statement.excluded.score_sum,
                    "difficulty_sum": SkillDailyStat.difficulty_sum
                    + statement.excluded.difficulty_sum,
                },
            )
        )


async def record_exercise_results_best_effort(
    db: AsyncSession,
    current_user: User,
    results: List[ExerciseResult],
    *,
    refresh: Sequence[object] = (),
) -> bool:
    """Record evidence after the caller has committed its own work; never raise.

    A failed statement leaves the session unusable until it is rolled back, so
    every caller that swallowed the error had to roll back and reload what it
    still reads. One caller forgot, and the rest of its batch failed with it.
    """
    try:
        await record_exercise_results_for_user(db, current_user, results)
        return True
    except Exception:
        logger.warning(
            "Skill evidence failed for user=%s", getattr(current_user, "id", None), exc_info=True
        )
        await db.rollback()
        for instance in (current_user, *refresh):
            await db.refresh(instance)
        return False


async def record_exercise_results_for_user(
    db: AsyncSession,
    current_user: User,
    results: List[ExerciseResult],
) -> dict:
    """
    Record exercise results: activity for all of them, evidence for the objective ones.

    Every result lands in the daily activity rollup (effort, like XP). Only
    results that `is_objective_evidence` moves skill scores, profile totals and
    the concept schedule: self-graded flashcards, chat turns, on-device
    pronunciation and speaking/writing are claims nothing on the server graded.
    Shared by the real completion flows (lesson, game, vocabulary, chat). Commits
    its own transaction — call after the caller's own completion write has
    already committed.

    **Awards no XP.** It used
    to, behind an `award_xp` flag, but every caller passed False because each
    had already granted its own XP — and the flag's own path raised
    `User.total_xp` without writing an XPTransaction, today's DailyActivity or
    the weekly leaderboard, so any future caller that forgot the flag would
    have minted XP that no other table could account for. XP belongs to the
    calling route (lesson, game, vocab) or to `award_xp_transaction`.
    """
    profile = await get_or_create_profile(db, current_user)
    await roll_up_daily_stats(db, current_user.id, results)
    evidence = [r for r in results if is_objective_evidence(r)]

    async def _diagnose_or_none(exercise: ExerciseResult) -> Optional[str]:
        if not exercise.submitted_answer:
            return None
        return await diagnose_error(
            exercise.submitted_answer,
            level=(
                exercise.difficulty_level.value
                if exercise.difficulty_level
                else None
            ),
        )

    # Diagnosis calls are independent network I/O — run them concurrently so a
    # batch of wrong exercises doesn't pay the ai-service timeout N times over.
    # Each one is an LLM turn on ai-service, and the batch is client-sized: 50
    # wrong answers in one request were 50 concurrent Groq calls, for a column
    # (learner_errors.error_type) nothing reads yet.
    # A batch has no single wrong answer to file: its questions were stored one by
    # one (QuestionAttempt, or learner_errors by the game route).
    incorrect_exercises = [
        exercise for exercise in evidence
        if not exercise.is_correct and not isinstance(exercise, GradedBatch)
    ]
    diagnosed_error_types = list(
        await asyncio.gather(
            *(_diagnose_or_none(exercise) for exercise in incorrect_exercises[:MAX_DIAGNOSED_PER_CALL])
        )
    )
    diagnosed_error_types += [None] * (len(incorrect_exercises) - len(diagnosed_error_types))

    for exercise, error_type in zip(incorrect_exercises, diagnosed_error_types):
        await record_learner_error(
            db,
            user_id=current_user.id,
            source="exercise",
            is_correct=False,
            skill=exercise.skill.value,
            error_type=error_type,
            submitted_answer=exercise.submitted_answer,
            correct_answer=exercise.correct_answer,
            context={
                "lesson_id": exercise.lesson_id,
                "course_id": exercise.course_id,
                "exercise_type": exercise.exercise_type,
                "concept_id": exercise.concept_id,
            },
        )

    # Record individual exercise attempts
    for exercise in evidence:
        attempt = ExerciseAttempt(
            user_id=current_user.id,
            exercise_type=exercise.exercise_type,
            skill=ModelSkillType(exercise.skill.value),
            difficulty_level=exercise.difficulty_level.value,
            is_correct=exercise.is_correct,
            score=exercise.score,
            time_spent_seconds=exercise.time_spent_seconds,
            lesson_id=exercise.lesson_id,
            course_id=exercise.course_id,
        )
        db.add(attempt)

        # An exercise that names a concept is also spaced-repetition evidence.
        # Feeding it here (rather than at each call site) keeps the CEFR skill
        # scores and the schedule moving on the same evidence.
        # Best-effort per exercise — a lesson/game completion already
        # committed must not fail because one concept row misbehaved.
        if exercise.concept_id:
            try:
                async with db.begin_nested():
                    await record_concept_observation(
                        db,
                        user_id=current_user.id,
                        concept_id=exercise.concept_id,
                        outcome="correct" if exercise.is_correct else "incorrect",
                        confidence=0.8,
                        source="exercise",
                        question_format=exercise.question_format,
                    )
            except Exception:
                logger.exception(
                    "Failed to record concept observation for user=%s concept=%s",
                    current_user.id,
                    exercise.concept_id,
                )

    # Locked from here to the commit: the totals and scores below are read, added to
    # and written back, so two completions at once would lose one. After the diagnosis
    # calls above, so no lock is held across the network.
    await db.flush()
    await db.refresh(profile, with_for_update=True)

    # Update profile statistics: graded exercises only, since volume and
    # accuracy are exam-gate inputs (see UNCOUNTED_EXERCISE_TYPES).
    counted = [r for r in evidence if counts_as_exercise(r)]
    answered_count = sum(answer_counts(r)[0] for r in counted)
    correct_count = sum(answer_counts(r)[1] for r in counted)
    profile.total_exercises_completed = (profile.total_exercises_completed or 0) + answered_count
    profile.total_correct_exercises = (profile.total_correct_exercises or 0) + correct_count
    
    # Update skill scores
    previous_level = profile.assessed_level
    skill_updates = {}
    
    for skill_type in SkillType:
        skill_results = [r for r in evidence if r.skill == skill_type]
        
        if not skill_results:
            continue
        
        # Get or create skill score record
        skill_result = await db.execute(
            select(UserSkillScore)
            .where(
                UserSkillScore.profile_id == profile.id,
                UserSkillScore.skill == ModelSkillType(skill_type.value)
            )
        )
        skill_score = skill_result.scalar_one_or_none()
        
        if not skill_score:
            skill_score = UserSkillScore(
                profile_id=profile.id,
                skill=ModelSkillType(skill_type.value),
            )
            db.add(skill_score)
        
        # Calculate new score using the service
        new_score, confidence = ProficiencyService.calculate_skill_score(
            exercises=evidence,
            skill=skill_type,
            current_score=skill_score.score,
            prior_exercises=skill_score.exercises_completed or 0,
            current_level=ProficiencyLevel(profile.assessed_level),
        )

        old_score = skill_score.score or 0.0
        skill_score.score = new_score
        skill_score.confidence = confidence
        counted_skill = [r for r in skill_results if counts_as_exercise(r)]
        skill_score.exercises_completed = (skill_score.exercises_completed or 0) + sum(answer_counts(r)[0] for r in counted_skill)
        skill_score.correct_exercises = (skill_score.correct_exercises or 0) + sum(answer_counts(r)[1] for r in counted_skill)
        skill_score.last_updated = datetime.now(timezone.utc)
        
        skill_updates[skill_type.value] = {
            "previous_score": old_score,
            "new_score": new_score,
            "change": round(new_score - old_score, 2),
        }
    
    # Recalculate overall level
    skill_scores_result = await db.execute(
        select(UserSkillScore)
        .where(UserSkillScore.profile_id == profile.id)
    )
    all_skill_scores = skill_scores_result.scalars().all()
    
    skill_scores_dict = {
        SkillType(skill_score.skill.value): skill_score.score
        for skill_score in all_skill_scores
    }
    skill_confidences_dict = {
        SkillType(skill_score.skill.value): skill_score.confidence or 0.0
        for skill_score in all_skill_scores
    }

    # CEFR changes only through a level test (placement). Activity feeds the
    # skill scores and the progress bar; it used to also re-derive the level
    # from scratch on every batch, so a dip demoted the learner and a good week
    # promoted them with no test at all.
    previous_level = profile.assessed_level
    level_changed = False
    # Copies: an unmeasured skill counts as 0 for the requirement check only,
    # not in the weighted overall below.
    check_scores = {k: skill_scores_dict.get(k, 0.0) for k in SkillType}
    check_confidences = {k: skill_confidences_dict.get(k, 0.0) for k in SkillType}
    level_check = ProficiencyService.get_level_requirements_check(
        current_level=ProficiencyLevel(profile.assessed_level),
        skill_scores=check_scores,
        exercises_completed=profile.total_exercises_completed,
        lessons_completed=await count_completed_lessons(db, current_user.id),
        accuracy=profile.accuracy,
        streak_days=0,
        skill_confidences=check_confidences,
    )
    progress = level_check.overall_progress

    xp_earned = 0

    # Update overall score
    if all_skill_scores:
        # Same weighted figure the level check uses — an unweighted mean here
        # meant the score a learner saw was not the score they were promoted on.
        profile.overall_score = ProficiencyService.weighted_overall(skill_scores_dict)

    if evidence:
        profile.last_assessment_at = datetime.now(timezone.utc)

    # users.level can disagree with the profile (older rows), so settle it on
    # the profile's assessed level — never on what the scores alone suggest.
    # Rank reads the certified level, so this never moves it.
    user_level_moved = current_user.level != profile.assessed_level
    current_user.level = profile.assessed_level

    await db.commit()

    # Only on a level change, and only after the commit — Lexi re-reads the
    # card the moment it is dropped, so dropping it earlier would just cache
    # the old level again. XP and streak drift is what the card's TTL is for;
    # invalidating on every exercise batch would be one request per answer.
    if user_level_moved:
        await invalidate_learner_card(current_user.id)

    return {
        "exercises_recorded": len(evidence),
        "skill_updates": skill_updates,
        "level_changed": level_changed,
        "previous_level": previous_level,
        "current_level": profile.assessed_level,
        "next_level": level_check.next_level.value if level_check.next_level else None,
        "progress_to_next": progress,
        "xp_earned": xp_earned,
        "total_xp": current_user.total_xp or 0,
        "message": "Keep practicing to improve your skills!",
    }
