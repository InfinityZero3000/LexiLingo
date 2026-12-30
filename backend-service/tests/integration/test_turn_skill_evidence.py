"""A conversation turn counts as daily activity exactly once, and never as skill evidence.

ai-service marks one observation per turn with a `skill` payload. The score is
the model's own judgement, so the turn lands in SkillDailyStat (effort) and
moves no UserSkillScore.
"""

from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.learner_state import LearnerObservationEvent
from app.models.progress import Streak
from app.models.proficiency import SkillType as ModelSkillType
from app.models.proficiency import (
    ExerciseAttempt,
    SkillDailyStat,
    UserProficiencyProfile,
    UserSkillScore,
)
from app.routes.learner_state import _record_turn_skill_evidence
from app.services import exercise_evidence
from app.schemas.learner_state import ALLOWED_OBSERVATION_PAYLOAD_KEYS
from app.services.learner_state import ObservationInput


def _observation(user_id, *, event_id: str, payload: dict) -> ObservationInput:
    return ObservationInput(
        event_id=event_id,
        user_id=user_id,
        concept_id="grammar:present_perfect",
        outcome="correct",
        confidence=0.6,
        observed_at=datetime.now(UTC),
        payload=payload,
    )


async def _score(
    db_session: AsyncSession, user_id, skill: ModelSkillType
) -> UserSkillScore | None:
    profile = await db_session.scalar(
        select(UserProficiencyProfile).where(UserProficiencyProfile.user_id == user_id)
    )
    if profile is None:
        return None
    return await db_session.scalar(
        select(UserSkillScore).where(
            UserSkillScore.profile_id == profile.id,
            UserSkillScore.skill == skill,
        )
    )


async def _turns_counted(db_session: AsyncSession, user_id) -> int:
    return (
        await db_session.scalar(
            select(func.coalesce(func.sum(SkillDailyStat.attempts), 0)).where(
                SkillDailyStat.user_id == user_id
            )
        )
    ) or 0


async def _attempt_rows(db_session: AsyncSession, user_id) -> int:
    return await db_session.scalar(
        select(func.count()).select_from(ExerciseAttempt).where(
            ExerciseAttempt.user_id == user_id
        )
    )


@pytest.mark.asyncio
async def test_typed_turn_is_writing_activity_not_a_writing_score(
    db_session: AsyncSession, test_user
):
    event_id = "a" * 64
    await _record_turn_skill_evidence(
        db_session,
        [
            _observation(
                test_user.id,
                event_id=event_id,
                payload={"error_count": 0, "skill": "writing", "score": 100.0},
            )
        ],
        {event_id},
    )

    assert await _score(db_session, test_user.id, ModelSkillType.WRITING) is None
    assert await _turns_counted(db_session, test_user.id) == 1
    assert await _attempt_rows(db_session, test_user.id) == 0


@pytest.mark.asyncio
async def test_duplicate_delivery_is_not_scored_again(
    db_session: AsyncSession, test_user
):
    """The spool delivers at least once; only newly inserted events count."""
    event_id = "b" * 64
    observation = _observation(
        test_user.id,
        event_id=event_id,
        payload={"error_count": 1, "skill": "speaking", "score": 75.0},
    )

    await _record_turn_skill_evidence(db_session, [observation], {event_id})
    assert await _score(db_session, test_user.id, ModelSkillType.SPEAKING) is None
    assert await _turns_counted(db_session, test_user.id) == 1

    # Redelivery: ingest_observations reports it as a duplicate, so the
    # inserted set is empty and nothing must be counted.
    await _record_turn_skill_evidence(db_session, [observation], set())
    assert await _turns_counted(db_session, test_user.id) == 1


@pytest.mark.asyncio
async def test_observations_without_a_skill_payload_are_ignored(
    db_session: AsyncSession, test_user
):
    event_id = "c" * 64
    await _record_turn_skill_evidence(
        db_session,
        [_observation(test_user.id, event_id=event_id, payload={"error_count": 0})],
        {event_id},
    )

    profile = await db_session.scalar(
        select(UserProficiencyProfile).where(
            UserProficiencyProfile.user_id == test_user.id
        )
    )
    # No profile is even created for a turn that carries no skill evidence.
    assert profile is None


@pytest.mark.asyncio
async def test_unknown_skill_label_is_skipped_not_raised(
    db_session: AsyncSession, test_user
):
    event_id = "d" * 64
    await _record_turn_skill_evidence(
        db_session,
        [
            _observation(
                test_user.id,
                event_id=event_id,
                payload={"error_count": 0, "skill": "vibes", "score": 90.0},
            )
        ],
        {event_id},
    )

    profile = await db_session.scalar(
        select(UserProficiencyProfile).where(
            UserProficiencyProfile.user_id == test_user.id
        )
    )
    assert profile is None


@pytest.mark.asyncio
async def test_three_delivered_turns_credit_the_streak_and_no_xp(
    db_session: AsyncSession, test_user
):
    observations = []
    for i in range(3):
        event_id = f"{i}" * 64
        payload = {"error_count": 0, "skill": "writing", "score": 100.0}
        db_session.add(
            LearnerObservationEvent(
                event_id=event_id,
                user_id=test_user.id,
                concept_id="grammar:present_perfect",
                outcome="correct",
                confidence=0.6,
                observed_at=datetime.now(UTC),
                payload=payload,
            )
        )
        observations.append(_observation(test_user.id, event_id=event_id, payload=payload))
    await db_session.commit()

    await _record_turn_skill_evidence(
        db_session, observations, {o.event_id for o in observations}
    )

    streak = await db_session.scalar(select(Streak).where(Streak.user_id == test_user.id))
    assert streak is not None and streak.current_streak == 1
    await db_session.refresh(test_user)
    assert (test_user.total_xp or 0) == 0


@pytest.mark.asyncio
async def test_one_failing_turn_does_not_take_the_batch_or_the_streak_down(
    db_session: AsyncSession, test_user, monkeypatch
):
    """A failed statement poisons the session; the turns after it must still count."""
    observations = []
    for i in range(3):
        event_id = f"e{i}".ljust(64, "x")
        payload = {"error_count": 0, "skill": "writing", "score": 100.0}
        db_session.add(
            LearnerObservationEvent(
                event_id=event_id,
                user_id=test_user.id,
                concept_id="grammar:present_perfect",
                outcome="correct",
                confidence=0.6,
                observed_at=datetime.now(UTC),
                payload=payload,
            )
        )
        observations.append(_observation(test_user.id, event_id=event_id, payload=payload))
    await db_session.commit()

    real = exercise_evidence.record_exercise_results_for_user
    calls = {"n": 0}

    async def second_turn_fails(db, user, results, *, day=None):
        calls["n"] += 1
        if calls["n"] == 2:
            await db.execute(text("SELECT 1 / 0"))
        return await real(db, user, results, day=day)

    monkeypatch.setattr(exercise_evidence, "record_exercise_results_for_user", second_turn_fails)

    await _record_turn_skill_evidence(
        db_session, observations, {o.event_id for o in observations}
    )

    assert calls["n"] == 3
    assert await _turns_counted(db_session, test_user.id) == 2
    streak = await db_session.scalar(select(Streak).where(Streak.user_id == test_user.id))
    assert streak is not None and streak.current_streak == 1


@pytest.mark.asyncio
async def test_an_out_of_range_score_skips_that_turn_only(db_session: AsyncSession, test_user):
    """The payload allowlist does not bound the score; ExerciseResult does."""
    observations = []
    for i, score in enumerate((100.0, 101.0, 100.0)):
        event_id = f"r{i}".ljust(64, "x")
        payload = {"error_count": 0, "skill": "writing", "score": score}
        db_session.add(
            LearnerObservationEvent(
                event_id=event_id,
                user_id=test_user.id,
                concept_id="grammar:present_perfect",
                outcome="correct",
                confidence=0.6,
                observed_at=datetime.now(UTC),
                payload=payload,
            )
        )
        observations.append(_observation(test_user.id, event_id=event_id, payload=payload))
    await db_session.commit()

    await _record_turn_skill_evidence(
        db_session, observations, {o.event_id for o in observations}
    )

    assert await _turns_counted(db_session, test_user.id) == 2


def test_skill_payload_keys_are_accepted_by_the_contract():
    """ai-service sends these; an unlisted key fails the whole batch."""
    assert {"skill", "score", "difficulty_level"} <= ALLOWED_OBSERVATION_PAYLOAD_KEYS
