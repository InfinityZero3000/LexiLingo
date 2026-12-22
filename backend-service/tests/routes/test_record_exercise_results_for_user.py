import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models.proficiency import (
    UserProficiencyProfile,
    UserSkillScore,
    UserLevelHistory,
    ExerciseAttempt,
    SkillDailyStat,
)
from app.models.progress import LessonAttempt, LessonCompletion, UserProgress
from app.models.user import User
from app.services.exercise_evidence import record_exercise_results_for_user
from app.services.proficiency_service import LEVEL_DIFFICULTY_MULTIPLIER
from app.schemas.proficiency import ExerciseResult, ProficiencyLevel, SkillType


@pytest.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    tables = [
        User.__table__,
        UserProficiencyProfile.__table__,
        UserSkillScore.__table__,
        UserLevelHistory.__table__,
        ExerciseAttempt.__table__,
        SkillDailyStat.__table__,
        LessonCompletion.__table__,
        LessonAttempt.__table__,
        UserProgress.__table__,
    ]
    async with engine.begin() as connection:
        await connection.run_sync(
            lambda sync_connection: Base.metadata.create_all(
                sync_connection,
                tables=tables,
            )
        )

    factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


@pytest.fixture
async def test_user(db_session):
    user = User(
        email="lesson_complete@example.com",
        username="lesson_complete_user",
        hashed_password="not-used",
        level="A1",
        total_xp=0,
    )
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    return user


def _one_result(score: float = 90.0) -> list[ExerciseResult]:
    return [
        ExerciseResult(
            exercise_type="lesson",
            skill=SkillType.VOCABULARY,
            difficulty_level=ProficiencyLevel.A1,
            is_correct=True,
            score=score,
            time_spent_seconds=30,
        )
    ]


async def test_records_skills_without_awarding_any_xp(db_session, test_user):
    """This function never grants XP, and has no flag to make it.

    It used to, behind `award_xp=True`, which raised `User.total_xp` while
    writing no XPTransaction, no DailyActivity and no LeaderboardEntry — XP that
    no other table could account for. Every caller already passed False. XP
    belongs to the calling route or to `award_xp_transaction`.
    """
    await record_exercise_results_for_user(db_session, test_user, _one_result())

    assert test_user.total_xp == 0


async def test_reports_zero_xp_in_its_result(db_session, test_user):
    result = await record_exercise_results_for_user(
        db_session, test_user, _one_result()
    )

    assert result["xp_earned"] == 0
    assert result["exercises_recorded"] == 1


def test_no_award_xp_parameter_remains():
    """A caller that forgot the flag would have minted unaccounted XP."""
    import inspect

    params = inspect.signature(record_exercise_results_for_user).parameters
    assert "award_xp" not in params


async def _a2_worthy_batch():
    return [
        ExerciseResult(
            exercise_type="lesson",
            skill=SkillType.VOCABULARY if i % 2 == 0 else SkillType.GRAMMAR,
            difficulty_level=ProficiencyLevel.A1,
            is_correct=True,
            score=100.0,
            time_spent_seconds=30,
        )
        for i in range(100)
    ]


async def test_activity_alone_never_promotes_cefr(db_session, test_user):
    """Every A2 gate cleared by practice still does not move the level.

    CEFR is earned by passing a level test. It used to be re-derived from the
    skill scores on every batch, so a strong week promoted the learner with no
    test at all.
    """
    db_session.add(
        UserProficiencyProfile(
            user_id=test_user.id, assessed_level="A1", total_lessons_completed=15
        )
    )
    await db_session.commit()

    result = await record_exercise_results_for_user(
        db_session, test_user, await _a2_worthy_batch()
    )

    assert result["level_changed"] is False
    assert result["current_level"] == "A1"
    assert test_user.level == "A1"
    history = (await db_session.execute(select(UserLevelHistory))).scalars().all()
    assert history == []


async def test_poor_practice_never_demotes_cefr(db_session, test_user):
    test_user.level = "B1"
    db_session.add(UserProficiencyProfile(user_id=test_user.id, assessed_level="B1"))
    await db_session.commit()

    bad = [
        ExerciseResult(
            exercise_type="lesson",
            skill=SkillType.VOCABULARY,
            difficulty_level=ProficiencyLevel.B1,
            is_correct=False,
            score=0.0,
            time_spent_seconds=30,
        )
        for _ in range(30)
    ]
    result = await record_exercise_results_for_user(db_session, test_user, bad)

    assert result["level_changed"] is False
    assert test_user.level == "B1"
    profile = (
        await db_session.execute(
            select(UserProficiencyProfile).where(
                UserProficiencyProfile.user_id == test_user.id
            )
        )
    ).scalar_one()
    assert profile.assessed_level == "B1"
    history = (await db_session.execute(select(UserLevelHistory))).scalars().all()
    assert history == []


async def test_practice_never_writes_the_users_level(db_session, test_user):
    """Only apply_level_change writes users.level; a drift is reported by
    scripts/report_working_level_drift.py, not settled by practice."""
    test_user.level = "A1"
    db_session.add(UserProficiencyProfile(user_id=test_user.id, assessed_level="B2"))
    await db_session.commit()

    rank_before = test_user.rank_proficiency_score

    await record_exercise_results_for_user(db_session, test_user, _one_result())

    assert test_user.level == "A1"
    # Rank reads the certified level, which practice never moves.
    assert test_user.certified_level is None
    assert test_user.rank_proficiency_score == rank_before


async def test_a_first_profile_starts_at_the_users_level_not_a1(db_session, test_user):
    """Creating the profile lazily with a fixed A1 and then settling users.level
    on it silently demoted anyone who held a level before their first profile."""
    test_user.level = "B2"
    await db_session.commit()

    await record_exercise_results_for_user(db_session, test_user, _one_result())

    assert test_user.level == "B2"
    profile = (
        await db_session.execute(
            select(UserProficiencyProfile).where(
                UserProficiencyProfile.user_id == test_user.id
            )
        )
    ).scalar_one()
    assert profile.assessed_level == "B2"


async def test_one_request_cannot_fan_out_into_unbounded_diagnoses(db_session, test_user):
    """Each diagnosis is an LLM turn on ai-service; 50 wrong answers were 50 concurrent calls."""
    from unittest.mock import patch

    from app.services.exercise_evidence import MAX_DIAGNOSED_PER_CALL

    wrong = [
        ExerciseResult(
            exercise_type="lesson", skill=SkillType.GRAMMAR,
            difficulty_level=ProficiencyLevel.A1, is_correct=False, score=10.0,
            submitted_answer=f"I goed {i}",
        )
        for i in range(10)
    ]
    with patch("app.services.exercise_evidence.diagnose_error", autospec=True, return_value="tense") as diagnose:
        await record_exercise_results_for_user(db_session, test_user, wrong)

    assert diagnose.await_count == MAX_DIAGNOSED_PER_CALL


def _unverified_batch() -> list[ExerciseResult]:
    def result(exercise_type: str, skill: SkillType) -> ExerciseResult:
        return ExerciseResult(
            exercise_type=exercise_type,
            skill=skill,
            difficulty_level=ProficiencyLevel.A1,
            is_correct=True,
            score=100.0,
            concept_id="grammar:present_simple",
        )

    return [
        result("vocab_review", SkillType.VOCABULARY),
        result("conversation_turn", SkillType.GRAMMAR),
        result("pronunciation", SkillType.LISTENING),
        result("pronunciation_word", SkillType.LISTENING),
        result("lesson", SkillType.SPEAKING),
        result("lesson", SkillType.WRITING),
    ]


async def test_unverified_and_unmeasured_results_are_activity_only(db_session, test_user):
    from unittest.mock import patch

    batch = _unverified_batch()
    with patch(
        "app.services.exercise_evidence.record_concept_observation", autospec=True
    ) as observe:
        result = await record_exercise_results_for_user(db_session, test_user, batch)

    assert result["exercises_recorded"] == 0
    assert result["skill_updates"] == {}
    assert (await db_session.execute(select(UserSkillScore))).scalars().all() == []
    assert (await db_session.execute(select(ExerciseAttempt))).scalars().all() == []
    observe.assert_not_called()
    profile = (await db_session.execute(select(UserProficiencyProfile))).scalar_one()
    assert (profile.total_exercises_completed or 0) == 0
    assert (profile.total_correct_exercises or 0) == 0

    stats = (await db_session.execute(select(SkillDailyStat))).scalars().all()
    assert sum(row.attempts for row in stats) == len(batch)
    assert sum(row.correct for row in stats) == 0
    assert sum(row.score_sum for row in stats) == 0
    assert sum(row.difficulty_sum for row in stats) == 0


async def test_an_objective_result_still_updates_the_score(db_session, test_user):
    result = await record_exercise_results_for_user(db_session, test_user, _one_result())

    assert result["exercises_recorded"] == 1
    assert "vocabulary" in result["skill_updates"]
    score = (await db_session.execute(select(UserSkillScore))).scalar_one()
    assert score.score > 0
    assert score.exercises_completed == 1
    stats = (await db_session.execute(select(SkillDailyStat))).scalars().all()
    assert sum(row.attempts for row in stats) == 1


async def test_a_mixed_batch_scores_only_its_objective_part(db_session, test_user):
    batch = _unverified_batch() + _one_result()
    result = await record_exercise_results_for_user(db_session, test_user, batch)

    assert result["exercises_recorded"] == 1
    scores = (await db_session.execute(select(UserSkillScore))).scalars().all()
    assert [row.skill.value for row in scores] == ["vocabulary"]
    stats = (await db_session.execute(select(SkillDailyStat))).scalars().all()
    assert sum(row.attempts for row in stats) == len(batch)
    # Only the one objective result contributes to correct / score / difficulty.
    assert sum(row.correct for row in stats) == 1
    assert sum(row.score_sum for row in stats) == 90.0
    assert sum(row.difficulty_sum for row in stats) == LEVEL_DIFFICULTY_MULTIPLIER[ProficiencyLevel.A1]


def _wrong_grammar(answer: str | None) -> list[ExerciseResult]:
    return [
        ExerciseResult(
            exercise_type="lesson", skill=SkillType.GRAMMAR,
            difficulty_level=ProficiencyLevel.A1, is_correct=False, score=25.0,
            submitted_answer=answer, correct_answer="Yesterday I went",
        )
    ]


async def test_a_wrong_objective_answer_is_filed_with_its_diagnosis(db_session, test_user):
    from unittest.mock import patch

    with (
        patch("app.services.exercise_evidence.diagnose_error", autospec=True, return_value="past_tense") as diagnose,
        patch("app.services.exercise_evidence.record_learner_error", autospec=True) as record,
    ):
        await record_exercise_results_for_user(
            db_session, test_user, _wrong_grammar("Yesterday I go")
        )

    diagnose.assert_awaited_once_with("Yesterday I go", level="A1")
    assert record.await_args.kwargs["error_type"] == "past_tense"


async def test_a_wrong_answer_without_text_skips_diagnosis(db_session, test_user):
    from unittest.mock import patch

    with (
        patch("app.services.exercise_evidence.diagnose_error", autospec=True) as diagnose,
        patch("app.services.exercise_evidence.record_learner_error", autospec=True) as record,
    ):
        await record_exercise_results_for_user(db_session, test_user, _wrong_grammar(None))

    diagnose.assert_not_awaited()
    assert record.await_args.kwargs["error_type"] is None


async def test_an_unverified_wrong_answer_files_no_learner_error(db_session, test_user):
    from unittest.mock import patch

    wrong = [
        ExerciseResult(
            exercise_type="conversation_turn", skill=SkillType.GRAMMAR,
            difficulty_level=ProficiencyLevel.A1, is_correct=False, score=10.0,
            submitted_answer="I goed",
        )
    ]
    with (
        patch("app.services.exercise_evidence.diagnose_error", autospec=True) as diagnose,
        patch("app.services.exercise_evidence.record_learner_error", autospec=True) as record,
    ):
        await record_exercise_results_for_user(db_session, test_user, wrong)

    diagnose.assert_not_awaited()
    record.assert_not_awaited()
