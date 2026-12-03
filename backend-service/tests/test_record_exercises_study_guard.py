"""Client-reported results cannot write the learning-eval study's concepts."""

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.learner_state import LearnerConceptState


def _result(concept_id: str) -> dict:
    return {
        "exercise_type": "grammar_choice", "skill": "reading", "difficulty_level": "B1",
        "is_correct": True, "score": 100.0, "time_spent_seconds": 10, "concept_id": concept_id,
    }


@pytest.mark.asyncio
async def test_eval_concepts_are_dropped_but_others_kept(
    async_client: AsyncClient, auth_headers: dict, db_session: AsyncSession
):
    resp = await async_client.post(
        "/api/v1/proficiency/record-exercises",
        json=[_result("eval:grammar.past_simple"), _result("grammar:present_simple")],
        headers=auth_headers,
    )
    assert resp.status_code == 200, resp.text
    ids = set((await db_session.execute(select(LearnerConceptState.concept_id))).scalars())
    assert not any(i.startswith("eval:") for i in ids)
    assert "grammar:present_simple" in ids


@pytest.mark.asyncio
async def test_client_graded_quiz_results_are_dropped(
    async_client: AsyncClient, auth_headers: dict
):
    # The server grades News/Book quizzes now; an old app's verdicts are not evidence.
    quiz = {**_result("grammar:x"), "exercise_type": "news_quiz", "concept_id": None}
    resp = await async_client.post(
        "/api/v1/proficiency/record-exercises", json=[quiz], headers=auth_headers
    )
    assert resp.status_code == 200
    assert resp.json()["exercises_recorded"] == 0
