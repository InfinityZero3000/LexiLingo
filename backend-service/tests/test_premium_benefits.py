"""Premium in lessons and streaks: wrong answers take no heart, two streak freezes a month."""

from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import select

from app.core import learner_time
from app.models.entitlement import UserEntitlement
from app.models.progress import Streak
from app.models.reward_grant import UserRewardGrant
from app.services.streak_service import update_user_streak

WRONG = {
    "question_id": "00000000-0000-0000-0000-000000000002",
    "question_type": "fill_blank",
    "user_answer": "nope",
    "time_spent_ms": 3000,
}


async def _premium(db, user_id, *, expires_at: datetime | None = None) -> None:
    db.add(UserEntitlement(
        user_id=user_id, entitlement_id="premium", status="active", source="revenuecat", expires_at=expires_at,
    ))
    await db.commit()


async def _answer(client, headers, attempt):
    return await client.post(f"/api/v1/learning/attempts/{attempt.id}/answer", json=WRONG, headers=headers)


async def test_a_wrong_answer_takes_no_heart_from_premium(
    async_client, db_session, auth_headers, test_user, test_lesson_attempt
):
    test_lesson_attempt.lives_remaining = 1
    await _premium(db_session, test_user.id)
    response = await _answer(async_client, auth_headers, test_lesson_attempt)
    assert response.json()["data"]["is_correct"] is False
    assert response.json()["data"]["lives_remaining"] == 1


async def test_an_expired_subscription_loses_hearts_again(
    async_client, db_session, auth_headers, test_user, test_lesson_attempt
):
    test_lesson_attempt.lives_remaining = 2
    await _premium(db_session, test_user.id, expires_at=datetime.now(UTC) - timedelta(minutes=1))
    assert (await _answer(async_client, auth_headers, test_lesson_attempt)).json()["data"]["lives_remaining"] == 1


async def test_premium_bought_at_zero_hearts_continues_the_same_lesson(
    async_client, db_session, auth_headers, test_user, test_lesson, test_lesson_attempt
):
    test_lesson_attempt.lives_remaining = 0
    await db_session.commit()
    assert (await _answer(async_client, auth_headers, test_lesson_attempt)).status_code == 409

    await _premium(db_session, test_user.id)
    response = await _answer(async_client, auth_headers, test_lesson_attempt)
    assert response.status_code == 200 and response.json()["data"]["lives_remaining"] == 3


async def test_start_resumes_an_empty_attempt_for_premium_and_says_so(
    async_client, db_session, auth_headers, test_user, test_lesson, test_lesson_attempt
):
    test_lesson_attempt.lives_remaining = 0
    await _premium(db_session, test_user.id)
    data = (await async_client.post(f"/api/v1/learning/lessons/{test_lesson.id}/start", headers=auth_headers)).json()["data"]
    assert data["attempt_id"] == str(test_lesson_attempt.id)
    assert data["unlimited_hearts"] is True and data["lives_remaining"] == 3


async def test_start_says_nothing_is_unlimited_without_premium(async_client, auth_headers, test_lesson):
    data = (await async_client.post(f"/api/v1/learning/lessons/{test_lesson.id}/start", headers=auth_headers)).json()["data"]
    assert data["unlimited_hearts"] is False


def _on(monkeypatch, day: date) -> None:
    monkeypatch.setattr(learner_time, "utcnow", lambda: datetime.combine(day, time(12), tzinfo=UTC))


async def _active(db, monkeypatch, user_id, day: date) -> tuple[Streak, bool]:
    _on(monkeypatch, day)
    streak, _, saved, _ = await update_user_streak(db, user_id)
    await db.commit()
    return streak, saved


async def test_two_freezes_a_month_once(monkeypatch, db_session, test_user):
    await _premium(db_session, test_user.id)
    for day in (10, 11, 12):
        streak, _ = await _active(db_session, monkeypatch, test_user.id, date(2026, 6, day))
    assert streak.freeze_count == 2

    streak, saved = await _active(db_session, monkeypatch, test_user.id, date(2026, 6, 14))
    assert saved and streak.freeze_count == 1 and streak.current_streak == 4

    streak, _ = await _active(db_session, monkeypatch, test_user.id, date(2026, 7, 1))
    assert streak.freeze_count == 3
    keys = await db_session.scalars(
        select(UserRewardGrant.reward_key).where(UserRewardGrant.reward_key.like("premium_freeze:%"))
    )
    assert sorted(keys) == ["premium_freeze:2026-06", "premium_freeze:2026-07"]


async def test_the_months_freeze_is_there_for_the_day_that_needs_it(monkeypatch, db_session, test_user):
    await _active(db_session, monkeypatch, test_user.id, date(2026, 6, 29))
    await _premium(db_session, test_user.id)
    streak, saved = await _active(db_session, monkeypatch, test_user.id, date(2026, 7, 1))
    assert saved and streak.current_streak == 2 and streak.freeze_count == 1


async def test_a_free_learner_gets_no_freeze(monkeypatch, db_session, test_user):
    streak, _ = await _active(db_session, monkeypatch, test_user.id, date(2026, 6, 10))
    assert streak.freeze_count == 0


async def test_the_freeze_button_uses_the_months_freeze(async_client, db_session, auth_headers, test_user):
    yesterday = datetime.now(UTC).date() - timedelta(days=1)
    db_session.add(Streak(user_id=test_user.id, current_streak=5, longest_streak=5, last_activity_date=yesterday, freeze_count=0))
    await db_session.commit()
    assert (await async_client.post("/api/v1/progress/streak/freeze", headers=auth_headers)).status_code == 400
    await _premium(db_session, test_user.id)
    response = await async_client.post("/api/v1/progress/streak/freeze", headers=auth_headers)
    assert response.status_code == 200 and response.json()["data"]["freeze_count"] == 1
