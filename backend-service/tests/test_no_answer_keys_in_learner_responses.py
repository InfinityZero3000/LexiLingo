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
    "grammar_tip", "example_sentence", "hint2_definition", "award",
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
         "options": ["x", "y"], "correct_answer": "x", "explanation": "x is right"},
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
        for needle in ("secret-model", "job-secret", "provenance", "generation_mode", "prompt_version", "verified"):
            assert needle not in body, f"evidence leaked to the learner: {needle}"
