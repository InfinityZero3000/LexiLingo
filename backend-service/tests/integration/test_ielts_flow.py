"""End-to-end: author a paper, sit it, submit, read the result.

The AI grader is patched with autospec — the real one costs a model call per
task, and a bare AsyncMock would happily accept a signature that no longer
exists.
"""

import asyncio
from unittest.mock import AsyncMock, patch
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.ielts import IeltsAttempt, IeltsTest
from app.models.user import User
from app.routes.ielts import SaveAnswersRequest, save_answers


def _full_paper() -> dict:
    return {
        "sections": [
            {
                "skill": "listening",
                "duration_minutes": 30,
                "parts": [
                    {
                        "order": 1,
                        "title": "Part 1",
                        "audio_url": "/media/ielts/l1.mp3",
                        "transcript": "WOMAN: The library closes at six.",
                        "question_groups": [
                            {
                                "question_type": "form_completion",
                                "instructions": "ONE WORD ONLY",
                                "questions": [
                                    {
                                        "key": "L1",
                                        "number": 1,
                                        "prompt": "The ___ closes at six.",
                                        "accepted_answers": ["library"],
                                    },
                                    {
                                        "key": "L2",
                                        "number": 2,
                                        "prompt": "It closes at ___.",
                                        "accepted_answers": ["six", "6"],
                                    },
                                ],
                            }
                        ],
                    }
                ],
            },
            {
                "skill": "reading",
                "duration_minutes": 60,
                "parts": [
                    {
                        "order": 1,
                        "passage_title": "Bees",
                        "passage_text": "Bees pollinate most flowering plants.",
                        "question_groups": [
                            {
                                "question_type": "true_false_notgiven",
                                "questions": [
                                    {
                                        "key": "R1",
                                        "number": 1,
                                        "prompt": "Bees pollinate plants.",
                                        "accepted_answers": ["true"],
                                    }
                                ],
                            }
                        ],
                    }
                ],
            },
            {
                "skill": "writing",
                "duration_minutes": 60,
                "parts": [
                    {
                        "order": 1,
                        "part_key": "writing_task_2",
                        "prompt": "Discuss whether university should be free.",
                        "min_words": 250,
                    }
                ],
            },
            {
                "skill": "speaking",
                "duration_minutes": 14,
                "parts": [
                    {
                        "order": 1,
                        "part_key": "speaking_part_2",
                        "cue_card": "Describe a book you enjoyed.",
                    }
                ],
            },
        ]
    }


@pytest.fixture
async def published_test(db_session: AsyncSession) -> IeltsTest:
    test = IeltsTest(
        title="IELTS Academic Mock 1",
        test_type="academic",
        skill_scope="full",
        content=_full_paper(),
        is_published=True,
    )
    db_session.add(test)
    await db_session.commit()
    await db_session.refresh(test)
    return test


async def test_paper_reaches_the_learner_without_its_answer_key(
    async_client: AsyncClient, auth_headers: dict, published_test: IeltsTest
):
    response = await async_client.get(
        f"/api/v1/ielts/tests/{published_test.id}", headers=auth_headers
    )
    assert response.status_code == 200
    body = response.json()["data"]
    serialized = str(body)
    # The answer key and the listening transcript must not ship to the client.
    assert "accepted_answers" not in serialized
    assert "library" not in serialized
    assert "transcript" not in serialized
    assert body["question_count"] == 3


async def test_start_is_idempotent_and_resumes(
    async_client: AsyncClient, auth_headers: dict, published_test: IeltsTest
):
    first = await async_client.post(
        f"/api/v1/ielts/tests/{published_test.id}/start", json={}, headers=auth_headers
    )
    second = await async_client.post(
        f"/api/v1/ielts/tests/{published_test.id}/start", json={}, headers=auth_headers
    )
    assert first.status_code == second.status_code == 200
    assert first.json()["data"]["attempt_id"] == second.json()["data"]["attempt_id"]


async def test_autosave_merges_rather_than_replaces(
    async_client: AsyncClient, auth_headers: dict, published_test: IeltsTest
):
    start = await async_client.post(
        f"/api/v1/ielts/tests/{published_test.id}/start", json={}, headers=auth_headers
    )
    attempt_id = start.json()["data"]["attempt_id"]

    await async_client.patch(
        f"/api/v1/ielts/attempts/{attempt_id}/answers",
        json={"answers": {"L1": "library"}},
        headers=auth_headers,
    )
    second = await async_client.patch(
        f"/api/v1/ielts/attempts/{attempt_id}/answers",
        json={"answers": {"R1": "true"}},
        headers=auth_headers,
    )
    # A Reading autosave must not wipe the Listening answers already stored.
    assert second.json()["data"]["saved"] == 2


async def test_submit_scores_objective_now_and_queues_ai_grading(
    async_client: AsyncClient, auth_headers: dict, published_test: IeltsTest
):
    start = await async_client.post(
        f"/api/v1/ielts/tests/{published_test.id}/start", json={}, headers=auth_headers
    )
    attempt_id = start.json()["data"]["attempt_id"]

    graded = {
        "criteria": {
            "task_achievement": 6.0,
            "coherence_cohesion": 6.0,
            "lexical_resource": 6.5,
            "grammatical_range": 6.5,
        },
        "band": 6.5,
        "feedback": {"reasoning": "ok", "strengths": [], "improvements": [], "corrections": []},
        "word_count": 260,
        "grader_version": "ielts-grader-v1",
        "model": "test",
    }

    with patch(
        "app.services.ielts_grading_service.grade_ielts_submission",
        new=AsyncMock(return_value=graded),
    ):
        response = await async_client.post(
            f"/api/v1/ielts/attempts/{attempt_id}/submit",
            json={
                "answers": {
                    "L1": "The Library",
                    "L2": "6",
                    "R1": "TRUE",
                    "writing_task_2": "word " * 260,
                    "speaking_part_2": "I read The Alchemist last year.",
                },
                "time_spent_seconds": 3600,
            },
            headers=auth_headers,
        )

    assert response.status_code == 200
    data = response.json()["data"]
    # Case, articles and digit-vs-word variants all score.
    assert data["raw_scores"]["listening"] == {"raw": 2, "total": 2}
    assert data["raw_scores"]["reading"] == {"raw": 1, "total": 1}
    assert data["listening_band"] == 9.0
    assert data["pending_gradings"] == 2


async def test_result_exposes_per_question_review(
    async_client: AsyncClient, auth_headers: dict, published_test: IeltsTest
):
    start = await async_client.post(
        f"/api/v1/ielts/tests/{published_test.id}/start", json={}, headers=auth_headers
    )
    attempt_id = start.json()["data"]["attempt_id"]
    await async_client.post(
        f"/api/v1/ielts/attempts/{attempt_id}/submit",
        json={"answers": {"L1": "library", "L2": "seven", "R1": "false"}},
        headers=auth_headers,
    )

    result = await async_client.get(
        f"/api/v1/ielts/attempts/{attempt_id}/result", headers=auth_headers
    )
    assert result.status_code == 200
    review = result.json()["data"]["review"]
    listening = {item["key"]: item for item in review["listening"]}
    assert listening["L1"]["is_correct"] is True
    assert listening["L2"]["is_correct"] is False
    # Review is the one place the correct answer is meant to be visible.
    assert listening["L2"]["correct_answer"] == ["six", "6"]


async def test_another_learner_cannot_read_the_attempt(
    async_client: AsyncClient,
    auth_headers: dict,
    admin_headers: dict,
    published_test: IeltsTest,
):
    start = await async_client.post(
        f"/api/v1/ielts/tests/{published_test.id}/start", json={}, headers=auth_headers
    )
    attempt_id = start.json()["data"]["attempt_id"]
    response = await async_client.get(
        f"/api/v1/ielts/attempts/{attempt_id}/result", headers=admin_headers
    )
    assert response.status_code == 404


async def test_publish_is_blocked_until_the_paper_is_sittable(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession
):
    draft = IeltsTest(
        title="Broken paper",
        test_type="academic",
        skill_scope="full",
        content={
            "sections": [
                {
                    "skill": "listening",
                    "parts": [
                        {
                            "order": 1,
                            "question_groups": [
                                {"questions": [{"key": "L1", "prompt": "?"}]}
                            ],
                        }
                    ],
                }
            ]
        },
        is_published=False,
    )
    db_session.add(draft)
    await db_session.commit()
    await db_session.refresh(draft)

    response = await async_client.put(
        f"/api/v1/admin/ielts/tests/{draft.id}",
        json={"title": "Broken paper", "is_published": True},
        headers=admin_headers,
    )
    assert response.status_code == 400
    problems = str(response.json())
    assert "answer key" in problems
    assert "audio_url" in problems
    assert "missing" in problems.lower()


async def test_the_answer_key_waits_for_the_submit(
    async_client: AsyncClient, auth_headers: dict, published_test: IeltsTest
):
    start = await async_client.post(
        f"/api/v1/ielts/tests/{published_test.id}/start", json={}, headers=auth_headers
    )
    attempt_id = start.json()["data"]["attempt_id"]
    early = await async_client.get(
        f"/api/v1/ielts/attempts/{attempt_id}/result", headers=auth_headers
    )
    assert early.status_code == 409
    assert "six" not in early.text


async def test_a_second_submit_cannot_replace_the_answers(
    async_client: AsyncClient, auth_headers: dict, published_test: IeltsTest
):
    start = await async_client.post(
        f"/api/v1/ielts/tests/{published_test.id}/start", json={}, headers=auth_headers
    )
    attempt_id = start.json()["data"]["attempt_id"]
    url = f"/api/v1/ielts/attempts/{attempt_id}/submit"
    # Writing stays pending, so the attempt is `submitted` when the retry lands.
    with patch("app.routes.ielts.grade_productive", autospec=True):
        first = await async_client.post(
            url,
            json={"answers": {"L1": "wrong", "L2": "wrong", "R1": "wrong",
                              "writing_task_2": "An essay about cities."}},
            headers=auth_headers,
        )
        retry = await async_client.post(
            url, json={"answers": {"L1": "library", "L2": "six", "R1": "false"}}, headers=auth_headers
        )
    assert first.json()["data"]["status"] == "submitted"
    assert retry.status_code == 200
    assert retry.json()["data"]["listening_band"] == first.json()["data"]["listening_band"]


async def test_a_repeated_submit_of_a_graded_paper_returns_its_result(
    async_client: AsyncClient, auth_headers: dict, published_test: IeltsTest
):
    start = await async_client.post(
        f"/api/v1/ielts/tests/{published_test.id}/start", json={}, headers=auth_headers
    )
    url = f"/api/v1/ielts/attempts/{start.json()['data']['attempt_id']}/submit"
    # No writing or speaking answer: nothing waits for a model, so it is graded at once.
    first = await async_client.post(url, json={"answers": {"L1": "library", "R1": "false"}}, headers=auth_headers)
    retry = await async_client.post(url, json={"answers": {"L2": "six", "R1": "true"}}, headers=auth_headers)

    assert first.json()["data"]["status"] == "graded"
    assert retry.status_code == 200, retry.text
    assert retry.json()["data"] == first.json()["data"]


async def test_two_saves_at_once_keep_both_answers(
    async_client: AsyncClient, auth_headers: dict, published_test: IeltsTest,
    db_engine, db_session: AsyncSession, test_user: User,
):
    start = await async_client.post(
        f"/api/v1/ielts/tests/{published_test.id}/start", json={}, headers=auth_headers
    )
    attempt = await db_session.get(IeltsAttempt, UUID(start.json()["data"]["attempt_id"]))
    maker = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)

    async def save(index: int) -> None:
        async with maker() as session:
            user = await session.get(User, test_user.id)
            await session.get(IeltsAttempt, attempt.id)  # a copy read before the others commit
            await barrier.wait()
            await save_answers(attempt.id, SaveAnswersRequest(answers={f"K{index}": "x"}), session, user)

    barrier = asyncio.Barrier(4)
    await asyncio.gather(*(save(i) for i in range(4)))

    await db_session.refresh(attempt)
    assert sorted(attempt.answers) == ["K0", "K1", "K2", "K3"]
