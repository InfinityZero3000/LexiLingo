"""Lesson counts are read from completions, and the daily goal needs the goal's XP."""

import uuid

import pytest
from sqlalchemy import select

from app.models.course import Lesson
from app.models.progress import DailyActivity, LessonCompletion
from app.routes.learner_card import get_learner_card
from app.services.streak_service import record_daily_activity


@pytest.mark.parametrize(("xp", "met"), [(0, False), (1, False), (19, False), (20, True)])
async def test_the_first_activity_of_a_day_meets_the_goal_only_by_reaching_it(xp, met, db_session, test_user):
    daily = await record_daily_activity(db_session, test_user.id, xp_earned=xp, today=_utc_day())
    await db_session.commit()

    assert bool(daily.daily_goal_met) is met
    assert daily.daily_goal_xp == 20


async def test_the_goal_is_met_by_the_total_and_a_custom_goal_is_kept(db_session, test_user):
    await record_daily_activity(db_session, test_user.id, xp_earned=12, today=_utc_day())
    await db_session.commit()
    row = (await db_session.execute(select(DailyActivity))).scalar_one()
    row.daily_goal_xp = 30
    await db_session.commit()

    assert not (await record_daily_activity(db_session, test_user.id, xp_earned=10, today=_utc_day())).daily_goal_met
    assert (await record_daily_activity(db_session, test_user.id, xp_earned=8, today=_utc_day())).daily_goal_met


async def test_lexi_and_the_profile_count_passed_lessons(
    async_client, auth_headers, db_session, test_user, test_lesson
):
    before = await get_learner_card(str(test_user.id), "test", db_session)
    db_session.add(LessonCompletion(user_id=test_user.id, lesson_id=test_lesson.id, is_passed=True))
    await db_session.commit()

    card = await get_learner_card(str(test_user.id), "test", db_session)
    profile = await async_client.get("/api/v1/proficiency/profile", headers=auth_headers)

    assert (before["lessons_completed"], card["lessons_completed"]) == (0, 1)
    assert profile.status_code == 200, profile.text
    assert profile.json()["statistics"]["lessons_completed"] == 1


def _utc_day():
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).date()
