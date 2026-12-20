"""Shadow grading of written lesson answers: stored, never scored."""

from datetime import datetime
from unittest.mock import patch
from uuid import uuid4

import pytest

from app.clients import ai_service_client
from app.models.progress import QuestionAttempt
from app.services import lesson_productive_grading as svc


class _FakeSession:
    def __init__(self, row):
        self.row = row
        self.committed = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, model, key):
        assert model is QuestionAttempt
        return self.row

    async def commit(self):
        self.committed = True


_REQUEST = svc.build_grading_request(
    exercise={"question": "q", "correct_answer": "a"},
    question_id="q1",
    cefr="B1",
    answer_text="t",
)


def _row() -> QuestionAttempt:
    return QuestionAttempt(
        lesson_attempt_id=uuid4(), question_id="q1", question_type="fill_blank", user_answer="x"
    )


def test_mode_defaults_to_off_and_only_shadow_enables():
    with patch.object(svc.settings, "LESSON_PRODUCTIVE_GRADING_MODE", "off"):
        assert svc.grading_enabled() is False
    with patch.object(svc.settings, "LESSON_PRODUCTIVE_GRADING_MODE", "shadow"):
        assert svc.grading_enabled() is True
    with patch.object(svc.settings, "LESSON_PRODUCTIVE_GRADING_MODE", "on"):
        assert svc.grading_enabled() is False


def test_request_carries_prompt_cefr_and_variants_without_blanks():
    request = svc.build_grading_request(
        exercise={
            "question": "Write about your day.",
            "correct_answer": "I woke up early.",
            "accepted_answers": ["I got up early.", " "],
        },
        question_id="q1",
        cefr="A2",
        answer_text="I woke up at six.",
    )
    assert request["skill"] == "writing"
    assert request["cefr"] == "A2"
    assert request["reference_variants"] == ["I woke up early.", "I got up early."]
    assert request["item_revision"] == "1"


@pytest.mark.asyncio
async def test_grade_is_stored_once():
    row = _row()
    session = _FakeSession(row)
    graded = {"score": 72.0, "abstain": False}
    with patch.object(
        svc, "grade_lesson_submission", autospec=True
    ) as grade, patch.object(svc, "AsyncSessionLocal", return_value=session):
        grade.return_value = graded
        await svc.grade_in_background(uuid4(), _REQUEST)
        assert row.productive_grade == graded
        assert isinstance(row.productive_graded_at, datetime)
        assert session.committed

        row.productive_grade = {"score": 10.0}
        session.committed = False
        await svc.grade_in_background(uuid4(), _REQUEST)
        assert row.productive_grade == {"score": 10.0}
        assert not session.committed


@pytest.mark.asyncio
async def test_unreachable_grader_is_stored_as_abstention_not_a_score():
    row = _row()
    with patch.object(
        svc, "grade_lesson_submission", autospec=True
    ) as grade, patch.object(svc, "AsyncSessionLocal", return_value=_FakeSession(row)):
        grade.return_value = None
        await svc.grade_in_background(uuid4(), _REQUEST)
    assert row.productive_grade["abstain"] is True
    assert row.productive_grade["abstain_reason"] == "grader_unreachable"


def test_client_signature_matches_the_request_builder():
    request = svc.build_grading_request(
        exercise={"question": "q", "correct_answer": "a"},
        question_id="q1",
        cefr="B1",
        answer_text="t",
    )
    import inspect

    inspect.signature(ai_service_client.grade_lesson_submission).bind(**request)


@pytest.mark.asyncio
async def test_spoken_grade_route_is_inert_while_mode_is_off(
    async_client, auth_headers, test_lesson_attempt
):
    response = await async_client.post(
        f"/api/v1/learning/attempts/{test_lesson_attempt.id}/questions/q1/spoken-grade",
        files={"audio": ("a.wav", b"RIFF", "audio/wav")},
        headers=auth_headers,
    )
    assert response.status_code == 202
    assert response.json() == {"accepted": False}
