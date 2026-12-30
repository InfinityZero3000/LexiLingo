"""The admin activity timeline must render a learner who has finished a lesson."""

from datetime import timedelta

from app.core.learner_time import learner_clock
from app.models.progress import LessonCompletion, Streak


async def test_activity_timeline_includes_lesson_completions(
    async_client, db_session, admin_headers, test_user, test_lesson
):
    db_session.add(
        LessonCompletion(user_id=test_user.id, lesson_id=test_lesson.id, is_passed=True, best_score=85)
    )
    await db_session.commit()

    response = await async_client.get(
        f"/api/v1/admin/users/{test_user.id}/activity", headers=admin_headers
    )

    assert response.status_code == 200, response.text
    [entry] = response.json()["data"]
    assert entry["activity_type"] == "lesson_completed"
    assert "85%" in entry["description"]


async def test_user_role_filter_includes_accounts_that_have_no_role_row(
    async_client, admin_headers, test_user
):
    # They are listed as "User" (role_level 0), so filtering by "User" must keep them.
    assert test_user.role_id is None

    response = await async_client.get("/api/v1/admin/users?role=0", headers=admin_headers)

    assert [u["email"] for u in response.json()["data"]["users"]] == [test_user.email]


async def test_user_detail_shows_the_streak_the_learner_sees(async_client, db_session, admin_headers, test_user):
    today = learner_clock(test_user).today
    streak = Streak(user_id=test_user.id, current_streak=6, longest_streak=9, last_activity_date=today)
    db_session.add(streak)
    await db_session.commit()

    async def shown(method, **kwargs):
        response = await async_client.request(
            method, f"/api/v1/admin/users/{test_user.id}", headers=admin_headers, **kwargs)
        assert response.status_code == 200, response.text
        return response.json()["data"]["streak_days"]

    assert await shown("GET") == 6
    assert await shown("PUT", json={"display_name": "Ann"}) == 6

    streak.last_activity_date = today - timedelta(days=5)
    await db_session.commit()
    assert await shown("GET") == 0
