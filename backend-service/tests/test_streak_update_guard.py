"""POST /progress/streak/update must not credit a day with nothing done in it."""

from datetime import datetime, timezone

from sqlalchemy import select

from app.models.learner_state import LearnerObservationEvent
from app.models.progress import DailyActivity, Streak

URL = "/api/v1/progress/streak/update"


async def test_a_day_with_no_activity_does_not_start_a_streak(async_client, auth_headers, test_user, db_session):
    response = await async_client.post(URL, headers=auth_headers)

    assert response.status_code == 200
    data = response.json()["data"]
    assert (data["current_streak"], data["streak_increased"]) == (0, False)
    assert (await db_session.execute(select(Streak).where(Streak.user_id == test_user.id))).scalar_one_or_none() is None


async def test_a_day_with_xp_or_a_passed_lesson_counts(async_client, auth_headers, test_user, db_session):
    db_session.add(
        DailyActivity(user_id=test_user.id, activity_date=datetime.now(timezone.utc).date(), lessons_completed=1)
    )
    await db_session.commit()

    data = (await async_client.post(URL, headers=auth_headers)).json()["data"]

    assert (data["current_streak"], data["streak_increased"]) == (1, True)


async def _chat_turns(db_session, user_id, count, *, skill=True):
    now = datetime.now(timezone.utc)
    for i in range(count):
        db_session.add(
            LearnerObservationEvent(
                event_id=f"{user_id.hex}{i:032d}"[:64],
                user_id=user_id,
                concept_id="grammar:present_perfect",
                outcome="correct",
                confidence=0.6,
                observed_at=now,
                payload={"skill": "writing", "score": 90.0} if skill else {"error_count": 0},
            )
        )
    await db_session.commit()


async def test_a_real_conversation_counts_without_any_xp(async_client, auth_headers, test_user, db_session):
    await _chat_turns(db_session, test_user.id, 3)

    data = (await async_client.post(URL, headers=auth_headers)).json()["data"]

    assert (data["current_streak"], data["streak_increased"]) == (1, True)
    daily = (await db_session.execute(select(DailyActivity).where(DailyActivity.user_id == test_user.id))).scalar_one()
    assert (daily.xp_earned or 0) == 0


async def test_one_or_two_chat_turns_do_not_count(async_client, auth_headers, test_user, db_session):
    await _chat_turns(db_session, test_user.id, 2)

    data = (await async_client.post(URL, headers=auth_headers)).json()["data"]

    assert (data["current_streak"], data["streak_increased"]) == (0, False)


async def test_turns_without_a_skill_payload_do_not_count(async_client, auth_headers, test_user, db_session):
    await _chat_turns(db_session, test_user.id, 5, skill=False)

    data = (await async_client.post(URL, headers=auth_headers)).json()["data"]

    assert (data["current_streak"], data["streak_increased"]) == (0, False)


async def test_calling_again_after_a_chat_day_counted_changes_nothing(async_client, auth_headers, test_user, db_session):
    await _chat_turns(db_session, test_user.id, 4)

    first = (await async_client.post(URL, headers=auth_headers)).json()["data"]
    second = (await async_client.post(URL, headers=auth_headers)).json()["data"]

    assert (first["current_streak"], first["is_active_today"]) == (1, True)
    assert (second["current_streak"], second["streak_increased"], second["is_active_today"]) == (1, False, True)
