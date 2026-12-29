"""A wrong lesson answer the server could grade goes into the mistake notebook."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.models.mistake import MistakeNotebookEntry
from app.models.progress import QuestionAttempt
from app.services.retention_service import RESUME_ATTEMPT_WITHIN

ONE = "00000000-0000-0000-0000-000000000001"
TWO = "00000000-0000-0000-0000-000000000002"


async def _answer(client, headers, attempt, question_id, answer):
    response = await client.post(
        f"/api/v1/learning/attempts/{attempt}/answer",
        json={"question_id": question_id, "question_type": "multiple_choice", "user_answer": answer,
              "time_spent_ms": 4000},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def test_only_wrong_answers_are_noted_and_a_replay_adds_nothing(
    async_client, auth_headers, db_session, test_lesson_attempt, test_lesson
):
    attempt = test_lesson_attempt.id
    assert (await _answer(async_client, auth_headers, attempt, ONE, "Grammar fundamentals"))["is_correct"]
    for _ in range(2):
        assert not (await _answer(async_client, auth_headers, attempt, TWO, "is"))["is_correct"]
    [entry] = (await db_session.scalars(select(MistakeNotebookEntry))).all()
    assert (entry.source_type, entry.source_title, entry.attempt_count) == ("lesson", "Test Lesson 1", 1)
    assert (entry.question, entry.selected_answer, entry.correct_answer) == ("Complete: I ___ learning.", "is", "am")

    listed = await async_client.get("/api/v1/mistakes", headers=auth_headers)
    assert [m["source_type"] for m in listed.json()["data"]] == ["lesson"]


async def test_missing_it_in_a_later_attempt_reopens_the_same_entry(
    async_client, auth_headers, db_session, test_lesson
):
    for _ in range(2):
        start = await async_client.post(f"/api/v1/learning/lessons/{test_lesson.id}/start", headers=auth_headers)
        attempt = start.json()["data"]["attempt_id"]
        await _answer(async_client, auth_headers, attempt, TWO, "is")
        await _answer(async_client, auth_headers, attempt, ONE, "Grammar fundamentals")
        done = await async_client.post(f"/api/v1/learning/attempts/{attempt}/complete", headers=auth_headers)
        assert done.status_code == 200, done.text
    [entry] = (await db_session.scalars(select(MistakeNotebookEntry))).all()
    assert entry.attempt_count == 2


async def test_an_answer_we_cannot_grade_is_never_a_mistake(
    async_client, auth_headers, db_session, test_lesson_attempt, test_lesson
):
    exercises = [
        {"id": ONE, "type": "fill_blank", "ui_type": "short_writing_answer", "question": "Describe your day.",
         "correct_answer": "I go to work."},
        {"id": TWO, "type": "speaking", "ui_type": "speaking_repeat", "question": "Say it.",
         "correct_answer": "The harbor is quiet."},
    ]
    test_lesson.content = {"exercises": exercises}
    await db_session.commit()
    for question in (ONE, TWO):
        assert not (await _answer(async_client, auth_headers, test_lesson_attempt.id, question, "x"))["is_correct"]
    assert (await db_session.scalars(select(MistakeNotebookEntry))).all() == []


async def test_the_gap_token_is_shown_as_a_gap(async_client, auth_headers, db_session, test_lesson_attempt, test_lesson):
    test_lesson.content = {"exercises": [
        {"id": ONE, "type": "fill_blank", "ui_type": "fill_blank", "question": "She {blank} here.",
         "options": ["work", "works"], "correct_answer": "works"},
    ]}
    await db_session.commit()
    await _answer(async_client, auth_headers, test_lesson_attempt.id, ONE, "work")
    assert await db_session.scalar(select(MistakeNotebookEntry.question)) == "She ____ here."


async def test_a_notebook_failure_does_not_lose_the_answer(
    async_client, auth_headers, db_session, test_lesson_attempt, monkeypatch
):
    async def broken(*_args, **_kwargs):
        raise RuntimeError("notebook down")

    monkeypatch.setattr("app.routes.learning.upsert_mistake", broken)
    assert not (await _answer(async_client, auth_headers, test_lesson_attempt.id, TWO, "is"))["is_correct"]
    assert await db_session.scalar(select(QuestionAttempt.is_correct)) is False


async def test_an_attempt_past_its_resume_window_takes_no_more_answers(
    async_client, auth_headers, db_session, test_lesson_attempt
):
    """Its earlier answers may be pruned, so an answer now could be a second one to the same question."""
    test_lesson_attempt.started_at = datetime.now(UTC) - RESUME_ATTEMPT_WITHIN - timedelta(days=1, hours=1)
    await db_session.commit()
    response = await async_client.post(
        f"/api/v1/learning/attempts/{test_lesson_attempt.id}/answer",
        json={"question_id": ONE, "question_type": "multiple_choice", "user_answer": "x", "time_spent_ms": 4000},
        headers=auth_headers,
    )
    assert response.status_code == 400 and "expired" in response.text
    hint = await async_client.post(
        f"/api/v1/learning/attempts/{test_lesson_attempt.id}/hint", json={"question_id": ONE}, headers=auth_headers
    )
    assert hint.status_code == 400 and "expired" in hint.text
