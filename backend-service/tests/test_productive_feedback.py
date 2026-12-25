"""Feedback mode: what a learner may read about a graded writing or read-aloud answer.

Formative only. No score, pass flag, subscore, reference answer or model name may
reach the learner, and nothing here moves a skill score or a level.
"""

import inspect
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token
from app.models.course import Lesson
from app.models.progress import LessonAttempt, QuestionAttempt
from app.models.rbac import Role
from app.models.user import User
from app.services import lesson_productive_grading as svc
from app.services import proficiency_service
from tests.test_lesson_productive_grading import _FakeSession, _row

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)
FORBIDDEN_KEYS = {
    "score", "pass", "passed", "subscores", "reference_variants", "correct_answer", "model", "grader_version",
    "rubric_version", "confidence", "flags", "abstain", "abstain_reason", "wer", "accepted_answers", "is_correct",
}
WRITING_GRADE = {
    "score": 83.3, "pass": True, "abstain": False, "model": "secret-model", "grader_version": "lesson-grader-v2",
    "rubric_version": "cefr-writing-v1", "confidence": 0.9, "flags": [], "skill": "writing",
    "subscores": {"task_fulfilment": 3, "coherence": 2, "grammar": 1, "vocabulary": 0},
    "evidence": {
        "task_fulfilment": "because it helps me relax", "coherence": "after work because",
        "grammar": "I like cycling", "vocabulary": "cycling after work",
    },
}
READ_GRADE = {
    "score": 92.0, "pass": True, "abstain": False, "model": "tiny.en", "subscores": {"wer": 0.08},
    "skill": "speaking", "heard": "i have twenty one apples", "evidence": {},
}


def _keys(value) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in _keys(v)}
    if isinstance(value, list):
        return {k for v in value for k in _keys(v)}
    return set()


def test_mode_matrix_and_unknown_values_are_off():
    expected = {
        "off": (False, False), "shadow": (True, False), "feedback": (True, True),
        " Feedback ": (True, True), "on": (False, False), "": (False, False), "nonsense": (False, False),
    }
    for mode, (graded, visible) in expected.items():
        with patch.object(svc.settings, "LESSON_PRODUCTIVE_GRADING_MODE", mode):
            assert (svc.grading_enabled(), svc.feedback_visible()) == (graded, visible), mode


def test_unknown_mode_is_logged_once(caplog):
    svc._warned_modes.clear()
    with patch.object(svc.settings, "LESSON_PRODUCTIVE_GRADING_MODE", "bogus"), caplog.at_level("WARNING"):
        svc.grading_mode()
        svc.grading_mode()
    assert sum("bogus" in r.getMessage() for r in caplog.records) == 1


@pytest.mark.parametrize(
    ("subscores", "band"), [(3, "strong"), (2, "partly"), (1, "focus"), (0, "focus")]
)
def test_writing_bands(subscores, band):
    grade = {**WRITING_GRADE, "subscores": dict.fromkeys(svc.WRITING_CRITERIA, subscores)}
    view = svc.feedback_view(grade, NOW, NOW, "writing")
    assert {c["band"] for c in view["criteria"]} == {band}
    assert [c["criterion"] for c in view["criteria"]] == list(svc.WRITING_CRITERIA)


@pytest.mark.parametrize(("score", "band"), [(100, "strong"), (85, "strong"), (84.9, "partly"), (70, "partly"), (69.9, "focus"), (0, "focus")])
def test_read_aloud_bands_follow_the_grader_pass_line(score, band):
    view = svc.feedback_view({**READ_GRADE, "score": score}, NOW, NOW, "read_aloud")
    assert view == {"kind": "read_aloud", "status": "ready", "heard": "i have twenty one apples", "band": band}


def test_ready_views_never_carry_score_material():
    for grade, kind in ((WRITING_GRADE, "writing"), (READ_GRADE, "read_aloud")):
        view = svc.feedback_view(grade, NOW, NOW, kind)
        assert view["status"] == "ready"
        assert not _keys(view) & FORBIDDEN_KEYS
        assert "secret-model" not in str(view) and "83.3" not in str(view)


@pytest.mark.parametrize("reason", sorted(svc.OWN_WORDS_REASONS))
def test_own_words_for_each_listed_abstain(reason):
    grade = {"abstain": True, "abstain_reason": reason, "score": 0, "skill": "writing"}
    assert svc.feedback_view(grade, NOW, NOW, "writing") == {"kind": "writing", "status": "own_words"}


@pytest.mark.parametrize(
    "reason", ["malformed_model_output", "timeout", "grader_unreachable", "grading_error", "invalid_request"]
)
def test_any_other_abstain_is_unavailable(reason):
    grade = {"abstain": True, "abstain_reason": reason, "score": 0}
    assert svc.feedback_view(grade, NOW, NOW, "writing") == {"kind": "writing", "status": "unavailable"}


def test_a_read_aloud_abstain_is_never_own_words():
    grade = {"abstain": True, "abstain_reason": "stuffing", "score": 0}
    assert svc.feedback_view(grade, NOW, NOW, "read_aloud")["status"] == "unavailable"


def test_pending_turns_unavailable_after_120_seconds():
    assert svc.feedback_view(None, NOW - timedelta(seconds=119), NOW, "writing")["status"] == "pending"
    assert svc.feedback_view(None, NOW - timedelta(seconds=120), NOW, "writing")["status"] == "unavailable"


def test_a_shadow_era_grade_without_evidence_has_nothing_to_show():
    old = {k: v for k, v in WRITING_GRADE.items() if k != "evidence"}
    assert svc.feedback_view(old, NOW, NOW, "writing")["status"] == "unavailable"
    assert svc.feedback_view({**READ_GRADE, "heard": None}, NOW, NOW, "read_aloud")["status"] == "unavailable"


def test_scoring_inputs_are_unchanged():
    assert proficiency_service.UNMEASURED_SKILLS == {
        proficiency_service.SkillType.SPEAKING, proficiency_service.SkillType.WRITING
    }
    from app.services import exercise_evidence

    assert "feedback" not in inspect.getsource(exercise_evidence)
    assert "productive_grade" not in Path(exercise_evidence.__file__).read_text()
    assert not re.search(r"feedback_view|feedback_visible", Path(proficiency_service.__file__).read_text())


@pytest.fixture
async def feedback_attempt(db_session: AsyncSession, test_user: User, test_lesson: Lesson):
    test_lesson.content = {"exercises": [
        {"id": "w1", "type": "short_answer", "ui_type": "short_writing_answer", "question": "Write about your day.",
         "correct_answer": "I woke up early."},
        {"id": "w2", "type": "short_answer", "ui_type": "short_writing_answer", "question": "Describe your home.",
         "correct_answer": "I live in a flat."},
        {"id": "r1", "type": "speaking", "ui_type": "speaking_repeat", "question": "I have twenty-one apples.",
         "correct_answer": "I have twenty-one apples."},
        {"id": "m1", "type": "multiple_choice", "ui_type": "multiple_choice", "question": "Pick",
         "options": ["x", "y"], "correct_answer": "x"},
    ]}
    attempt = LessonAttempt(
        user_id=test_user.id, lesson_id=test_lesson.id, started_at=datetime.now(UTC), total_questions=4,
        lives_remaining=3, hints_used=0, passed=False, score=0, xp_earned=0, time_spent_ms=0, correct_answers=0,
    )
    db_session.add(attempt)
    await db_session.flush()

    def answer(question_id, qtype, grade=None, age=0):
        db_session.add(QuestionAttempt(
            lesson_attempt_id=attempt.id, question_id=question_id, question_type=qtype, user_answer="text",
            productive_grade=grade, created_at=datetime.now(UTC) - timedelta(seconds=age),
        ))

    answer("w1", "short_answer", WRITING_GRADE)
    answer("r1", "speaking", READ_GRADE)
    answer("m1", "multiple_choice")
    await db_session.commit()
    return attempt, answer


def _url(attempt) -> str:
    return f"/api/v1/learning/attempts/{attempt.id}/feedback"


@pytest.mark.asyncio
async def test_owner_sees_answered_writing_and_read_aloud_only(async_client, auth_headers, feedback_attempt):
    attempt, _ = feedback_attempt
    with patch.object(svc.settings, "LESSON_PRODUCTIVE_GRADING_MODE", "feedback"):
        response = await async_client.get(_url(attempt), headers=auth_headers)
    assert response.status_code == 200, response.text
    body = response.json()
    items = body["data"]["items"]
    assert {i["question_id"]: i["kind"] for i in items} == {"w1": "writing", "r1": "read_aloud"}
    writing = next(i for i in items if i["question_id"] == "w1")
    assert writing["status"] == "ready"
    assert writing["criteria"][0] == {"criterion": "task_fulfilment", "band": "strong", "quote": "because it helps me relax"}
    assert [c["band"] for c in writing["criteria"]] == ["strong", "partly", "focus", "focus"]
    reading = next(i for i in items if i["question_id"] == "r1")
    assert reading["heard"] == "i have twenty one apples" and reading["band"] == "strong"


@pytest.mark.asyncio
async def test_unanswered_question_has_no_row(async_client, auth_headers, feedback_attempt):
    attempt, _ = feedback_attempt
    with patch.object(svc.settings, "LESSON_PRODUCTIVE_GRADING_MODE", "feedback"):
        items = (await async_client.get(_url(attempt), headers=auth_headers)).json()["data"]["items"]
    assert "w2" not in {i["question_id"] for i in items}


@pytest.mark.asyncio
async def test_no_grade_is_pending_then_unavailable_after_120_seconds(
    async_client, auth_headers, feedback_attempt, db_session
):
    attempt, answer = feedback_attempt
    answer("w2", "short_answer", None, age=30)
    await db_session.commit()
    with patch.object(svc.settings, "LESSON_PRODUCTIVE_GRADING_MODE", "feedback"):
        items = (await async_client.get(_url(attempt), headers=auth_headers)).json()["data"]["items"]
        pending = next(i for i in items if i["question_id"] == "w2")
        assert (pending["kind"], pending["status"], pending["criteria"]) == ("writing", "pending", None)
        await db_session.execute(
            update(QuestionAttempt).where(QuestionAttempt.question_id == "w2")
            .values(created_at=datetime.now(UTC) - timedelta(seconds=121))
        )
        await db_session.commit()
        items = (await async_client.get(_url(attempt), headers=auth_headers)).json()["data"]["items"]
    assert next(i for i in items if i["question_id"] == "w2")["status"] == "unavailable"


@pytest.mark.asyncio
async def test_response_carries_no_score_or_answer_material(async_client, auth_headers, feedback_attempt):
    attempt, _ = feedback_attempt
    with patch.object(svc.settings, "LESSON_PRODUCTIVE_GRADING_MODE", "feedback"):
        response = await async_client.get(_url(attempt), headers=auth_headers)
    body = response.json()
    leaked = _keys(body) & FORBIDDEN_KEYS
    assert not leaked, sorted(leaked)
    for needle in ("secret-model", "83.3", "I woke up early", "lesson-grader"):
        assert needle not in response.text


@pytest.mark.asyncio
async def test_another_learner_gets_404_not_403(async_client, db_session, feedback_attempt):
    attempt, _ = feedback_attempt
    other = User(
        email="other@example.com", username="other", display_name="Other", hashed_password="x",
        is_active=True, is_verified=True, native_language="vi", target_language="en", level="beginner",
    )
    db_session.add(other)
    await db_session.commit()
    headers = {"Authorization": f"Bearer {create_access_token(data={'sub': str(other.id)})}"}
    with patch.object(svc.settings, "LESSON_PRODUCTIVE_GRADING_MODE", "feedback"):
        response = await async_client.get(_url(attempt), headers=headers)
        missing = await async_client.get(f"/api/v1/learning/attempts/{uuid4()}/feedback", headers=headers)
    assert response.status_code == 404 and missing.status_code == 404
    assert response.json()["error"]["message"] == missing.json()["error"]["message"]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["off", "shadow", "on"])
async def test_outside_feedback_mode_the_route_is_disabled(async_client, auth_headers, feedback_attempt, mode):
    attempt, _ = feedback_attempt
    with patch.object(svc.settings, "LESSON_PRODUCTIVE_GRADING_MODE", mode):
        response = await async_client.get(_url(attempt), headers=auth_headers)
    assert response.status_code == 404
    assert response.json()["error"]["details"] == {"reason": "feedback_disabled"}


@pytest.mark.asyncio
async def test_route_needs_a_login(async_client, feedback_attempt):
    attempt, _ = feedback_attempt
    with patch.object(svc.settings, "LESSON_PRODUCTIVE_GRADING_MODE", "feedback"):
        assert (await async_client.get(_url(attempt))).status_code in (401, 403)


def _patched(session, grade_result):
    return (
        patch.object(svc, "grade_lesson_submission", autospec=True, return_value=grade_result),
        patch.object(svc, "AsyncSessionLocal", return_value=session),
        patch.object(svc, "daily_cap_reached", autospec=True, return_value=False),
        patch.object(svc, "record_grade", autospec=True),
        patch.object(svc, "record_skip", autospec=True),
        patch.object(svc, "_is_test_account", autospec=True, return_value=True),
    )


_REQUEST = svc.build_grading_request(
    exercise={"question": "q", "correct_answer": "a"}, question_id="q1", cefr="B1", answer_text="t"
)


@pytest.mark.asyncio
async def test_feedback_mode_grades_a_test_account_but_leaves_the_rollup_alone():
    row = _row()
    grader, sessions, cap, record, skip, test_account = _patched(_FakeSession(row), {"score": 80.0})
    with grader as grader_mock, sessions, cap, record as record_mock, skip as skip_mock, test_account, patch.object(
        svc.settings, "LESSON_PRODUCTIVE_GRADING_MODE", "feedback"
    ):
        await svc.grade_in_background(uuid4(), _REQUEST, uuid4())
    grader_mock.assert_awaited_once()
    assert row.productive_grade["score"] == 80.0
    record_mock.assert_not_awaited()
    skip_mock.assert_not_awaited()


@pytest.mark.asyncio
async def test_feedback_mode_test_account_skips_leave_the_rollup_alone_too():
    row = _row()
    grader, sessions, cap, record, skip, test_account = _patched(_FakeSession(row), {"score": 80.0})
    with grader as grader_mock, sessions, patch.object(
        svc, "daily_cap_reached", autospec=True, return_value=True
    ), record as record_mock, skip as skip_mock, test_account, patch.object(
        svc.settings, "LESSON_PRODUCTIVE_GRADING_MODE", "feedback"
    ):
        await svc.grade_in_background(uuid4(), _REQUEST, uuid4())
        await svc.grade_in_background(uuid4(), {**_REQUEST, "cefr": "Mixed"}, uuid4())
    grader_mock.assert_not_awaited()
    record_mock.assert_not_awaited()
    skip_mock.assert_not_awaited()


@pytest.mark.asyncio
async def test_shadow_mode_still_never_grades_a_test_account():
    row = _row()
    grader, sessions, cap, record, skip, test_account = _patched(_FakeSession(row), {"score": 80.0})
    with grader as grader_mock, sessions, cap, record as record_mock, skip, test_account, patch.object(
        svc.settings, "LESSON_PRODUCTIVE_GRADING_MODE", "shadow"
    ):
        await svc.grade_in_background(uuid4(), _REQUEST, uuid4())
    grader_mock.assert_not_awaited()
    record_mock.assert_not_awaited()
    assert row.productive_grade is None


@pytest.mark.asyncio
async def test_a_real_learner_is_counted_in_feedback_mode():
    row = _row()
    grader, sessions, cap, record, skip, test_account = _patched(_FakeSession(row), {"score": 80.0})
    with grader, sessions, cap, record as record_mock, skip, patch.object(
        svc, "_is_test_account", autospec=True, return_value=False
    ), patch.object(svc.settings, "LESSON_PRODUCTIVE_GRADING_MODE", "feedback"):
        await svc.grade_in_background(uuid4(), _REQUEST, uuid4())
    record_mock.assert_awaited_once()


@pytest.mark.asyncio
async def test_test_role_account_is_recognised_in_the_database(db_session: AsyncSession, test_user: User):
    assert await svc._is_test_account(db_session, test_user.id) is False
    role = Role(name="Test", slug="test", level=99, description="test role", is_system=True, is_active=True)
    db_session.add(role)
    await db_session.flush()
    test_user.role_id = role.id
    await db_session.commit()
    assert await svc._is_test_account(db_session, test_user.id) is True
