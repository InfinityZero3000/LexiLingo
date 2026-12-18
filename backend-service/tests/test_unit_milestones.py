"""Unit milestones and their optional scramble bonus use real HTTP routes and DB state."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.models.course import Lesson
from app.models.games import GameSession

pytestmark = pytest.mark.asyncio
LEARNING = "/api/v1/learning"
GAMES = "/api/v1/games"


@pytest.fixture
async def milestone_unit(db_session, test_course, test_unit, test_lesson):
    test_course.level = "A2"
    second = Lesson(
        course_id=test_course.id,
        unit_id=test_unit.id,
        title="Second playable lesson",
        order_index=1,
        lesson_type="vocabulary",
        pass_threshold=70,
        xp_reward=20,
        content={
            "exercises": [
                {
                    "id": "unit-second",
                    "type": "fill_blank",
                    "question": "I {blank} learning",
                    "correct_answer": "am",
                }
            ]
        },
    )
    empty = Lesson(
        course_id=test_course.id,
        unit_id=test_unit.id,
        title="Unplayable draft",
        order_index=2,
        lesson_type="vocabulary",
        content={"exercises": []},
    )
    db_session.add_all([second, empty])
    await db_session.commit()
    return test_course, test_unit, (test_lesson, second)


async def _wallet(client, headers):
    response = await client.get("/api/v1/gamification/wallet", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["data"]["gems"]


async def _answered_lesson(client, headers, lesson):
    start = await client.post(f"{LEARNING}/lessons/{lesson.id}/start", headers=headers)
    assert start.status_code == 200, start.text
    attempt_id = start.json()["data"]["attempt_id"]
    for exercise in lesson.content["exercises"]:
        answer = await client.post(
            f"{LEARNING}/attempts/{attempt_id}/answer",
            headers=headers,
            json={
                "question_id": exercise["id"],
                "question_type": exercise["type"],
                "user_answer": exercise["correct_answer"],
                "time_spent_ms": 5000,
            },
        )
        assert answer.status_code == 200, answer.text
        assert answer.json()["data"]["is_correct"] is True
    return attempt_id


async def _complete(client, headers, attempt_id):
    response = await client.post(f"{LEARNING}/attempts/{attempt_id}/complete", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _earn_unit(client, headers, unit_data):
    *_, lessons = unit_data
    responses = []
    for lesson in lessons:
        attempt = await _answered_lesson(client, headers, lesson)
        responses.append(await _complete(client, headers, attempt))
    return responses


async def _roadmap_unit(client, headers, unit_data):
    course, unit, _ = unit_data
    response = await client.get(f"{LEARNING}/courses/{course.id}/roadmap", headers=headers)
    assert response.status_code == 200, response.text
    return next(row for row in response.json()["data"]["units"] if row["unit_id"] == str(unit.id))


async def _start_bonus(client, headers, unit_id, **params):
    response = await client.get(
        f"{GAMES}/word-scramble",
        headers=headers,
        params={
            "protocol": 2,
            "unit_id": str(unit_id),
            **params,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


async def _play_scramble(client, headers, db, game, correct_count):
    session = await db.get(GameSession, uuid.UUID(game["session_id"]))
    # Represent an elapsed real round without sleeping or mocking the DB/clock.
    session.started_at = datetime.now(UTC) - timedelta(seconds=30)
    await db.commit()
    expected = list(session.session_data["expected_items"])
    for index, item in enumerate(expected):
        if index < correct_count:
            endpoint, body = "attempt", {"item_id": str(item["id"]), "answer": item["answer"]}
        else:
            endpoint, body = "resolve", {"item_id": str(item["id"])}
        response = await client.post(
            f"{GAMES}/sessions/{game['session_id']}/{endpoint}", headers=headers, json=body
        )
        assert response.status_code == 200, response.text
    return expected


async def _finish_game(client, headers, game, **claims):
    response = await client.post(
        f"{GAMES}/sessions/{game['session_id']}/complete", headers=headers, json=claims
    )
    assert response.status_code == 200, response.text
    return response.json()


async def test_unit_reward_requires_every_playable_lesson_and_only_pays_once(
    async_client, auth_headers, milestone_unit
):
    _, _, lessons = milestone_unit
    before = await _wallet(async_client, auth_headers)
    initial = await _roadmap_unit(async_client, auth_headers, milestone_unit)
    assert (
        initial["reward_gems"],
        initial["reward_claimed"],
        initial["bonus_gems"],
        initial["bonus_claimed"],
    ) == (10, False, 5, False)
    first_id = await _answered_lesson(async_client, auth_headers, lessons[0])
    first = await _complete(async_client, auth_headers, first_id)
    assert first["unit_gems_awarded"] == 0
    assert await _wallet(async_client, auth_headers) == before
    last_id = await _answered_lesson(async_client, auth_headers, lessons[1])
    last = await _complete(async_client, auth_headers, last_id)
    assert last["unit_gems_awarded"] == 10
    assert 0 < first["course_progress"] < last["course_progress"] <= 100
    assert await _wallet(async_client, auth_headers) == before + 10
    assert (await _complete(async_client, auth_headers, last_id))[
        "course_progress"
    ] == last["course_progress"]
    assert await _wallet(async_client, auth_headers) == before + 10
    # A newly played attempt of an already passed lesson is also ineligible.
    replay_id = await _answered_lesson(async_client, auth_headers, lessons[1])
    replay = await _complete(async_client, auth_headers, replay_id)
    assert replay["unit_gems_awarded"] == 0
    assert await _wallet(async_client, auth_headers) == before + 10
    roadmap = await _roadmap_unit(async_client, auth_headers, milestone_unit)
    assert roadmap["reward_claimed"] is True
    assert roadmap["bonus_claimed"] is False


async def test_unit_bonus_rejects_unearned_missing_and_hidden_units(
    async_client, auth_headers, db_session, milestone_unit
):
    course, unit, _ = milestone_unit
    path = f"{GAMES}/word-scramble"
    denied = await async_client.get(
        path, headers=auth_headers, params={"protocol": 2, "unit_id": str(unit.id)}
    )
    assert denied.status_code == 403, denied.text
    missing = await async_client.get(
        path, headers=auth_headers, params={"protocol": 2, "unit_id": str(uuid.uuid4())}
    )
    assert missing.status_code == 404, missing.text
    course.is_published = False
    await db_session.commit()
    hidden = await async_client.get(
        path, headers=auth_headers, params={"protocol": 2, "unit_id": str(unit.id)}
    )
    assert hidden.status_code == 404, hidden.text


async def test_unit_bonus_uses_course_level_and_five_words_and_pays_five_gems_once(
    async_client, auth_headers, db_session, milestone_unit
):
    _, unit, _ = milestone_unit
    await _earn_unit(async_client, auth_headers, milestone_unit)
    before = await _wallet(async_client, auth_headers)
    game = await _start_bonus(async_client, auth_headers, unit.id, level="C2", count=20)
    assert game["cefr_level"] == "A2"
    assert game["total"] == len(game["words"]) == 5
    assert all(word["cefr_level"] == "A2" and "word" not in word for word in game["words"])
    await _play_scramble(async_client, auth_headers, db_session, game, correct_count=3)
    done = await _finish_game(async_client, auth_headers, game)
    assert (done["correct_count"], done["total_count"], done["bonus_gems_awarded"]) == (3, 5, 5)
    assert await _wallet(async_client, auth_headers) == before + 5
    retry = await _finish_game(async_client, auth_headers, game)
    assert retry["award_status"] == "already_awarded"
    assert retry["bonus_gems_awarded"] == 5
    assert await _wallet(async_client, auth_headers) == before + 5
    # A new successful round for the same unit cannot mint the bonus again.
    another = await _start_bonus(async_client, auth_headers, unit.id)
    await _play_scramble(async_client, auth_headers, db_session, another, correct_count=5)
    replay = await _finish_game(async_client, auth_headers, another)
    assert replay["bonus_gems_awarded"] == 0
    assert await _wallet(async_client, auth_headers) == before + 5
    roadmap = await _roadmap_unit(async_client, auth_headers, milestone_unit)
    assert roadmap["reward_claimed"] is roadmap["bonus_claimed"] is True


async def test_forged_completion_answers_cannot_turn_two_correct_into_a_bonus(
    async_client, auth_headers, db_session, milestone_unit
):
    _, unit, _ = milestone_unit
    await _earn_unit(async_client, auth_headers, milestone_unit)
    before = await _wallet(async_client, auth_headers)
    game = await _start_bonus(async_client, auth_headers, unit.id, count=3, level="A1")
    assert game["total"] == 5
    expected = await _play_scramble(async_client, auth_headers, db_session, game, correct_count=2)
    done = await _finish_game(
        async_client,
        auth_headers,
        game,
        answers=[{"id": str(item["id"]), "answer": item["answer"]} for item in expected],
        bonus_gems_awarded=500,
        unit_gems_awarded=500,
        client_duration_seconds=600,
    )
    assert done["correct_count"] == 2
    assert done["bonus_gems_awarded"] == 0
    assert await _wallet(async_client, auth_headers) == before
    assert (await _roadmap_unit(async_client, auth_headers, milestone_unit))[
        "bonus_claimed"
    ] is False


async def test_ordinary_word_scramble_never_awards_unit_bonus(
    async_client, auth_headers, db_session, milestone_unit
):
    await _earn_unit(async_client, auth_headers, milestone_unit)
    before = await _wallet(async_client, auth_headers)
    response = await async_client.get(
        f"{GAMES}/word-scramble",
        headers=auth_headers,
        params={"protocol": 2, "level": "A1", "count": 3},
    )
    assert response.status_code == 200, response.text
    game = response.json()
    assert game["cefr_level"] == "A1" and game["total"] == 3
    await _play_scramble(async_client, auth_headers, db_session, game, correct_count=3)
    done = await _finish_game(async_client, auth_headers, game)
    assert done["bonus_gems_awarded"] == 0
    assert await _wallet(async_client, auth_headers) == before


async def test_short_legacy_unit_round_cannot_earn_bonus_despite_perfect_score(
    async_client, auth_headers, db_session, test_user, milestone_unit
):
    _, unit, _ = milestone_unit
    await _earn_unit(async_client, auth_headers, milestone_unit)
    before = await _wallet(async_client, auth_headers)
    session = GameSession(
        user_id=test_user.id,
        game_type="word_scramble",
        cefr_level="A2",
        total_questions=2,
        started_at=datetime.now(UTC) - timedelta(seconds=30),
        session_data={
            "protocol": 2,
            "unit_id": str(unit.id),
            "expected_items": [
                {"id": "old-1", "answer": "garden", "xp_value": 5},
                {"id": "old-2", "answer": "travel", "xp_value": 5},
            ],
            "outcomes": {
                "old-1": {"correct": True, "answer": "garden"},
                "old-2": {"correct": True, "answer": "travel"},
            },
        },
    )
    db_session.add(session)
    await db_session.commit()
    done = await _finish_game(async_client, auth_headers, {"session_id": str(session.id)})
    assert (done["correct_count"], done["total_count"]) == (2, 2)
    assert done["bonus_gems_awarded"] == 0
    assert await _wallet(async_client, auth_headers) == before


async def test_concurrent_final_completions_credit_unit_only_once(
    async_client, auth_headers, db_engine, db_session, milestone_unit
):
    import asyncio

    from httpx import ASGITransport, AsyncClient
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from app.core.database import get_db
    from app.main import app

    _, _, lessons = milestone_unit
    first = await _answered_lesson(async_client, auth_headers, lessons[0])
    await _complete(async_client, auth_headers, first)
    before = await _wallet(async_client, auth_headers)
    last = await _answered_lesson(async_client, auth_headers, lessons[1])
    await db_session.commit()
    sessions = async_sessionmaker(db_engine, expire_on_commit=False)
    ready = asyncio.Barrier(2)

    async def separate_connection():
        async with sessions() as session:
            await ready.wait()
            yield session

    previous = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = separate_connection
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            results = await asyncio.wait_for(
                asyncio.gather(
                    _complete(client, auth_headers, last), _complete(client, auth_headers, last)
                ),
                timeout=10,
            )
    finally:
        if previous is None:
            app.dependency_overrides.pop(get_db, None)
        else:
            app.dependency_overrides[get_db] = previous
    assert sorted(result["unit_gems_awarded"] for result in results) == [0, 10]
    assert await _wallet(async_client, auth_headers) == before + 10
    assert (await _roadmap_unit(async_client, auth_headers, milestone_unit))[
        "reward_claimed"
    ] is True


async def test_another_learners_unit_grant_does_not_unlock_bonus(
    async_client, auth_headers, db_session, milestone_unit
):
    from app.core.security import create_access_token
    from app.models.user import User

    _, unit, _ = milestone_unit
    await _earn_unit(async_client, auth_headers, milestone_unit)
    other = User(
        email="unit-other@example.com",
        username="unit-other",
        hashed_password="unused",
        is_active=True,
        is_verified=True,
    )
    db_session.add(other)
    await db_session.commit()
    other_headers = {"Authorization": f"Bearer {create_access_token(data={'sub': str(other.id)})}"}
    response = await async_client.get(
        f"{GAMES}/word-scramble",
        headers=other_headers,
        params={"protocol": 2, "unit_id": str(unit.id)},
    )
    assert response.status_code == 403, response.text
    assert await _wallet(async_client, other_headers) == 0


async def test_unpublished_during_round_blocks_bonus(
    async_client, auth_headers, db_session, milestone_unit
):
    course, unit, _ = milestone_unit
    await _earn_unit(async_client, auth_headers, milestone_unit)
    before = await _wallet(async_client, auth_headers)
    game = await _start_bonus(async_client, auth_headers, unit.id)
    await _play_scramble(async_client, auth_headers, db_session, game, correct_count=5)
    course.is_published = False
    await db_session.commit()
    done = await _finish_game(async_client, auth_headers, game)
    assert done["bonus_gems_awarded"] == 0
    assert await _wallet(async_client, auth_headers) == before


async def test_rollback_does_not_consume_unit_reward(db_session, test_user, test_lesson):
    from sqlalchemy import select

    from app.models.gamification import UserWallet, WalletTransaction
    from app.models.progress import LessonCompletion
    from app.models.reward_grant import UserRewardGrant
    from app.services.unit_milestones import reward_passed_unit

    uid = test_user.id
    db_session.add(
        LessonCompletion(
            user_id=uid,
            lesson_id=test_lesson.id,
            is_passed=True,
            best_score=100,
        )
    )
    await db_session.commit()
    async with db_session.begin_nested() as transaction:
        assert await reward_passed_unit(db_session, uid, test_lesson) == 10
        await transaction.rollback()

    for model in (UserRewardGrant, WalletTransaction, UserWallet):
        assert await db_session.scalar(select(model).where(model.user_id == uid)) is None
    assert await reward_passed_unit(db_session, uid, test_lesson) == 10
    await db_session.commit()
    assert await db_session.scalar(select(UserWallet.gems).where(UserWallet.user_id == uid)) == 10
