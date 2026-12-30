"""Guard: what a learner fetches before answering carries no answer key.

DevTools showed every lesson answer (2026-12-02); the same shape was then
found in games, News/Book quizzes and placement. Add a learner route here
when it serves something to be answered.
"""

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.course import Lesson

ANSWER_KEYS = {
    "correct_answer", "is_correct", "correct_index", "correct", "answer", "answers",
    "accepted_answers", "explanation", "pairs", "expected_items", "match_text",
    "grammar_tip", "example_sentence", "hint2_definition", "award", "concept_id",
}


def _keys(value) -> set[str]:
    """Keys that carry something: a schema field left null or blank leaks nothing."""
    if isinstance(value, dict):
        filled = {k for k, v in value.items() if v not in (None, "", [], {})}
        return filled | {k for v in value.values() for k in _keys(v)}
    if isinstance(value, list):
        return {k for v in value for k in _keys(v)}
    return set()


def _assert_clean(body, allowed: set[str] = frozenset()) -> None:
    leaked = (_keys(body) & ANSWER_KEYS) - allowed
    assert not leaked, f"answer material in a pre-answer response: {sorted(leaked)}"


@pytest.mark.asyncio
@pytest.mark.parametrize("path", [
    "/api/v1/games/word-scramble?protocol=2&count=3",
    "/api/v1/games/matching?protocol=2&count=4",
    "/api/v1/games/spelling-bee?protocol=2&count=3",
    "/api/v1/games/hangman?protocol=2",
    "/api/v1/games/fill-blank?protocol=2&count=3",
    "/api/v1/games/grammar-quiz?protocol=2&count=3",
    "/api/v1/proficiency/placement-test",
    "/api/v1/news/a1/quiz?title=Solar%20school&content=Panels%20cut%20costs.",
    "/api/v1/books/gutenberg-11/quiz?chapter=1&chapter_text=Alice%20ran.",
])
async def test_pre_answer_payloads_are_clean(async_client: AsyncClient, auth_headers, path):
    resp = await async_client.get(path, headers=auth_headers)
    assert resp.status_code == 200, resp.text
    _assert_clean(resp.json())


@pytest.mark.asyncio
async def test_lesson_content_and_context_are_clean(
    async_client: AsyncClient, auth_headers, db_session: AsyncSession, test_lesson: Lesson
):
    test_lesson.content = {"exercises": [
        {"id": "a", "type": "multiple_choice", "ui_type": "multiple_choice", "question": "Q",
         "options": ["x", "y"], "correct_answer": "x", "explanation": "x is right",
         "concept_id": "vocab:concept-secret", "hint": "hint-secret", "some_new_key": "unknown-secret"},
        {"id": "b", "type": "fill_blank", "ui_type": "dictation", "question": "Type what you hear",
         "correct_answer": "heard-secret", "concept_id": "vocab:concept-secret", "hint": "hint-secret"},
        {"id": "c", "type": "translate", "ui_type": "speaking_repeat", "question": "Repeat",
         "hint": "hint-secret", "some_new_key": "unknown-secret"},
    ], "generated_by": "cefr-content-agent", "generation_mode": "llm", "model": "secret-model",
        "prompt_version": "p9", "source_job_id": "job-secret", "generated_at": "2026-01-01",
        "verification": {"status": "verified", "exercises": {"a": "verified"}},
        "provenance": {"origin": "ai_agent", "model": "secret-model"}}
    await db_session.commit()
    content = await async_client.get(
        f"/api/v1/learning/lessons/{test_lesson.id}/content", headers=auth_headers)
    # The schema keeps `correct_answer`/`explanation` for installed apps, blank.
    _assert_clean(content.json())
    context = await async_client.get(
        f"/api/v1/learning/lessons/{test_lesson.id}/context", headers=auth_headers)
    _assert_clean(context.json())
    for body in (content.text, context.text):
        for needle in ("concept-secret", "hint-secret", "unknown-secret", "heard-secret", "secret-model", "job-secret", "provenance", "generation_mode", "prompt_version", "verified"):
            assert needle not in body, f"evidence leaked to the learner: {needle}"
    # Both routes serve the same questions; the app offers a hint from `hint_kind`.
    served = content.json()["data"]["exercises"]
    in_context = context.json()["data"]["content"]["exercises"]
    assert [(ex["id"], ex["question"]) for ex in in_context] == [(ex["id"], ex["question"]) for ex in served]
    assert sorted(in_context[0]["options"]) == ["x", "y"]
    assert all(ex["hint_kind"] == "text" for ex in served)
    assert all(ex["hint"] is None for ex in served)


@pytest.mark.asyncio
async def test_productive_feedback_route_is_clean_with_a_filled_grade(
    async_client: AsyncClient, auth_headers, db_session: AsyncSession, test_user, test_lesson: Lesson
):
    from datetime import UTC, datetime
    from unittest.mock import patch

    from app.models.progress import LessonAttempt, QuestionAttempt
    from app.services import lesson_productive_grading as grading

    test_lesson.content = {"exercises": [
        {"id": "w1", "type": "short_answer", "ui_type": "short_writing_answer", "question": "Write about your day.",
         "correct_answer": "I woke up early.", "accepted_answers": ["I got up early."]},
    ]}
    attempt = LessonAttempt(
        user_id=test_user.id, lesson_id=test_lesson.id, started_at=datetime.now(UTC), total_questions=1,
        lives_remaining=3, hints_used=0, passed=False, score=0, xp_earned=0, time_spent_ms=0, correct_answers=0,
    )
    db_session.add(attempt)
    await db_session.flush()
    db_session.add(QuestionAttempt(
        lesson_attempt_id=attempt.id, question_id="w1", question_type="short_answer", user_answer="I like cycling.",
        productive_grade={
            "score": 75.0, "pass": True, "model": "secret-model", "grader_version": "lesson-grader-v2",
            "reference_variants": ["I woke up early."], "skill": "writing",
            "subscores": {"task_fulfilment": 3, "coherence": 2, "grammar": 2, "vocabulary": 2},
            "evidence": {"task_fulfilment": "I like cycling", "coherence": "I like cycling",
                         "grammar": "I like cycling", "vocabulary": "I like cycling"},
        },
    ))
    await db_session.commit()
    with patch.object(grading.settings, "LESSON_PRODUCTIVE_GRADING_MODE", "feedback"):
        resp = await async_client.get(
            f"/api/v1/learning/attempts/{attempt.id}/feedback", headers=auth_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"]["items"][0]["status"] == "ready"
    _assert_clean(resp.json())
    for needle in ("secret-model", "lesson-grader", "75.0", "subscores", "reference_variants", "woke up early"):
        assert needle not in resp.text, f"grading material leaked to the learner: {needle}"


@pytest.mark.asyncio
async def test_level_exam_start_resume_and_open_result_are_clean(
    async_client: AsyncClient, auth_headers, db_session: AsyncSession, test_user
):
    from app.models.content import QuestionItem
    from app.services import level_exam_service as exam

    test_user.level = test_user.certified_level = "A1"
    for i in range(exam.MIN_SECTION_POOL):
        db_session.add(QuestionItem(
            prompt=f"A2 question {i}", question_type="mcq", options=["right", "wrong one", "wrong two"],
            answer={"correct": "right"}, explanation=f"why {i}", difficulty_level="A2", is_active=True,
        ))
    await db_session.commit()

    start = await async_client.post("/api/v1/proficiency/level-exam/start", headers=auth_headers)
    assert start.status_code == 200, start.text
    resume = await async_client.post("/api/v1/proficiency/level-exam/start", headers=auth_headers)
    assert resume.json()["attempt_id"] == start.json()["attempt_id"]
    result = await async_client.get(
        f"/api/v1/proficiency/level-exam/{start.json()['attempt_id']}/result", headers=auth_headers)
    assert result.status_code == 409
    for resp in (start, resume, result):
        _assert_clean(resp.json())
        assert "why " not in resp.text
