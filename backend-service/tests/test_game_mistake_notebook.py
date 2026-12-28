"""Wrong grammar and fill-blank answers reach the mistake notebook, graded by the server."""

from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest
from sqlalchemy import func, select

from app.models.mistake import MistakeNotebookEntry
from app.services.mistake_notebook_service import game_mistake_entry, upsert_mistake

BASE = "/api/v1/games"


async def _play(client, headers, path: str, wrong: int, count: int = 5) -> dict:
    """Start a protocol-2 round, answer ``wrong`` questions wrongly, leave the rest, complete."""
    resp = await client.get(f"{BASE}/{path}", params={"protocol": 2, "count": count}, headers=headers)
    assert resp.status_code == 200, resp.text
    game = resp.json()
    session = f"{BASE}/sessions/{game['session_id']}"
    for question in game["questions"][:wrong]:
        await client.post(f"{session}/attempt", headers=headers,
                          json={"item_id": str(question["id"]), "answer": "nonsense"})
    with patch("app.routes.game_sessions.datetime", wraps=datetime) as clock:
        clock.now.side_effect = lambda tz=None: datetime.now(tz) + timedelta(seconds=30)
        done = await client.post(f"{session}/complete", headers=headers,
                                 json={"answers": [], "client_duration_seconds": 30})
    assert done.status_code == 200, done.text
    return game


async def _entries(db_session) -> list[MistakeNotebookEntry]:
    db_session.expire_all()
    return list((await db_session.execute(select(MistakeNotebookEntry))).scalars().all())


@pytest.mark.asyncio
@pytest.mark.parametrize(("path", "source", "text_key"), [
    ("grammar-quiz", "game_grammar_quiz", "question"),
    ("fill-blank", "game_fill_blank", "sentence"),
])
async def test_each_wrong_answer_becomes_one_entry(async_client, auth_headers, db_session, path, source, text_key):
    game = await _play(async_client, auth_headers, path, wrong=2)

    entries = await _entries(db_session)
    assert len(entries) == 2
    asked = {q[text_key] for q in game["questions"][:2]}
    assert {e.question for e in entries} == asked
    for entry in entries:
        assert entry.source_type == source and entry.source_id == source
        assert entry.source_title.startswith(source)
        assert entry.selected_answer == "nonsense"
        assert entry.correct_answer and entry.correct_answer != "nonsense"
        assert entry.explanation
        assert (entry.skill, entry.status, entry.attempt_count) == ("grammar", "open", 1)

    listed = await async_client.get("/api/v1/mistakes", headers=auth_headers)
    assert {e["question"] for e in listed.json()["data"]} == asked


@pytest.mark.asyncio
async def test_unanswered_questions_file_nothing(async_client, auth_headers, db_session):
    await _play(async_client, auth_headers, "grammar-quiz", wrong=0)
    assert await _entries(db_session) == []


@pytest.mark.asyncio
async def test_replaying_the_completion_files_nothing_more(async_client, auth_headers, db_session):
    game = await _play(async_client, auth_headers, "grammar-quiz", wrong=1)
    with patch("app.routes.game_sessions.datetime", wraps=datetime) as clock:
        clock.now.side_effect = lambda tz=None: datetime.now(tz) + timedelta(seconds=30)
        again = await async_client.post(f"{BASE}/sessions/{game['session_id']}/complete",
                                        headers=auth_headers, json={"answers": []})
    assert again.status_code == 200, again.text
    entries = await _entries(db_session)
    assert [e.attempt_count for e in entries] == [1]


@pytest.mark.asyncio
async def test_missing_the_same_question_again_reopens_its_entry(db_session, test_user):
    expected = {"id": "1", "answer": "goes", "prompt": "She ___ to school.",
                "topic": "present_simple", "reveal": {"explanation": "Third person adds -s."}}
    first = game_mistake_entry("grammar_quiz", expected, "go", "s1")
    entry = await upsert_mistake(db_session, test_user.id, first, datetime.now(UTC))
    entry.status = "reviewed"
    await db_session.commit()

    again = game_mistake_entry("grammar_quiz", expected, "going", "s2")
    await upsert_mistake(db_session, test_user.id, again, datetime.now(UTC))
    await db_session.commit()

    count = await db_session.scalar(select(func.count()).select_from(MistakeNotebookEntry))
    assert count == 1
    assert (entry.attempt_count, entry.status, entry.selected_answer) == (2, "open", "going")
    assert entry.source_title == "game_grammar_quiz:Present Simple"


def test_vocabulary_games_and_old_sessions_file_nothing():
    expected = {"id": "1", "answer": "apple", "prompt": "fruit"}
    assert game_mistake_entry("word_scramble", expected, "aplpe", "s") is None
    assert game_mistake_entry("hangman", expected, "a", "s") is None
    assert game_mistake_entry("grammar_quiz", {"id": "1", "answer": "is"}, "are", "s") is None


def test_fill_blank_explains_with_its_grammar_tip():
    expected = {"id": "1", "answer": "an", "prompt": "I ate ___ apple.",
                "reveal": {"grammar_tip": "Use 'an' before a vowel sound."}}
    entry = game_mistake_entry("fill_blank", expected, "a", "s")
    assert entry.source_title == "game_fill_blank"
    assert entry.explanation == "Use 'an' before a vowel sound."
