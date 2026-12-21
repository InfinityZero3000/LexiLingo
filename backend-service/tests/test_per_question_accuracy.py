"""A lesson or game counts every answered question, not one all-or-nothing result."""

import pytest
from sqlalchemy import func, select

from app.models.learner_error import LearnerError
from app.models.proficiency import ExerciseAttempt, SkillDailyStat, UserProficiencyProfile, UserSkillScore
from app.routes.challenges import DAILY_CHALLENGE_TEMPLATES
from app.routes.proficiency import record_exercise_results_for_user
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
