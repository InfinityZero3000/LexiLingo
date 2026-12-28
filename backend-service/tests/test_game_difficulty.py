"""The selected game level controls content, not the learner's CEFR assessment."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import select

from app.models.games import GameSession, GameWord
from app.models.proficiency import ExerciseAttempt, SkillDailyStat, SkillType, UserSkillScore
from app.routes import games
from app.core import game_banks
from app.routes.challenges import calculate_challenge_progress
from app.services.recommendation_service import discovery_profile

BASE = "/api/v1/games"
LEVELS = ("A1", "A2", "B1", "B2", "C1", "C2")
QUIZZES = {
    "fill-blank": (game_banks.FILL_BLANK_BANK, "sentence", "grammar_tip"),
    "grammar-quiz": (game_banks.GRAMMAR_QUIZ_BANK, "question", "explanation"),
}
GAMES = ("word-scramble", "matching", "spelling-bee", "hangman", *QUIZZES)


@pytest.mark.parametrize("path", GAMES)
@pytest.mark.parametrize("level", LEVELS)
async def test_requested_level_matches_session_content(
    async_client, auth_headers, db_session, path, level
):
    # An existing row must not suppress seeding of the requested level.
    db_session.add(
        GameWord(
            word="hat", definition="Headwear", cefr_level="A1", category="clothes", letter_count=3
        )
    )
    await db_session.commit()
    response = await async_client.get(
        f"{BASE}/{path}", headers=auth_headers, params={"protocol": 2, "level": level}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    session = await db_session.get(GameSession, UUID(body["session_id"]))
    assert body["cefr_level"] == session.cefr_level == level
    items = session.session_data["expected_items"]
    assert items

    if path in QUIZZES:
        bank, prompt, _ = QUIZZES[path]
        prompts = {q[prompt] for q in bank[level]}
        assert {q["cefr_level"] for q in body["questions"]} == {level}
        assert {q[prompt] for q in body["questions"]} == {i["prompt"] for i in items} <= prompts
    else:
        ids = [UUID(i["id"]) for i in items]
        words = (await db_session.scalars(select(GameWord).where(GameWord.id.in_(ids)))).all()
        assert len(words) == len(ids)
        assert {word.cefr_level for word in words} == {level}


async def test_hangman_tops_up_a_level_with_one_word(async_client, auth_headers, db_session):
    db_session.add(
        GameWord(
            word="hat", definition="Headwear", cefr_level="A1", category="clothes", letter_count=3
        )
    )
    await db_session.commit()
    response = await async_client.get(
        f"{BASE}/hangman", headers=auth_headers, params={"protocol": 2, "level": "A1"}
    )
    assert response.status_code == 200, response.text
    pool = (await db_session.scalars(select(GameWord.cefr_level))).all()
    assert len(pool) >= 8 and set(pool) == {"A1"}


@pytest.mark.parametrize("path", QUIZZES)
def test_advanced_quizzes_have_distinct_questions_and_valid_answers(path):
    bank, prompt, feedback = QUIZZES[path]
    seen = {q[prompt] for level in LEVELS[:4] for q in bank[level]}
    for level in ("C1", "C2"):
        assert len(bank[level]) > (8 if path == "fill-blank" else 10)
        for q in bank[level]:
            assert q["cefr_level"] == level
            assert q[prompt].strip() and q[prompt] not in seen
            seen.add(q[prompt])
            assert len(set(q["options"])) == len(q["options"]) == 4
            assert q["correct_answer"] in q["options"]
            assert q[feedback].strip()


async def test_unsupported_levels_are_rejected(async_client, auth_headers):
    for path in GAMES:
        response = await async_client.get(
            f"{BASE}/{path}", headers=auth_headers, params={"protocol": 2, "level": "C3"}
        )
        assert response.status_code == 422, path


async def test_manual_grammar_counts_answers_once_without_assessing_cefr(
    async_client, auth_headers, db_session, test_user
):
    test_user.level, test_user.certified_level = "B1", "A2"
    await db_session.commit()
    before = await discovery_profile(db_session, test_user.id)
    start = await async_client.get(
        f"{BASE}/grammar-quiz",
        headers=auth_headers,
        params={"protocol": 2, "level": "C2", "count": 4},
    )
    assert start.status_code == 200, start.text
    session = await db_session.get(GameSession, UUID(start.json()["session_id"]))
    session.started_at -= timedelta(seconds=30)
    await db_session.commit()
    url = f"{BASE}/sessions/{session.id}"
    right, wrong, skipped, untouched = session.session_data["expected_items"]
    for item, answer in [(right, right["answer"]), (wrong, "nonsense")]:
        reply = await async_client.post(
            f"{url}/attempt", headers=auth_headers, json={"item_id": item["id"], "answer": answer}
        )
        assert reply.status_code == 200, reply.text
    skip = await async_client.post(
        f"{url}/resolve", headers=auth_headers, json={"item_id": skipped["id"]}
    )
    assert skip.status_code == 200, skip.text

    # A client claim for an untouched question and a completion retry add no progress.
    for _ in range(2):
        done = await async_client.post(
            f"{url}/complete",
            headers=auth_headers,
            json={"answers": [{"id": untouched["id"], "answer": untouched["answer"]}]},
        )
        assert done.status_code == 200, done.text
        assert done.json()["correct_count"] == 1

    await db_session.refresh(session)
    await db_session.refresh(test_user)
    drill = {"category": "lesson", "id": "grammar_drill"}
    assert (
        await calculate_challenge_progress(
            db_session, test_user.id, drill, session.completed_at.date()
        )
        == 2
    )
    assert (test_user.level, test_user.certified_level) == ("B1", "A2")
    assert await db_session.scalar(select(UserSkillScore.id)) is None
    assert await db_session.scalar(select(ExerciseAttempt.id)) is None
    assert await discovery_profile(db_session, test_user.id) == before


@pytest.mark.parametrize(
    "timers", [games.TIMER_BY_LEVEL, games.MATCH_SECONDS, games.BLANK_SECONDS, games.QUIZ_SECONDS]
)
def test_each_timed_game_gets_stricter_at_each_level(timers):
    assert all(timers[a] > timers[b] > 0 for a, b in zip(LEVELS, LEVELS[1:], strict=False))


async def test_grammar_drill_combines_today_only_without_recounting_legacy_games(
    db_session, test_user
):
    now = datetime.now(UTC)
    db_session.add(
        SkillDailyStat(user_id=test_user.id, day=now.date(), skill=SkillType.GRAMMAR, attempts=3)
    )
    for game, at, data in [
        ("grammar_quiz", now, {}),  # Already in the old proficiency rollup.
        ("fill_blank", now, {"challenge_answers": 2}),
        ("grammar_quiz", now, {"challenge_answers": 4}),
        ("matching", now, {"challenge_answers": 8}),
        ("grammar_quiz", None, {"challenge_answers": 1}),
        ("fill_blank", now - timedelta(days=1), {"challenge_answers": 5}),
    ]:
        db_session.add(
            GameSession(user_id=test_user.id, game_type=game, completed_at=at, session_data=data)
        )
    await db_session.commit()
    drill = {"category": "lesson", "id": "grammar_drill"}
    assert await calculate_challenge_progress(db_session, test_user.id, drill, now.date()) == 9
    drill["id"] = "listening_drill"
    assert await calculate_challenge_progress(db_session, test_user.id, drill, now.date()) == 0
