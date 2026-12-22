"""A formal test result is a floor: later activity may raise the level, never erase it."""


from unittest.mock import patch

from sqlalchemy import func, select

from app.models.proficiency import UserLevelHistory, UserProficiencyProfile
from app.models.vocabulary import UserVocabulary, VocabularyItem
from app.services.exercise_evidence import record_exercise_results_for_user
from app.schemas.proficiency import ExerciseResult, ProficiencyLevel, SkillType
from app.services.proficiency_service import ProficiencyService
from app.services.rank_service import rank_for_user


def _overall(floor):
    return ProficiencyService.calculate_overall_level(
        skill_scores={SkillType.VOCABULARY: 10.0},
        exercises_completed=1,
        lessons_completed=0,
        accuracy=1.0,
        skill_confidences={SkillType.VOCABULARY: 0.02},
        floor=floor,
    )[0]


def test_floor_holds_when_evidence_is_weak():
    assert _overall(None) == ProficiencyLevel.A1
    assert _overall(ProficiencyLevel.B2) == ProficiencyLevel.B2


def test_floor_never_lowers_a_level_evidence_already_reached():
    assert _overall(ProficiencyLevel.A1) == ProficiencyLevel.A1


async def _place(db_session, user, level):
    user.level = level
    profile = UserProficiencyProfile(
        user_id=user.id, assessed_level=level, placement_level=level
    )
    db_session.add(profile)
    await db_session.commit()
    return profile


async def test_next_lesson_does_not_erase_placement(db_session, test_user):
    await _place(db_session, test_user, "B2")

    await record_exercise_results_for_user(
        db_session,
        test_user,
        [
            ExerciseResult(
                exercise_type="multiple_choice",
                skill=SkillType.VOCABULARY,
                difficulty_level=ProficiencyLevel.A1,
                is_correct=True,
                score=100,
            )
        ],
    )

    await db_session.refresh(test_user)
    profile = (
        await db_session.execute(
            select(UserProficiencyProfile).where(UserProficiencyProfile.user_id == test_user.id)
        )
    ).scalar_one()
    assert profile.assessed_level == "B2"
    assert test_user.level == "B2"


async def test_vocabulary_review_leaves_cefr_level_alone(
    db_session, test_user, async_client, auth_headers
):
    await _place(db_session, test_user, "B2")
    item = VocabularyItem(
        word="alpha", definition="first", part_of_speech="noun", difficulty_level="A1"
    )
    db_session.add(item)
    await db_session.commit()
    uv = UserVocabulary(user_id=test_user.id, vocabulary_id=item.id)
    db_session.add(uv)
    await db_session.commit()

    response = await async_client.post(
        f"/api/v1/vocabulary/review/{uv.id}",
        json={"quality": 4, "time_spent_ms": 1000},
        headers=auth_headers,
    )

    assert response.status_code == 200, response.text
    await db_session.refresh(test_user)
    assert test_user.level == "B2"


async def test_no_route_lets_a_client_claim_an_exam_pass(
    db_session, test_user, async_client, auth_headers
):
    # passed/score were client-supplied; nothing on the server graded them.
    response = await async_client.post(
        "/api/v1/proficiency/exam-gated/submit",
        json={"exam_level": "A2", "passed": True, "score": 100},
        headers=auth_headers,
    )

    assert response.status_code in (404, 405)


async def test_practice_leaves_a_drifted_users_level_alone(db_session, test_user):
    """Only apply_level_change writes users.level; practice records evidence and nothing else.

    It used to copy the profile's level over users.level here, which demoted
    this learner from B1 to A1 with no history row and no learner-state epoch.
    """
    test_user.level = "B1"
    profile = UserProficiencyProfile(user_id=test_user.id, assessed_level="A1")
    db_session.add(profile)
    await db_session.commit()
    rank_before = test_user.rank_proficiency_score

    with patch("app.routes.proficiency.rank_for_user", wraps=rank_for_user) as spy:
        await record_exercise_results_for_user(
            db_session,
            test_user,
            [
                ExerciseResult(
                    exercise_type="multiple_choice",
                    skill=SkillType.VOCABULARY,
                    difficulty_level=ProficiencyLevel.A1,
                    is_correct=True,
                    score=100,
                )
            ],
        )

    assert test_user.level == "B1"
    spy.assert_not_called()
    assert test_user.rank_proficiency_score == rank_before
    history = await db_session.scalar(
        select(func.count()).select_from(UserLevelHistory).where(
            UserLevelHistory.profile_id == profile.id
        )
    )
    assert history == 0


async def test_drift_report_lists_only_disagreeing_learners(db_session, test_user):
    from scripts.report_working_level_drift import find_drift

    test_user.level = "B1"
    db_session.add(UserProficiencyProfile(user_id=test_user.id, assessed_level="A1"))
    await db_session.commit()

    assert [row["user_id"] for row in await find_drift(db_session)] == [str(test_user.id)]

    test_user.level = "A1"
    await db_session.commit()
    assert await find_drift(db_session) == []
