"""Blind labelling of shadow writing grades: what a rater sees, ratings, cascades, retention, permissions, report."""

import random
import uuid
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.core.config import settings
from app.core.permissions import PERMISSION_CATALOG
from app.core.security import create_access_token
from app.models.course import Course, Lesson, Unit
from app.models.productive_label import ProductiveLabel, ProductiveLabelItem
from app.models.progress import LessonAttempt, QuestionAttempt
from app.models.rbac import Permission, Role, RolePermission
from app.models.user import User
from app.services import productive_grade_stats as stats
from app.services import productive_labels
from app.services.productive_grade_eval import split_for_user

BASE = f"{settings.API_V1_PREFIX}/admin/productive-labels"
NOW = datetime(2026, 12, 24, 10, 0, tzinfo=UTC)
HEX = "$2b$12$LQv3c1yqBWVHxkd0LHAkCOYz6TtxMQJqhN8/LewY5GyYzS6NzE3Fu"
GOOD = {"task_fulfilment": 2, "coherence": 2, "grammar": 3, "vocabulary": 1}
SECRETS = ("subscores", "abstain", "score", "grader_version", "rubric_version", "user_id", "model", "stratum")


def _grade(score=40.0, **extra):
    return {
        "score": score, "pass": score >= 70, "skill": "writing", "grader_version": "lesson-grader-v2",
        "rubric_version": "cefr-writing-v1", "subscores": {"task_fulfilment": 1, "coherence": 1, "grammar": 1, "vocabulary": 1},
        "model": "secret-model", **extra,
    }


def _headers(user: User) -> dict:
    return {"Authorization": f"Bearer {create_access_token(data={'sub': str(user.id), 'amr': 'google'})}"}


async def _user(db, email, role_id=None):
    user = User(
        email=email, username=email.split("@")[0], hashed_password=HEX, display_name=email, is_active=True,
        is_verified=True, native_language="vi", target_language="en", level="beginner", role_id=role_id,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


@pytest.fixture
async def writing_lesson(db_session):
    course = Course(title="Writing B1", description="d", language="en", level="B1", is_published=True, total_xp=10, estimated_duration=5)
    db_session.add(course)
    await db_session.flush()
    unit = Unit(course_id=course.id, title="U", description="d", order_index=0, background_color="#fff")
    db_session.add(unit)
    await db_session.flush()
    lesson = Lesson(
        course_id=course.id, unit_id=unit.id, title="L", description="d", order_index=0, lesson_type="writing", xp_reward=1,
        pass_threshold=70,
        content={"exercises": [{"id": "ex-1", "type": "short_writing_answer", "question": "Describe your weekend.", "correct_answer": "x"}]},
    )
    db_session.add(lesson)
    await db_session.commit()
    return lesson


async def _answer(db, user, lesson, grade, text="I went to the park with my friends.", graded_at=NOW):
    attempt = LessonAttempt(
        user_id=user.id, lesson_id=lesson.id, started_at=graded_at, finished_at=graded_at, total_questions=1,
        lives_remaining=3, hints_used=0, passed=False, score=0, xp_earned=0,
    )
    db.add(attempt)
    await db.flush()
    qa = QuestionAttempt(
        lesson_attempt_id=attempt.id, question_id="ex-1", question_type="short_writing_answer",
        user_answer=text, productive_grade=grade, productive_graded_at=graded_at,
    )
    db.add(qa)
    await db.commit()
    return qa


@pytest.fixture
async def learner(db_session):
    return await _user(db_session, "learner@example.com")


@pytest.fixture
async def second_rater(db_session, admin_user):
    return await _user(db_session, "rater2@example.com", role_id=admin_user.role_id)


async def _next(client, headers):
    response = await client.get(f"{BASE}/next", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["data"]["item"]


async def _rate(client, headers, qa_id, **body):
    return await client.post(f"{BASE}/{qa_id}/ratings", headers=headers, json=body or GOOD)


# -- what a rater sees ----------------------------------------------------------------

async def test_next_returns_only_the_prompt_the_answer_and_the_level(async_client, admin_headers, db_session, writing_lesson, learner):
    qa = await _answer(db_session, learner, writing_lesson, _grade(55.0))
    item = await _next(async_client, admin_headers)
    assert item == {
        "question_attempt_id": str(qa.id), "cefr": "B1", "prompt": "Describe your weekend.",
        "answer": "I went to the park with my friends.",
    }
    raw = (await async_client.get(f"{BASE}/next", headers=admin_headers)).text
    assert not any(secret in raw for secret in (*SECRETS, str(learner.id), learner.email, "secret-model"))


async def test_rating_does_not_reveal_the_model_grade_or_other_labels(async_client, admin_headers, second_rater, db_session, writing_lesson, learner):
    qa = await _answer(db_session, learner, writing_lesson, _grade(55.0))
    await _rate(async_client, _headers(second_rater), qa.id, **GOOD)
    response = await _rate(async_client, admin_headers, qa.id, **{**GOOD, "grammar": 0})
    assert response.status_code == 201 and response.json() == {"success": True, "data": {"saved": True}}
    assert "55" not in response.text and "secret-model" not in response.text


async def test_next_is_random_not_ordered_by_score_serves_passes_and_never_abstains(db_session, admin_user, writing_lesson, learner):
    scores = [5.0, 15.0, 25.0, 35.0, 45.0, 55.0, 65.0, 72.0, 80.0, 88.0, 94.0, 99.0]
    by_text = {}
    for i, score in enumerate(scores):
        await _answer(db_session, learner, writing_lesson, _grade(score), text=f"answer {score}", graded_at=NOW - timedelta(minutes=i))
        by_text[f"answer {score}"] = score
    await _answer(db_session, learner, writing_lesson, {"abstain": True, "abstain_reason": "stuffing", "skill": "writing"}, text="abstain answer")
    await _answer(db_session, learner, writing_lesson, _grade(10.0, skill="speaking"), text="spoken")

    async def drain(seed: int) -> list[float]:
        rng, skip, seen = random.Random(seed), [], []
        while (item := await productive_labels.next_for_rater(db_session, admin_user.id, skip, rng)) is not None:
            skip.append(uuid.UUID(item["question_attempt_id"]))
            seen.append(by_text[item["answer"]])
        return seen

    first, second = await drain(1), await drain(2)
    assert sorted(first) == sorted(scores) == sorted(second)
    assert first != sorted(first) and first != sorted(first, reverse=True) and first != second
    assert any(score >= 70 for score in first[:6]) or any(score >= 70 for score in second[:6])


async def test_a_half_rated_answer_is_preferred_so_two_raters_overlap(db_session, async_client, admin_headers, admin_user, second_rater, writing_lesson, learner):
    ids = [(await _answer(db_session, learner, writing_lesson, _grade(10.0 + i), text=f"a{i}", graded_at=NOW - timedelta(minutes=i))).id for i in range(6)]
    assert (await _rate(async_client, _headers(second_rater), ids[3])).status_code == 201
    for seed in range(10):
        item = await productive_labels.next_for_rater(db_session, admin_user.id, rng=random.Random(seed))
        assert item["question_attempt_id"] == str(ids[3])
    assert (await _rate(async_client, admin_headers, ids[3])).status_code == 201
    other = await productive_labels.next_for_rater(db_session, admin_user.id, rng=random.Random(0))
    assert other["question_attempt_id"] != str(ids[3])


async def test_abstained_answers_are_neither_served_nor_ratable(async_client, admin_headers, db_session, writing_lesson, learner):
    abstained = await _answer(db_session, learner, writing_lesson, {"abstain": True, "abstain_reason": "stuffing", "skill": "writing"})
    assert await _next(async_client, admin_headers) is None
    assert (await _rate(async_client, admin_headers, abstained.id)).status_code == 404


async def test_skip_passes_over_an_answer_without_storing_anything(async_client, admin_headers, db_session, writing_lesson, learner):
    ids = {str((await _answer(db_session, learner, writing_lesson, _grade(10.0 + i), text=f"a{i}", graded_at=NOW - timedelta(hours=i))).id) for i in range(2)}
    first = (await _next(async_client, admin_headers))["question_attempt_id"]
    response = await async_client.get(f"{BASE}/next", params={"skip": [first]}, headers=admin_headers)
    second = response.json()["data"]["item"]["question_attempt_id"]
    assert {first, second} == ids
    both = await async_client.get(f"{BASE}/next", params={"skip": [first, second]}, headers=admin_headers)
    assert both.json()["data"]["item"] is None
    assert await db_session.scalar(select(func.count()).select_from(ProductiveLabelItem)) == 0


async def test_next_excludes_test_role_seed_accounts_and_the_raters_own_answers(async_client, admin_headers, admin_user, db_session, writing_lesson, learner):
    test_role = Role(name="Test", slug="test", level=0, description="t", is_system=True, is_active=True)
    db_session.add(test_role)
    await db_session.commit()
    tester = await _user(db_session, "tester@example.com", role_id=test_role.id)
    seed = await _user(db_session, "seed@lexilingo.test")
    seed_dev = await _user(db_session, "demo@lexilingo.dev")
    for user in (tester, seed, seed_dev, admin_user):
        await _answer(db_session, user, writing_lesson, _grade(1.0), text=f"not for rating {user.email}")
    assert await _next(async_client, admin_headers) is None
    real = await _answer(db_session, learner, writing_lesson, _grade(99.0), text="real learner")
    assert (await _next(async_client, admin_headers))["question_attempt_id"] == str(real.id)
    for user in (tester, seed, seed_dev, admin_user):
        row = await db_session.scalar(
            select(QuestionAttempt.id).join(LessonAttempt, LessonAttempt.id == QuestionAttempt.lesson_attempt_id).where(LessonAttempt.user_id == user.id)
        )
        assert (await _rate(async_client, admin_headers, row)).status_code == 404


async def test_a_pruned_or_ungraded_or_empty_answer_is_not_offered(async_client, admin_headers, db_session, writing_lesson, learner):
    await _answer(db_session, learner, writing_lesson, None, text="never graded")
    await _answer(db_session, learner, writing_lesson, _grade(10.0), text="")
    assert await _next(async_client, admin_headers) is None


# -- ratings --------------------------------------------------------------------------

async def test_one_rating_snapshots_the_item_and_the_same_rater_cannot_rate_twice(async_client, admin_headers, db_session, writing_lesson, learner):
    qa = await _answer(db_session, learner, writing_lesson, _grade(55.0))
    assert (await _rate(async_client, admin_headers, qa.id)).status_code == 201
    item = await db_session.scalar(select(ProductiveLabelItem))
    assert (item.cefr, item.prompt, item.answer_text, item.grade["score"], item.user_id) == (
        "B1", "Describe your weekend.", "I went to the park with my friends.", 55.0, learner.id,
    )
    assert item.split == split_for_user(learner.id)
    again = await _rate(async_client, admin_headers, qa.id, **{**GOOD, "coherence": 0})
    assert again.status_code == 409 and again.json()["error"]["details"]["reason"] == "already_rated"
    label = await db_session.scalar(select(ProductiveLabel))
    assert label.coherence == 2
    assert await _next(async_client, admin_headers) is None


async def test_another_rater_can_rate_the_same_item_and_a_third_is_not_offered_it(async_client, admin_headers, admin_user, second_rater, db_session, writing_lesson, learner, super_admin_headers):
    qa = await _answer(db_session, learner, writing_lesson, _grade(55.0))
    assert (await _rate(async_client, admin_headers, qa.id)).status_code == 201
    other = _headers(second_rater)
    assert (await _next(async_client, other))["question_attempt_id"] == str(qa.id)
    assert (await _rate(async_client, other, qa.id, **{**GOOD, "vocabulary": 3})).status_code == 201
    assert await db_session.scalar(select(func.count()).select_from(ProductiveLabelItem)) == 1
    assert await db_session.scalar(select(func.count()).select_from(ProductiveLabel)) == 2
    assert await _next(async_client, super_admin_headers) is None
    full = await _rate(async_client, super_admin_headers, qa.id)
    assert full.status_code == 409 and full.json()["error"]["details"]["reason"] == "item_full"
    assert await db_session.scalar(select(func.count()).select_from(ProductiveLabel)) == 2


@pytest.mark.parametrize(
    "body",
    [
        {"task_fulfilment": 4, "coherence": 1, "grammar": 1, "vocabulary": 1},
        {"task_fulfilment": -1, "coherence": 1, "grammar": 1, "vocabulary": 1},
        {"task_fulfilment": 1, "coherence": 1, "grammar": 1},
        {"unratable": True, "grammar": 2},
        {"unratable": False},
        {**GOOD, "note": "x" * 1001},
    ],
)
async def test_malformed_ratings_are_refused(async_client, admin_headers, db_session, writing_lesson, learner, body):
    qa = await _answer(db_session, learner, writing_lesson, _grade(55.0))
    assert (await _rate(async_client, admin_headers, qa.id, **body)).status_code == 422
    assert await db_session.scalar(select(func.count()).select_from(ProductiveLabelItem)) == 0


async def test_unratable_keeps_the_note_and_is_left_out_of_the_agreement(async_client, admin_headers, db_session, writing_lesson, learner):
    qa = await _answer(db_session, learner, writing_lesson, _grade(55.0))
    assert (await _rate(async_client, admin_headers, qa.id, unratable=True, note=" off topic ")).status_code == 201
    label = await db_session.scalar(select(ProductiveLabel))
    assert (label.unratable, label.note, label.grammar) == (True, "off topic", None)
    report = (await async_client.get(f"{BASE}/report", headers=admin_headers)).json()["data"]
    assert report["counts"]["unratable"] == 1 and report["agreement"] is None


async def test_unknown_attempt_is_a_404(async_client, admin_headers):
    response = await _rate(async_client, admin_headers, uuid4())
    assert response.status_code == 404 and response.json()["error"]["details"]["reason"] == "not_available"


# -- cascades and retention -----------------------------------------------------------

async def test_deleting_the_learner_removes_their_items_and_labels(async_client, admin_headers, db_session, writing_lesson, learner):
    qa = await _answer(db_session, learner, writing_lesson, _grade(55.0))
    await _rate(async_client, admin_headers, qa.id)
    await db_session.delete(learner)
    await db_session.commit()
    assert await db_session.scalar(select(func.count()).select_from(ProductiveLabelItem)) == 0
    assert await db_session.scalar(select(func.count()).select_from(ProductiveLabel)) == 0


async def test_deleting_the_rater_keeps_the_label_and_deleting_the_attempt_keeps_the_item(async_client, admin_headers, admin_user, second_rater, db_session, writing_lesson, learner):
    qa = await _answer(db_session, learner, writing_lesson, _grade(55.0))
    await _rate(async_client, admin_headers, qa.id)
    await db_session.delete(await db_session.get(QuestionAttempt, qa.id))
    await db_session.delete(admin_user)
    await db_session.commit()
    item = await db_session.scalar(select(ProductiveLabelItem))
    label = await db_session.scalar(select(ProductiveLabel))
    assert item.question_attempt_id is None and item.answer_text and label.rater_id is None


async def test_prune_clears_answer_text_180_days_after_the_answer_not_after_the_rating(db_session, writing_lesson, learner):
    def item(answered_days_ago: int, rated_days_ago: int = 1) -> ProductiveLabelItem:
        return ProductiveLabelItem(
            user_id=learner.id, split="holdout", cefr="B1", prompt="p", answer_text=f"text {answered_days_ago}",
            answered_at=NOW - timedelta(days=answered_days_ago), grade=_grade(30.0), created_at=NOW - timedelta(days=rated_days_ago),
        )

    old, edge, fresh, rated_long_ago = item(200), item(181), item(10), item(10, rated_days_ago=400)
    db_session.add_all([old, edge, fresh, rated_long_ago])
    await db_session.commit()
    db_session.add(ProductiveLabel(item_id=old.id, rater_id=None, **GOOD))
    await db_session.commit()
    await stats.prune_raw_grades(db_session, NOW)
    for row in (old, edge, fresh, rated_long_ago):
        await db_session.refresh(row)
    assert (old.answer_text, edge.answer_text) == (None, None)
    assert (fresh.answer_text, rated_long_ago.answer_text) == ("text 10", "text 10")
    assert old.grade["score"] == 30.0 and old.prompt == "p"
    assert await db_session.scalar(select(func.count()).select_from(ProductiveLabel)) == 1
    assert await stats.prune_raw_grades(db_session, NOW) == 0


async def test_the_snapshot_keeps_when_the_learner_wrote_the_answer(async_client, admin_headers, db_session, writing_lesson, learner):
    qa = await _answer(db_session, learner, writing_lesson, _grade(55.0))
    await _rate(async_client, admin_headers, qa.id)
    item = await db_session.scalar(select(ProductiveLabelItem))
    assert item.answered_at == qa.created_at


# -- permissions ----------------------------------------------------------------------

async def _role_with(db, slug, *permissions):
    role = Role(name=slug, slug=slug, level=1, description=slug, is_system=False, is_active=True)
    db.add(role)
    await db.flush()
    for name in permissions:
        perm = await db.scalar(select(Permission).where(Permission.slug == name))
        db.add(RolePermission(role_id=role.id, permission_id=perm.id))
    await db.commit()
    return role


async def test_catalog_declares_both_permissions():
    assert PERMISSION_CATALOG["productive_labels"] == ["rate", "read"]


async def test_routes_need_the_right_permission(async_client, admin_headers, db_session, writing_lesson, learner, auth_headers):
    qa = await _answer(db_session, learner, writing_lesson, _grade(55.0))
    await _role_with(db_session, "reader_only", "productive_labels:read")
    await _role_with(db_session, "rater_only", "productive_labels:rate")
    await _role_with(db_session, "nothing")
    reader = _headers(await _user(db_session, "reader@example.com", (await db_session.scalar(select(Role).where(Role.slug == "reader_only"))).id))
    rater = _headers(await _user(db_session, "rater@example.com", (await db_session.scalar(select(Role).where(Role.slug == "rater_only"))).id))
    nobody = _headers(await _user(db_session, "nobody@example.com", (await db_session.scalar(select(Role).where(Role.slug == "nothing"))).id))

    for headers in (nobody, auth_headers, {}):
        assert (await async_client.get(f"{BASE}/next", headers=headers)).status_code in (401, 403)
        assert (await _rate(async_client, headers, qa.id)).status_code in (401, 403)
        assert (await async_client.get(f"{BASE}/report", headers=headers)).status_code in (401, 403)
    assert (await async_client.get(f"{BASE}/next", headers=reader)).status_code == 403
    assert (await _rate(async_client, reader, qa.id)).status_code == 403
    assert (await async_client.get(f"{BASE}/report", headers=reader)).status_code == 200
    assert (await async_client.get(f"{BASE}/next", headers=rater)).status_code == 200
    assert (await _rate(async_client, rater, qa.id)).status_code == 201
    assert (await async_client.get(f"{BASE}/report", headers=rater)).status_code == 403
    assert await db_session.scalar(select(func.count()).select_from(ProductiveLabel)) == 1
    assert (await async_client.get(f"{BASE}/report", headers=admin_headers)).status_code == 200


# -- report ---------------------------------------------------------------------------

async def test_report_after_one_rating_is_insufficient_and_has_no_text_or_ids(async_client, admin_headers, db_session, writing_lesson, learner):
    qa = await _answer(db_session, learner, writing_lesson, _grade(55.0), text="very private words")
    await _rate(async_client, admin_headers, qa.id)
    response = await async_client.get(f"{BASE}/report", headers=admin_headers)
    data = response.json()["data"]
    assert data["verdict"] == "insufficient" and data["reasons"]
    assert data["counts"]["items"] == 1 and data["counts"]["labels"] == 1 and data["counts"]["double_rated_items"] == 0
    assert data["counts"]["by_split"][split_for_user(learner.id)] == {"items": 1, "labels": 1}
    assert data["current_versions"] == {"grader": "lesson-grader-v2", "rubric": "cefr-writing-v1"}
    for private in ("very private words", "Describe your weekend", str(qa.id), str(learner.id), learner.email):
        assert private not in response.text


async def test_report_with_a_second_rater_counts_double_rated_items(async_client, admin_headers, second_rater, db_session, writing_lesson, learner):
    qa = await _answer(db_session, learner, writing_lesson, _grade(55.0))
    await _rate(async_client, admin_headers, qa.id)
    await _rate(async_client, _headers(second_rater), qa.id)
    data = (await async_client.get(f"{BASE}/report", headers=admin_headers)).json()["data"]
    assert data["counts"]["double_rated_items"] == 1 and data["counts"]["labels"] == 2


async def test_report_with_nothing_graded_is_insufficient(async_client, admin_headers):
    data = (await async_client.get(f"{BASE}/report", headers=admin_headers)).json()["data"]
    assert data["verdict"] == "insufficient" and data["current_versions"] is None and data["agreement"] is None


async def test_current_versions_come_from_writing_grades_even_when_speaking_grades_are_newer(db_session, writing_lesson, learner):
    await _answer(db_session, learner, writing_lesson, _grade(60.0, grader_version="writer-v9", rubric_version="cefr-writing-v9"), graded_at=NOW - timedelta(days=3))
    for i in range(60):
        await _answer(
            db_session, learner, writing_lesson,
            _grade(80.0, skill="speaking", grader_version="speaker-v1", rubric_version="read-aloud-wer-v1"),
            graded_at=NOW - timedelta(minutes=i),
        )
    assert await productive_labels.current_versions(db_session) == ("writer-v9", "cefr-writing-v9")
