"""Speaking and writing are not measured: stale stored rows never reach a reader."""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.proficiency import (
    ExerciseAttempt,
    UserProficiencyProfile,
    UserSkillScore,
)
from app.models.proficiency import SkillType as ModelSkillType
from app.models.user import User
from app.routes.learner_card import get_learner_card
from app.routes.learning import _skill_results_for_attempt
from app.routes.proficiency import get_proficiency_profile
from app.services.exercise_evidence import record_exercise_results_for_user


async def _seed_scores(db: AsyncSession, user: User) -> None:
    profile = UserProficiencyProfile(user_id=user.id, assessed_level="A2", overall_score=99.0)
    db.add(profile)
    await db.flush()
    for skill, score in (
        (ModelSkillType.SPEAKING, 100.0),
        (ModelSkillType.WRITING, 100.0),
        (ModelSkillType.GRAMMAR, 40.0),
        (ModelSkillType.READING, 60.0),
    ):
        db.add(UserSkillScore(profile_id=profile.id, skill=skill, score=score))
    await db.commit()


@pytest.mark.asyncio
async def test_learner_card_lists_only_measured_skills_and_recomputes_overall(
    db_session: AsyncSession, test_user: User
) -> None:
    await _seed_scores(db_session, test_user)

    card = await get_learner_card(str(test_user.id), _caller="ai-service", db=db_session)

    assert set(card["skills"]) == {"grammar", "reading"}
    assert card["overall_score"] == 53.3


@pytest.mark.asyncio
async def test_profile_hides_unmeasured_skills_and_recomputes_overall(
    db_session: AsyncSession, test_user: User
) -> None:
    await _seed_scores(db_session, test_user)

    data = await get_proficiency_profile(db=db_session, current_user=test_user)

    assert set(data["skills"]) == {"vocabulary", "grammar", "reading", "listening"}
    assert data["overall_score"] == 53.33


@pytest.mark.asyncio
async def test_a_lesson_with_no_answers_is_no_evidence(
    db_session: AsyncSession, test_user: User
) -> None:
    from app.schemas.proficiency import SkillType

    attempt = SimpleNamespace(
        id=uuid4(), lesson_id=uuid4(), passed=True, score=100, time_spent_ms=60000
    )
    course = SimpleNamespace(level="A1")
    with_exercises = SimpleNamespace(
        course_id=uuid4(),
        content={"exercises": [{"id": "q1", "ui_type": "multiple_choice", "type": "multiple_choice"}]},
    )
    without_exercises = SimpleNamespace(course_id=uuid4(), content={})

    for lesson in (with_exercises, without_exercises):
        results = await _skill_results_for_attempt(
            db_session, attempt=attempt, lesson=lesson, course=course,
            lesson_skill=SkillType.GRAMMAR,
        )
        assert results == []

    await record_exercise_results_for_user(db_session, test_user, [])
    assert (await db_session.execute(select(UserSkillScore))).scalars().all() == []
    assert (await db_session.execute(select(ExerciseAttempt))).scalars().all() == []
    profile = (await db_session.execute(select(UserProficiencyProfile))).scalar_one()
    assert (profile.total_exercises_completed or 0) == 0
