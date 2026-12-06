"""The publish gate over HTTP: review, evidence, level fit, publish record, write locks."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.course import Course, CoursePublishRecord, Lesson, LessonGenerationDraft, Unit
from app.services import content_evidence as ce

WORDS = (
    "apple banana cherry grape lemon mango melon olive peach pear plum berry bread butter cheese "
    "cream honey juice onion pepper potato rice salad sugar tomato water yogurt carrot garlic ginger "
    "lettuce mushroom orange pumpkin spinach walnut almond cabbage cucumber"
).split()
REASON = "Stretch vocabulary is intentional in this course."


def mc(exercise_id: str, words: list[str] | None = None) -> dict:
    return {
        "id": exercise_id,
        "ui_type": "multiple_choice",
        "type": "multiple_choice",
        "question": "Which one is a food: " + " ".join(words or WORDS[:4]) + "?",
        "options": ["bread", "table"],
        "correct_answer": "bread",
        "explanation": "Bread is food.",
    }


@pytest.fixture
def fitting_lexicon(monkeypatch):
    async def loader(_db):
        return {word: "A1" for word in WORDS}

    monkeypatch.setattr(ce, "load_gate_lexicon", loader)


@pytest.fixture
def empty_lexicon(monkeypatch):
    async def loader(_db):
        return {}

    monkeypatch.setattr(ce, "load_gate_lexicon", loader)


async def make_course(
    db: AsyncSession,
    *,
    published: bool = False,
    content: dict | None = None,
    review_status: str | None = None,
    outcome: str | None = None,
    level: str = "A1",
) -> tuple[Course, Lesson]:
    course = Course(title=f"Course {uuid.uuid4().hex[:6]}", language="en", level=level, is_published=published)
    db.add(course)
    await db.flush()
    unit = Unit(course_id=course.id, title="Unit", order_index=0)
    db.add(unit)
    await db.flush()
    lesson = Lesson(
        course_id=course.id,
        unit_id=unit.id,
        title="Lesson one",
        order_index=0,
        lesson_type="lesson",
        outcome=outcome,
        content=content if content is not None else {"exercises": [mc("e1", WORDS), mc("e2", WORDS[10:])]},
    )
    if review_status:
        lesson.review_status = review_status
    db.add(lesson)
    await db.commit()
    return course, lesson


def publish_url(course: Course) -> str:
    return f"/api/v1/admin/courses/{course.id}"


async def approve(client: AsyncClient, headers: dict, lesson: Lesson):
    return await client.post(f"/api/v1/admin/lessons/{lesson.id}/review", headers=headers, json={"approve": True})


@pytest.mark.asyncio
async def test_unreviewed_lessons_block_with_structured_details(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession, fitting_lexicon
):
    course, lesson = await make_course(db_session)

    response = await async_client.put(publish_url(course), headers=admin_headers, json={"is_published": True})

    assert response.status_code == 409
    error = response.json()["error"]
    assert "not approved yet" in error["message"]
    assert error["details"]["reason"] == "publish_blocked"
    blockers = error["details"]["blockers"]
    assert blockers[0]["check"] == "review" and blockers[0]["lesson_id"] == str(lesson.id)
    assert {c["id"] for c in error["details"]["checks"]} >= {"playable", "review", "level_fit"}
    assert "<" not in error["message"] and "{" not in error["message"]


@pytest.mark.asyncio
async def test_approved_fitting_course_publishes_and_writes_a_publish_record(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession, admin_user, fitting_lexicon
):
    course, lesson = await make_course(db_session)
    assert (await approve(async_client, admin_headers, lesson)).status_code == 200

    response = await async_client.put(publish_url(course), headers=admin_headers, json={"is_published": True})

    assert response.status_code == 200, response.text
    assert response.json()["data"]["is_published"] is True
    records = (await db_session.execute(select(CoursePublishRecord))).scalars().all()
    assert len(records) == 1
    record = records[0]
    assert record.course_id == course.id and record.published_by == admin_user.id
    assert record.overrides == []
    assert record.lesson_hashes[str(lesson.id)] == ce.exercises_hash(lesson.content["exercises"])
    assert record.gate_report["ready"] is True


@pytest.mark.asyncio
async def test_level_fit_blocks_until_an_override_reason_is_recorded(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession, empty_lexicon
):
    course, lesson = await make_course(db_session)
    await approve(async_client, admin_headers, lesson)

    blocked = await async_client.put(publish_url(course), headers=admin_headers, json={"is_published": True})
    assert blocked.status_code == 409
    details = blocked.json()["error"]["details"]
    assert [item["check"] for item in details["overridable"]] == ["level_fit"]
    assert details["blockers"] == []

    short = await async_client.put(
        publish_url(course), headers=admin_headers, json={"is_published": True, "overrides": {"level_fit": "ok"}}
    )
    assert short.status_code == 422
    assert short.json()["error"]["details"]["reason"] == "invalid_override"

    wrong_check = await async_client.put(
        publish_url(course), headers=admin_headers, json={"is_published": True, "overrides": {"review": REASON}}
    )
    assert wrong_check.status_code == 422

    ok = await async_client.put(
        publish_url(course), headers=admin_headers, json={"is_published": True, "overrides": {"level_fit": REASON}}
    )
    assert ok.status_code == 200, ok.text
    record = (await db_session.execute(select(CoursePublishRecord))).scalar_one()
    assert record.overrides == [{"check": "level_fit", "reason": REASON}]


@pytest.mark.asyncio
async def test_an_override_cannot_stand_in_for_a_review(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession, empty_lexicon
):
    course, _ = await make_course(db_session)
    response = await async_client.put(
        publish_url(course), headers=admin_headers, json={"is_published": True, "overrides": {"level_fit": REASON}}
    )
    assert response.status_code == 409
    assert response.json()["error"]["details"]["blockers"][0]["check"] == "review"


@pytest.mark.asyncio
async def test_legacy_lessons_stay_live_but_a_republish_needs_review(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession, fitting_lexicon
):
    course, lesson = await make_course(db_session, published=True, review_status="legacy")

    edit = await async_client.put(publish_url(course), headers=admin_headers, json={"title": "Renamed", "is_published": True})
    assert edit.status_code == 200
    assert (await db_session.execute(select(CoursePublishRecord))).first() is None

    await async_client.put(publish_url(course), headers=admin_headers, json={"is_published": False})
    again = await async_client.put(publish_url(course), headers=admin_headers, json={"is_published": True})
    assert again.status_code == 409
    assert "legacy" in again.json()["error"]["message"]

    assert (await approve(async_client, admin_headers, lesson)).status_code == 200
    final = await async_client.put(publish_url(course), headers=admin_headers, json={"is_published": True})
    assert final.status_code == 200


@pytest.mark.asyncio
async def test_editing_exercises_after_approval_clears_it(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession, fitting_lexicon
):
    course, lesson = await make_course(db_session)
    await approve(async_client, admin_headers, lesson)
    assert lesson.review_status == "approved"

    changed = [mc("e1", WORDS), {**mc("e2", WORDS[10:]), "question": "Which is a food: bread?"}]
    response = await async_client.put(
        f"/api/v1/admin/lessons/{lesson.id}/content", headers=admin_headers, json={"content": {"exercises": changed}}
    )
    assert response.status_code == 200
    assert response.json()["data"]["review_status"] == "needs_review"
    assert response.json()["data"]["reviewed_content_hash"] is None

    blocked = await async_client.put(publish_url(course), headers=admin_headers, json={"is_published": True})
    assert blocked.status_code == 409


@pytest.mark.asyncio
async def test_editing_only_the_title_keeps_the_approval(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession
):
    _, lesson = await make_course(db_session)
    await approve(async_client, admin_headers, lesson)
    response = await async_client.put(
        f"/api/v1/admin/lessons/{lesson.id}", headers=admin_headers, json={"title": "Better title"}
    )
    assert response.status_code == 200
    await db_session.refresh(lesson)
    assert lesson.review_status == "approved"


@pytest.mark.asyncio
async def test_a_hash_mismatch_blocks_even_when_the_status_still_says_approved(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession, fitting_lexicon
):
    course, lesson = await make_course(db_session)
    await approve(async_client, admin_headers, lesson)
    lesson.reviewed_content_hash = "0" * 64
    await db_session.commit()

    response = await async_client.put(publish_url(course), headers=admin_headers, json={"is_published": True})
    assert response.status_code == 409
    assert "changed after it was approved" in response.json()["error"]["message"]


@pytest.mark.asyncio
async def test_review_endpoint_refuses_empty_and_invalid_lessons_and_can_withdraw(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession
):
    _, empty = await make_course(db_session, content={"exercises": []})
    refused = await approve(async_client, admin_headers, empty)
    assert refused.status_code == 409
    assert refused.json()["error"]["details"]["reason"] == "no_exercises"

    broken = {**mc("b1"), "options": ["Cat", "cat.", "dog"], "correct_answer": "dog"}
    _, bad = await make_course(db_session, content={"exercises": [broken]})
    refused = await approve(async_client, admin_headers, bad)
    assert refused.status_code == 409
    assert refused.json()["error"]["details"]["reason"] == "invalid_exercises"

    _, good = await make_course(db_session)
    approved = await approve(async_client, admin_headers, good)
    assert approved.json()["data"]["review_status"] == "approved"
    assert approved.json()["data"]["reviewed_by"]
    withdrawn = await async_client.post(
        f"/api/v1/admin/lessons/{good.id}/review", headers=admin_headers, json={"approve": False}
    )
    assert withdrawn.json()["data"]["review_status"] == "needs_review"
    missing = await async_client.post(
        f"/api/v1/admin/lessons/{uuid.uuid4()}/review", headers=admin_headers, json={"approve": True}
    )
    assert missing.status_code == 404


@pytest.mark.asyncio
async def test_ai_lessons_need_model_prompt_verified_keys_and_a_can_do_outcome(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession, fitting_lexicon
):
    content = {
        "exercises": [mc("e1", WORDS)],
        "provenance": ce.build_provenance("ai_batch", generator="exercise-generation"),
    }
    course, lesson = await make_course(db_session, content=content)
    await approve(async_client, admin_headers, lesson)

    response = await async_client.put(publish_url(course), headers=admin_headers, json={"is_published": True})
    assert response.status_code == 409
    messages = [b["message"] for b in response.json()["error"]["details"]["blockers"]]
    assert any("no model and prompt version" in m for m in messages)
    assert any("never verified" in m for m in messages)
    assert any("can-do outcome" in m for m in messages)

    lesson.content = {
        "exercises": [mc("e1", WORDS)],
        "provenance": ce.build_provenance(
            "ai_batch",
            generator="exercise-generation",
            model="m",
            prompt_version="p1",
            verification={"method": "blind-answer-v1", "status": "verified", "exercises": {"e1": "verified"}},
        ),
    }
    lesson.outcome = "You can name foods."
    await db_session.commit()
    await approve(async_client, admin_headers, lesson)
    ok = await async_client.put(publish_url(course), headers=admin_headers, json={"is_published": True})
    assert ok.status_code == 200, ok.text


@pytest.mark.asyncio
async def test_an_unverified_choice_exercise_blocks_an_ai_lesson(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession, fitting_lexicon
):
    content = {
        "exercises": [mc("e1", WORDS), mc("e2", WORDS)],
        "provenance": ce.build_provenance(
            "ai_batch",
            generator="g",
            model="m",
            prompt_version="p",
            verification={"status": "verified", "exercises": {"e1": "verified"}},
        ),
    }
    course, lesson = await make_course(db_session, content=content, outcome="You can name foods.")
    await approve(async_client, admin_headers, lesson)
    response = await async_client.put(publish_url(course), headers=admin_headers, json={"is_published": True})
    assert response.status_code == 409
    assert "exercise #2 has no verified answer key" in response.json()["error"]["message"]


@pytest.mark.asyncio
async def test_readiness_endpoint_reports_checks_and_publish_history(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession, empty_lexicon
):
    course, lesson = await make_course(db_session)
    await approve(async_client, admin_headers, lesson)
    await async_client.put(
        publish_url(course), headers=admin_headers, json={"is_published": True, "overrides": {"level_fit": REASON}}
    )

    response = await async_client.get(f"{publish_url(course)}/publish-readiness", headers=admin_headers)

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["lesson_count"] == 1
    assert [c["id"] for c in data["checks"]][0] == "playable"
    assert data["publish_history"][0]["overrides"] == [{"check": "level_fit", "reason": REASON}]
    assert (await async_client.get(f"/api/v1/admin/courses/{uuid.uuid4()}/publish-readiness", headers=admin_headers)).status_code == 404
