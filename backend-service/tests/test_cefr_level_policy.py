"""Working vs certified CEFR level: the level exam certifies, placement and the learner set the
working level, rank reads the certified one."""

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models.proficiency import (
    LevelAssessmentTest,
    UserLevelHistory,
    UserProficiencyProfile,
)
from app.models.learner_state import LearnerStateProfile
from app.models.progress import LessonAttempt, LessonCompletion, UserProgress
from app.models.user import User
from app.routes.proficiency import (
    PLACEMENT_QUESTIONS,
    WorkingLevelUpdate,
    set_working_level,
    submit_placement_test,
)
from app.routes.users import update_current_user_profile
from app.schemas.user import UserUpdate


@pytest.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    tables = [
        User.__table__,
        UserProficiencyProfile.__table__,
        UserLevelHistory.__table__,
        LevelAssessmentTest.__table__,
        LearnerStateProfile.__table__,
        LessonCompletion.__table__,
        LessonAttempt.__table__,
        UserProgress.__table__,
    ]
    async with engine.begin() as connection:
        await connection.run_sync(
            lambda c: Base.metadata.create_all(c, tables=tables)
        )
    factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


@pytest.fixture
async def user(db_session):
    row = User(
        email="cefr@example.com",
        username="cefr_user",
        hashed_password="not-used",
        level="A1",
        is_onboarding_completed=False,
    )
    db_session.add(row)
    await db_session.commit()
    await db_session.refresh(row)
    return row


def _submission(correct: bool):
    from app.routes.proficiency import PlacementSubmission

    return PlacementSubmission(
        answers=[
            {
                "question_id": q["id"],
                "selected_option": q["correct"] if correct else (q["correct"] + 1) % 4,
            }
            for q in PLACEMENT_QUESTIONS
        ]
    )


async def _history(db_session):
    return (await db_session.execute(select(UserLevelHistory))).scalars().all()


async def _profile(db_session, user):
    return (
        await db_session.execute(
            select(UserProficiencyProfile).where(
                UserProficiencyProfile.user_id == user.id
            )
        )
    ).scalar_one()


async def test_first_placement_sets_the_level_and_is_recorded(db_session, user):
    result = await submit_placement_test(_submission(True), db_session, user)

    assert result["assessed_level"] in {"C1", "C2"}
    assert user.level == result["assessed_level"]
    rows = await _history(db_session)
    assert [(r.previous_level, r.new_level, r.change_type) for r in rows] == [
        ("A1", result["assessed_level"], "initial")
    ]


async def test_first_placement_may_land_below_a_self_reported_level(db_session, user):
    user.level = "B2"
    db_session.add(UserProficiencyProfile(user_id=user.id, assessed_level="B2"))
    await db_session.commit()

    result = await submit_placement_test(_submission(False), db_session, user)

    assert result["assessed_level"] == "A1"
    assert user.level == "A1"


async def test_a_placement_retake_can_only_raise(db_session, user):
    first = await submit_placement_test(_submission(True), db_session, user)
    held = first["assessed_level"]

    retake = await submit_placement_test(_submission(False), db_session, user)

    assert retake["test_level"] == "A1"
    assert retake["level_changed"] is False
    assert user.certified_level is None
    assert user.level == held


async def test_a_placement_retake_raises_only_the_working_level(db_session, user):
    # The paper is fixed, so retakes certifying made C2 a matter of attempts;
    # the certified level now rises only through the level exam.
    await submit_placement_test(_submission(False), db_session, user)
    held = user.certified_level

    retake = await submit_placement_test(_submission(True), db_session, user)

    assert retake["level_changed"] is True
    assert user.level == retake["test_level"]
    assert user.certified_level == held
    assert "details" not in retake
    rows = await _history(db_session)
    assert "placement_retake" in {r.change_type for r in rows}
    assert "promotion" not in {r.change_type for r in rows}


async def test_a_backfilled_level_does_not_make_every_sitting_the_first(db_session, user):
    # Accounts from before certified_level was backfilled with users.level: a
    # first sitting scoring that same level changed nothing and so never set
    # placement_level, and each retake was then treated as a first sitting.
    user.certified_level = "A1"
    await db_session.commit()
    await submit_placement_test(_submission(False), db_session, user)

    await submit_placement_test(_submission(True), db_session, user)

    assert user.certified_level == "A1"
    assert (await _profile(db_session, user)).placement_level == "A1"


async def test_first_placement_sets_only_the_working_level(db_session, user):
    # The paper is 20 fixed questions with a public key: certifying from it put
    # C2 and the Master rank cap one sitting away. Only the level exam certifies.
    from app.services.rank_service import rank_proficiency_level

    result = await submit_placement_test(_submission(True), db_session, user)

    assert result["test_level"] == "C2"
    assert user.level == "C2"
    assert (await _profile(db_session, user)).assessed_level == "C2"
    assert user.certified_level is None
    assert result["certified_level"] == "A1"
    assert result["level_verified"] is False
    assert rank_proficiency_level(user) == "A1"


async def test_first_placement_never_lowers_an_existing_certified_level(db_session, user):
    user.certified_level = "B1"
    await db_session.commit()

    result = await submit_placement_test(_submission(False), db_session, user)

    assert user.level == "A1"
    assert user.certified_level == "B1"
    assert result["certified_level"] == "B1"
    assert result["level_verified"] is True


async def test_a_second_sitting_is_a_retake(db_session, user):
    await submit_placement_test(_submission(True), db_session, user)
    second = await submit_placement_test(_submission(True), db_session, user)

    assert user.certified_level is None
    assert second["level_verified"] is False
    tests = (await db_session.execute(select(LevelAssessmentTest))).scalars().all()
    assert sorted(t.test_type for t in tests) == ["initial", "level_up"]


async def test_learner_may_pick_a_working_level_both_ways_without_certifying(
    db_session, user
):
    from app.services.rank_service import rank_proficiency_level

    await submit_placement_test(_submission(False), db_session, user)

    await update_current_user_profile(UserUpdate(level="c1"), user, db_session)
    assert user.level == "C1"
    assert (await _profile(db_session, user)).assessed_level == "C1"
    assert user.certified_level is None
    assert rank_proficiency_level(user) == "A1"

    await set_working_level(WorkingLevelUpdate(level="A2"), db_session, user)
    assert user.level == "A2"
    assert user.certified_level is None

    rows = sorted(await _history(db_session), key=lambda r: r.triggered_at)
    assert [r.change_type for r in rows] == ["self_set", "self_set"]
    assert "demotion" not in {r.change_type for r in rows}


async def test_a_working_level_above_the_certified_one_is_unverified(db_session, user):
    from app.services.cefr_level_service import level_verified

    await submit_placement_test(_submission(False), db_session, user)
    assert level_verified(user)

    await set_working_level(WorkingLevelUpdate(level="B2"), db_session, user)
    assert not level_verified(user)

    await set_working_level(WorkingLevelUpdate(level="A1"), db_session, user)
    assert level_verified(user)


async def test_every_level_change_advances_the_learner_state_epoch(db_session, user):
    async def epoch():
        row = (
            await db_session.execute(
                select(LearnerStateProfile).where(LearnerStateProfile.user_id == user.id)
            )
        ).scalar_one_or_none()
        return row.state_epoch if row else 0

    await submit_placement_test(_submission(True), db_session, user)
    first = await epoch()
    await set_working_level(WorkingLevelUpdate(level="B1"), db_session, user)
    second = await epoch()
    await set_working_level(WorkingLevelUpdate(level="B1"), db_session, user)

    assert first >= 1
    assert second == first + 1
    assert await epoch() == second  # no change, no bump


async def test_a_change_drops_the_learner_card_and_the_insights_cache(
    db_session, user
):
    from unittest.mock import AsyncMock, patch

    redis = AsyncMock()
    with patch(
        "app.services.cefr_level_service.invalidate_learner_card", autospec=True
    ) as card, patch(
        "app.services.cefr_level_service.get_redis",
        autospec=True,
        return_value=redis,
    ):
        await set_working_level(WorkingLevelUpdate(level="B1"), db_session, user)

    card.assert_awaited_once_with(user.id)
    redis.delete.assert_awaited_once_with(f"rec:insights:{user.id}")


async def test_set_working_level_rejects_an_unknown_level(db_session, user):
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as raised:
        await set_working_level(WorkingLevelUpdate(level="Z9"), db_session, user)
    assert raised.value.status_code == 422


async def test_profile_update_ignores_an_unknown_level(db_session, user):
    await update_current_user_profile(UserUpdate(level="Z9"), user, db_session)

    assert user.level == "A1"


def test_rank_reads_the_certified_level_not_the_working_one():
    from app.services.rank_service import rank_proficiency_level

    user = User(level="C2", certified_level="A2")
    assert rank_proficiency_level(user) == "A2"
    assert rank_proficiency_level(User(level="C2", certified_level=None)) == "A1"
    assert rank_proficiency_level(User(level="B1", certified_level="b1")) == "B1"


async def test_only_the_level_exam_moves_the_certified_level(db_session, user):
    from app.services.cefr_level_service import apply_level_change, get_or_create_profile

    profile = await get_or_create_profile(db_session, user)
    for source in ("placement", "self"):
        with pytest.raises(ValueError, match="only the level exam certifies"):
            await apply_level_change(
                db_session, user, profile, source=source, certified="C2", initial=True
            )
        assert user.certified_level is None

    await apply_level_change(db_session, user, profile, source="exam", certified="B1")
    assert user.certified_level == "B1"
    assert profile.placement_level is None
    await apply_level_change(db_session, user, profile, source="exam", certified="A2")
    assert user.certified_level == "B1"


async def test_report_lists_learners_certified_by_placement_only(db_session, user):
    from datetime import datetime, timezone

    from scripts.report_placement_certifications import find_placement_certified

    now = datetime.now(timezone.utc)

    async def learner(name: str, certified: str, placed: str, exam: bool) -> User:
        row = User(
            email=f"{name}@example.com",
            username=name,
            hashed_password="x",
            level=certified,
            certified_level=certified,
        )
        db_session.add(row)
        await db_session.flush()
        sittings = [("initial", placed, False)] + ([("promotion", certified, True)] if exam else [])
        for test_type, level, changed in sittings:
            db_session.add(
                LevelAssessmentTest(
                    user_id=row.id,
                    test_type=test_type,
                    assessed_level=level,
                    overall_score=90.0,
                    skill_scores={},
                    questions_count=20,
                    correct_count=18,
                    started_at=now,
                    completed_at=now,
                    level_changed=changed,
                )
            )
        return row

    placed_only = await learner("placed", "C2", "C2", exam=False)
    await learner("examined", "B1", "B1", exam=True)
    await learner("elsewhere", "B2", "A2", exam=False)
    await db_session.commit()

    rows = await find_placement_certified(db_session)

    assert rows == [
        {"user_id": str(placed_only.id), "certified_level": "C2", "working_level": "C2"}
    ]
