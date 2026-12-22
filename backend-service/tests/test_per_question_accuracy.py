"""A lesson or game counts every answered question, not one all-or-nothing result."""

import asyncio
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.learner_error import LearnerError
from app.models.progress import QuestionAttempt
from app.models.proficiency import ExerciseAttempt, SkillDailyStat, UserProficiencyProfile, UserSkillScore
from app.routes.challenges import DAILY_CHALLENGE_TEMPLATES
from app.routes.learning import _skill_results_for_attempt
from app.services.exercise_evidence import record_exercise_results_for_user
from app.schemas.proficiency import ExerciseResult, GradedBatch, ProficiencyLevel, SkillType
from app.services.proficiency_service import ProficiencyService, answer_counts


def _batch(correct: int, answered: int, skill=SkillType.GRAMMAR, kind="lesson") -> GradedBatch:
    return GradedBatch(
        exercise_type=kind,
        skill=skill,
        difficulty_level=ProficiencyLevel.A1,
        is_correct=correct == answered,
        score=100.0 * correct / answered,
        answered_count=answered,
        correct_count=correct,
    )


async def test_nine_of_ten_is_ninety_percent_everywhere(db_session, test_user):
    await record_exercise_results_for_user(db_session, test_user, [_batch(9, 10)])

    profile = (await db_session.execute(select(UserProficiencyProfile))).scalar_one()
    skill = (await db_session.execute(select(UserSkillScore))).scalar_one()
    day = (await db_session.execute(select(SkillDailyStat))).scalar_one()
    assert profile.accuracy == pytest.approx(0.9)
    assert (skill.exercises_completed, skill.correct_exercises) == (10, 9)
    assert (day.attempts, day.correct, day.score_sum) == (10, 9, pytest.approx(900))
    # Detail stays one row per lesson, and the batch files no error of its own.
    assert await db_session.scalar(select(func.count()).select_from(ExerciseAttempt)) == 1
    assert await db_session.scalar(select(func.count()).select_from(LearnerError)) == 0


async def test_a_single_wrong_answer_is_still_filed(db_session, test_user):
    wrong = ExerciseResult(
        exercise_type="news_quiz", skill=SkillType.READING,
        difficulty_level=ProficiencyLevel.A1, is_correct=False, score=0,
    )
    await record_exercise_results_for_user(db_session, test_user, [wrong])
    assert await db_session.scalar(select(func.count()).select_from(LearnerError)) == 1


async def test_speaking_in_a_lesson_stays_one_activity(db_session, test_user):
    await record_exercise_results_for_user(db_session, test_user, [_batch(5, 5, SkillType.SPEAKING)])
    day = (await db_session.execute(select(SkillDailyStat))).scalar_one()
    assert (day.attempts, day.correct) == (1, 0)


@pytest.mark.parametrize("count", [1, 5, 10])
def test_a_batch_moves_the_score_like_the_same_answers_sent_one_by_one(count):
    single = ExerciseResult(
        exercise_type="lesson", skill=SkillType.GRAMMAR,
        difficulty_level=ProficiencyLevel.A1, is_correct=True, score=100,
    )
    together = ProficiencyService.calculate_skill_score([_batch(count, count)], SkillType.GRAMMAR, 5.0)
    apart = ProficiencyService.calculate_skill_score([single] * count, SkillType.GRAMMAR, 5.0)
    assert together == pytest.approx(apart)


def test_a_client_cannot_send_its_own_counts():
    claimed = ExerciseResult.model_validate({
        "exercise_type": "lesson", "skill": "grammar", "difficulty_level": "A1",
        "is_correct": True, "score": 100, "answered_count": 500, "correct_count": 500,
    })
    assert answer_counts(claimed) == (1, 1)


def test_skill_quests_ask_for_questions_not_lessons():
    targets = {t["id"]: t["targets"] for t in DAILY_CHALLENGE_TEMPLATES}
    assert targets["grammar_drill"] == [10, 20, 30]
    assert targets["listening_drill"] == [5, 10, 15]


async def test_a_lesson_attempt_becomes_one_batch_per_skill(db_session, test_lesson_attempt, test_lesson):
    test_lesson.content = {"exercises": [
        {"id": f"q{i}", "ui_type": "grammar_correction", "type": "fill_blank", "correct_answer": "a"}
        for i in range(4)
    ]}
    for i, right in enumerate([True, True, False]):
        db_session.add(QuestionAttempt(
            lesson_attempt_id=test_lesson_attempt.id, question_id=f"q{i}", question_type="fill_blank",
            user_answer="a", is_correct=right, attempt_number=1,
        ))
    await db_session.commit()

    results = await _skill_results_for_attempt(
        db_session, attempt=test_lesson_attempt, lesson=test_lesson,
        course=SimpleNamespace(level="A1"), lesson_skill=SkillType.GRAMMAR,
    )

    assert [(answer_counts(r), round(r.score, 1)) for r in results] == [((3, 2), 66.7)]


async def test_two_completions_at_once_keep_both(db_engine, db_session, test_user):
    await record_exercise_results_for_user(db_session, test_user, [_batch(10, 10)])
    maker = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)

    async def complete():
        async with maker() as session:
            user = await session.get(type(test_user), test_user.id)
            await record_exercise_results_for_user(session, user, [_batch(5, 10)])

    await asyncio.gather(*(complete() for _ in range(4)))

    async with maker() as session:
        profile = (await session.execute(select(UserProficiencyProfile))).scalar_one()
        skill = (await session.execute(select(UserSkillScore))).scalar_one()
    assert (profile.total_exercises_completed, profile.total_correct_exercises) == (50, 30)
    assert (skill.exercises_completed, skill.correct_exercises) == (50, 30)
