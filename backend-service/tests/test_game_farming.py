"""Games pay for learning, not for scripts: retries, parallel rounds and replays."""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

from app.crud.games import create_game_session
from app.services import game_play_service as play

BASE = "/api/v1/games"


def _scramble(answer: str = "cat") -> dict:
    return {"expected_items": [{"id": "w", "answer": answer, "xp_value": 5, "reveal": {"word": answer}}]}


def test_a_third_scramble_miss_loses_the_word():
    data = _scramble()
    for _ in range(2):
        data, miss = play.attempt("word_scramble", data, "w", "tac")
        assert miss == {"resolved": False, "correct": False}
    data, lost = play.attempt("word_scramble", data, "w", "act")
    assert lost["resolved"] is True and lost["correct"] is False
    assert lost["reveal"] == {"word": "cat"}
    _, replay = play.attempt("word_scramble", data, "w", "cat")
    assert replay["correct"] is False and replay["replayed"] is True


def test_a_lost_pair_is_not_a_rescue():
    data = {"expected_items": [{"id": "w", "answer": "a cat", "reveal": {}}]}
    for _ in range(play.MAX_RETRY_MISSES):
        data, result = play.attempt("matching", data, "w", "a dog")
    assert result["resolved"] is True and result["rescued"] is False


def test_a_word_is_the_same_reward_in_every_game():
    scramble = {"id": "1", "answer": "Cat", "reveal": {"word": "cat"}}
    hangman = {"id": "x", "answer": "cat"}
    matching = {"id": "9", "answer": "a small animal", "reveal": {"word": "CAT"}}
    assert play.reward_key(scramble) == play.reward_key(hangman) == play.reward_key(matching)


def test_a_question_is_known_by_its_content_not_its_position():
    first = {"id": "1", "prompt": "She ___ a teacher.", "answer": "is", "options": ["is", "are", "am"]}
    again = {"id": "3", "prompt": "She ___ a teacher.", "answer": "is", "options": ["am", "is", "are"]}
    other = {"id": "1", "prompt": "He ___ a doctor.", "answer": "is", "options": ["is", "are", "am"]}
    assert play.reward_key(first) == play.reward_key(again) != play.reward_key(other)


def test_each_repeat_pays_half_down_to_nothing():
    assert [play.decayed_xp(10, k) for k in range(6)] == [10, 5, 2, 1, 0, 0]
    assert play.decayed_xp(0, 0) == 0


QUESTIONS = [
    {"id": "1", "answer": "is", "xp_value": 10, "topic": "be", "options": ["is", "are", "am", "be"],
     "reveal": {"correct_answer": "is"}},
    {"id": "2", "answer": "has", "xp_value": 10, "topic": "have", "options": ["has", "have", "had", "having"],
     "reveal": {"correct_answer": "has"}},
]


async def _played(db_session, user, started_ago: int) -> str:
    """A grammar round already answered correctly, started `started_ago` seconds back."""
    session = await create_game_session(
        db_session, user_id=user.id, game_type="grammar_quiz", cefr_level="A1",
        expected_items=[dict(q) for q in QUESTIONS], session_metadata={"protocol": 2},
    )
    session.started_at = datetime.now(timezone.utc) - timedelta(seconds=started_ago)
    session.session_data = {
        **session.session_data,
        "outcomes": {q["id"]: {"correct": True, "answer": q["answer"], "answered": True} for q in QUESTIONS},
    }
    await db_session.commit()
    return str(session.id)


async def _complete(client, headers, session_id: str, later: int = 0):
    with patch("app.routes.game_sessions.datetime", wraps=datetime) as clock:
        clock.now.side_effect = lambda tz=None: datetime.now(tz) + timedelta(seconds=later)
        response = await client.post(f"{BASE}/sessions/{session_id}/complete", headers=headers,
                                     json={"answers": []})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.asyncio
async def test_the_same_questions_pay_less_each_time(async_client, auth_headers, db_session, test_user):
    first = await _complete(async_client, auth_headers, await _played(db_session, test_user, 60))
    second_id = await _played(db_session, test_user, 0)
    second = await _complete(async_client, auth_headers, second_id, later=30)
    assert (first["base_xp"], second["base_xp"]) == (20, 10)
    # The app explains a smaller award with this figure.
    assert (first["xp_reduced_by_repeats"], second["xp_reduced_by_repeats"]) == (0, 10)
    replay = await _complete(async_client, auth_headers, second_id, later=40)
    assert replay["award_status"] == "already_awarded"
    assert replay["xp_reduced_by_repeats"] == 10


@pytest.mark.asyncio
async def test_repeats_fall_to_zero_and_stay_there(async_client, auth_headers, db_session, test_user):
    paid = []
    for round_ in range(6):
        session_id = await _played(db_session, test_user, 0)
        paid.append((await _complete(async_client, auth_headers, session_id, later=30 + 60 * round_))["base_xp"])
        # Each round starts after the previous one finished.
        from app.models.games import GameSession
        await db_session.execute(
            GameSession.__table__.update().where(GameSession.id == session_id)
            .values(completed_at=datetime.now(timezone.utc) - timedelta(hours=1) + timedelta(minutes=round_))
        )
        await db_session.commit()
    assert paid == [20, 10, 4, 2, 0, 0]


@pytest.mark.asyncio
async def test_a_round_played_alongside_a_paid_one_is_practice(
    async_client, auth_headers, db_session, test_user
):
    a = await _played(db_session, test_user, 60)
    b = await _played(db_session, test_user, 50)
    assert (await _complete(async_client, auth_headers, a))["xp_awarded"] == 20
    parallel = await _complete(async_client, auth_headers, b)
    assert parallel["correct_count"] == 2 and parallel["xp_awarded"] == 0
    assert parallel["award_status"] == "practice"


@pytest.mark.asyncio
async def test_a_round_faster_than_a_second_per_item_is_refused(
    async_client, auth_headers, db_session, test_user
):
    session = await create_game_session(
        db_session, user_id=test_user.id, game_type="grammar_quiz", cefr_level="A1",
        expected_items=[{**QUESTIONS[0], "id": str(i)} for i in range(8)],
        session_metadata={"protocol": 2},
    )
    session.started_at = datetime.now(timezone.utc) - timedelta(seconds=6)
    session.session_data = {
        **session.session_data,
        "outcomes": {str(i): {"correct": True, "answer": "is", "answered": True} for i in range(8)},
    }
    await db_session.commit()
    response = await async_client.post(f"{BASE}/sessions/{session.id}/complete", headers=auth_headers,
                                       json={"answers": []})
    assert response.status_code == 400, response.text


@pytest.mark.asyncio
async def test_leaving_early_still_completes(async_client, auth_headers, db_session, test_user):
    # Nothing answered after 6 s of an 8-item round: the floor counts answers.
    session = await create_game_session(
        db_session, user_id=test_user.id, game_type="grammar_quiz", cefr_level="A1",
        expected_items=[{**QUESTIONS[0], "id": str(i)} for i in range(8)],
        session_metadata={"protocol": 2},
    )
    session.started_at = datetime.now(timezone.utc) - timedelta(seconds=6)
    await db_session.commit()
    response = await async_client.post(f"{BASE}/sessions/{session.id}/complete", headers=auth_headers,
                                       json={"answers": []})
    assert response.status_code == 200, response.text
    assert response.json()["xp_awarded"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("game", ["fill-blank", "grammar-quiz"])
async def test_every_question_keeps_its_prompt_so_reward_keys_stay_distinct(
    async_client, auth_headers, db_session, game
):
    """reward_key hashes the prompt; without it, questions sharing an answer and
    options would share one key and decay each other's XP."""
    from app.models.games import GameSession

    started = await async_client.get(
        f"{BASE}/{game}", params={"protocol": 2, "level": "A1", "count": 10}, headers=auth_headers
    )
    assert started.status_code == 200, started.text
    session = await db_session.get(GameSession, started.json()["session_id"])
    items = session.session_data["expected_items"]
    assert items and all(str(item.get("prompt") or "").strip() for item in items)
    by_prompt = {play.reward_key(item): item["prompt"] for item in items}
    assert len(by_prompt) == len({item["prompt"] for item in items})


async def _finish_round(client, headers, db, user, *, data: dict, xp_value: int = 10):
    session = await create_game_session(
        db, user_id=user.id, game_type="grammar_quiz", cefr_level="A1",
        expected_items=[{**QUESTIONS[0], "id": str(i), "prompt": f"Question {i}", "xp_value": xp_value}
                        for i in range(8)],
        session_metadata={"protocol": 2, **data},
    )
    session.started_at = datetime.now(timezone.utc) - timedelta(seconds=30)
    await db.commit()
    url = f"{BASE}/sessions/{session.id}/complete"
    response = await client.post(url, headers=headers, json={"answers": []})
    assert response.status_code == 200, response.text
    return url, response.json()


async def _activity(db, user) -> tuple[int, int, int]:
    from sqlalchemy import func, select

    from app.models.progress import DailyActivity, Streak
    from app.services.achievement_checker_service import AchievementCheckerService

    streaks = await db.scalar(select(func.count(Streak.id)).where(Streak.user_id == user.id))
    days = await db.scalar(select(func.count(DailyActivity.id)).where(DailyActivity.user_id == user.id))
    stats = await AchievementCheckerService(db)._get_user_stats(user.id, {"game_complete"})
    return streaks, days, stats["games_completed"]


@pytest.mark.asyncio
async def test_a_round_without_an_answer_is_not_activity(async_client, auth_headers, db_session, test_user):
    url, first = await _finish_round(async_client, auth_headers, db_session, test_user, data={})
    assert (first["xp_awarded"], first["award_status"]) == (0, "no_reward")
    assert await _activity(db_session, test_user) == (0, 0, 0)

    again = await async_client.post(url, headers=auth_headers, json={"answers": []})
    assert again.status_code == 200, again.text
    assert (again.json()["xp_awarded"], again.json()["total_count"]) == (0, 8)


@pytest.mark.asyncio
async def test_an_answered_round_that_pays_nothing_is_still_activity(
    async_client, auth_headers, db_session, test_user
):
    outcomes = {"0": {"correct": False, "answered": True, "answer": "are"}}
    _, body = await _finish_round(async_client, auth_headers, db_session, test_user, data={"outcomes": outcomes})
    assert body["xp_awarded"] == 0
    assert await _activity(db_session, test_user) == (1, 1, 1)
