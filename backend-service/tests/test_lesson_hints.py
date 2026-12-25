"""Lesson hints: bought from the attempt's pool, never give the answer away,
and cost XP on the server's record rather than the client's word."""

from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.progress import LessonAttempt
from app.services.lesson_hints import build_hint

MC = "00000000-0000-0000-0000-000000000001"  # 3 options, answer "Grammar fundamentals"
TYPED = "00000000-0000-0000-0000-000000000002"  # answer "am"


def test_choice_keeps_two_options_and_never_strikes_the_answer():
    four = {
        "id": "q", "ui_type": "multiple_choice",
        "options": ["a", "b", "c", "d"], "correct_answer": "c",
    }
    hint = build_hint(four)
    assert hint.kind == "eliminate"
    assert len(hint.eliminated) == 2 and "c" not in hint.eliminated
    assert build_hint(four) == hint  # same question, same hint


@pytest.mark.parametrize(
    ("exercise", "expected"),
    [
        ({"ui_type": "fill_in_the_blank", "correct_answer": "going"}, "g _ _ _ _"),
        ({"ui_type": "arrange_the_sentence", "correct_answer": "She is a teacher."}, "She …"),
        ({"ui_type": "match_word_to_meaning", "correct_answer": "happy:vui, sad:buồn"}, "happy → vui"),
    ],
)
def test_text_hints(exercise, expected):
    assert build_hint(exercise).text == expected


def test_admin_exact_hint_takes_priority_and_blank_falls_back():
    custom = {
        "id": "q",
        "ui_type": "multiple_choice",
        "options": ["a", "b", "c", "d"],
        "correct_answer": "c",
        "hint": "Look at the subject-verb agreement.",
    }
    hint = build_hint(custom)
    assert hint.kind == "text"
    assert hint.text == "Look at the subject-verb agreement."

    blank_fallback = {**custom, "hint": "   "}
    assert build_hint(blank_fallback).kind == "eliminate"


@pytest.mark.parametrize(
    "exercise",
    [
        {
            "ui_type": "true_or_false",
            "options": ["True", "False"],
            "correct_answer": "True",
            "explanation": "True because plural subjects take the base verb.",
        },
        {"ui_type": "short_writing_answer", "correct_answer": "anything"},
        {"ui_type": "multiple_choice", "options": ["a", "b"], "correct_answer": "a"},
        {"ui_type": "speaking_repeat", "correct_answer": "Hello world"},
        {"ui_type": "vocabulary_flashcard", "correct_answer": ""},
    ],
)
def test_every_exercise_type_has_a_non_spoiling_hint(exercise):
    hint = build_hint(exercise)
    assert hint is not None
    assert hint.kind == "text"
    assert hint.text
    if exercise.get("options") == ["True", "False"]:
        assert "True" not in hint.text


async def _hint(client: AsyncClient, headers: dict, attempt_id, question_id: str):
    return await client.post(
        f"/api/v1/learning/attempts/{attempt_id}/hint",
        headers=headers,
        json={"question_id": question_id},
    )


@pytest.mark.asyncio
async def test_a_hint_costs_one_and_asking_again_is_free(
    async_client: AsyncClient, auth_headers: dict, test_lesson_attempt: LessonAttempt
):
    first = await _hint(async_client, auth_headers, test_lesson_attempt.id, MC)
    assert first.status_code == 200
    data = first.json()["data"]
    assert data["kind"] == "eliminate"
    assert data["eliminated"] and "Grammar fundamentals" not in data["eliminated"]
    assert data["hints_remaining"] == 2

    again = (await _hint(async_client, auth_headers, test_lesson_attempt.id, MC)).json()["data"]
    assert again["eliminated"] == data["eliminated"]
    assert again["hints_remaining"] == 2


@pytest.mark.asyncio
async def test_no_hints_left_is_a_conflict(
    async_client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
    test_lesson_attempt: LessonAttempt,
):
    test_lesson_attempt.hints_used = 3
    await db_session.commit()
    response = await _hint(async_client, auth_headers, test_lesson_attempt.id, TYPED)
    assert response.status_code == 409
    assert "no_hints_left" in response.text


@pytest.mark.asyncio
async def test_hint_pack_bonus_extends_the_pool(
    async_client: AsyncClient,
    auth_headers: dict,
    db_session: AsyncSession,
    test_lesson_attempt: LessonAttempt,
):
    test_lesson_attempt.hints_used = 3
    test_lesson_attempt.bonus_hints = 5
    await db_session.commit()
    response = await _hint(async_client, auth_headers, test_lesson_attempt.id, TYPED)
    assert response.status_code == 200
    assert response.json()["data"] == {
        "kind": "text", "eliminated": [], "text": "a _", "hints_remaining": 4,
    }


@pytest.mark.asyncio
async def test_the_penalty_follows_the_server_record_not_the_claim(
    async_client: AsyncClient, auth_headers: dict, db_session: AsyncSession, test_lesson_attempt: LessonAttempt
):
    # Started 20 s ago by the server's clock, so no fast-answer bonus.
    test_lesson_attempt.started_at = datetime.now(timezone.utc) - timedelta(seconds=20)
    await db_session.commit()
    await _hint(async_client, auth_headers, test_lesson_attempt.id, MC)
    response = await async_client.post(
        f"/api/v1/learning/attempts/{test_lesson_attempt.id}/answer",
        headers=auth_headers,
        json={
            "question_id": MC,
            "question_type": "multiple_choice",
            "user_answer": "Grammar fundamentals",
            "time_spent_ms": 20000,
            "hint_used": False,
        },
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["is_correct"] is True
    assert data["xp_earned"] == 7  # 10 - 3, though the client said no hint
    assert data["hints_remaining"] == 2  # submitting did not count it twice
