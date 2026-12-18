"""The publish gate over HTTP: review, evidence, level fit, publish record, write locks."""
import uuid
from unittest.mock import patch
from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.course import Course, CoursePublishRecord, Lesson, LessonGenerationDraft, Unit
from app.services import content_evidence as ce
from app.services.exercise_generation import VerifiedExercises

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


@pytest.fixture(autouse=True)
def clean_item_lint(monkeypatch):
    async def lint(level, exercises):
        return [{"blocking": [], "warnings": []} for _ in exercises]

    monkeypatch.setattr(ce, "gate_item_lint", lint)


def _local_fit(mapping):
    from app.services.cefr_level_fit import course_level_fit

    async def fit(view):
        return course_level_fit(view, mapping)

    return fit


@pytest.fixture
def fitting_lexicon(monkeypatch):
    monkeypatch.setattr(ce, "gate_level_fit", _local_fit({word: "A1" for word in WORDS}))


@pytest.fixture
def empty_lexicon(monkeypatch):
    monkeypatch.setattr(ce, "gate_level_fit", _local_fit({}))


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
    assert record.lesson_hashes[str(lesson.id)] == ce.lesson_hash(lesson)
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
async def test_editing_the_title_withdraws_the_approval(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession
):
    _, lesson = await make_course(db_session)
    await approve(async_client, admin_headers, lesson)
    response = await async_client.put(
        f"/api/v1/admin/lessons/{lesson.id}", headers=admin_headers, json={"title": "Better title"}
    )
    assert response.status_code == 200
    await db_session.refresh(lesson)
    assert lesson.review_status == "needs_review" and lesson.reviewed_content_hash is None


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
    assert any("no verified answer key" in m for m in messages)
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


GENERATE = "app.services.exercise_generation.generate_lesson_exercises"


def generated(*ids: str) -> VerifiedExercises:
    return VerifiedExercises(
        [mc(i) for i in ids],
        {
            "method": "blind-answer-v1", "status": "verified", "checked": len(ids), "agreed": len(ids),
            "dropped": [], "exercises": {i: "verified" for i in ids},
        },
    )


async def draft_for(client: AsyncClient, headers: dict, db: AsyncSession, lesson: Lesson, *ids: str) -> dict:
    with patch(GENERATE, autospec=True, return_value=generated(*ids)):
        response = await client.post(f"/api/v1/admin/lessons/{lesson.id}/generate-exercises", headers=headers)
    assert response.status_code == 200, response.text
    await db.refresh(lesson)
    return response.json()["data"]


@pytest.mark.asyncio
async def test_forged_client_provenance_is_ignored_on_save(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession
):
    _, lesson = await make_course(db_session)
    forged = ce.build_provenance(
        "ai_batch", generator="g", model="m", prompt_version="p",
        verification={"status": "verified", "exercises": {"e1": "verified", "e2": "verified"}},
    )
    response = await async_client.put(
        f"/api/v1/admin/lessons/{lesson.id}/content",
        headers=admin_headers,
        json={"content": {"exercises": lesson.content["exercises"], "provenance": forged, "verification": {"status": "verified"}}},
    )
    assert response.status_code == 200
    stored = response.json()["data"]["content"]
    assert stored["provenance"]["origin"] == "legacy"
    assert stored["provenance"]["model"] is None
    assert "verification" not in stored


@pytest.mark.asyncio
async def test_a_client_cannot_claim_a_draft_it_never_generated(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession
):
    _, lesson = await make_course(db_session)
    response = await async_client.put(
        f"/api/v1/admin/lessons/{lesson.id}/content",
        headers=admin_headers,
        json={"content": {"exercises": [mc("zz")]}, "draft_id": str(uuid.uuid4())},
    )
    assert response.status_code == 409
    assert response.json()["error"]["details"]["reason"] == "draft_unavailable"


@pytest.mark.asyncio
async def test_draft_id_attaches_server_provenance_only_when_the_exercises_match(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession
):
    _, lesson = await make_course(db_session)
    data = await draft_for(async_client, admin_headers, db_session, lesson, "g1", "g2")
    assert (await db_session.get(LessonGenerationDraft, uuid.UUID(data["draft_id"]))).lesson_id == lesson.id
    await db_session.refresh(lesson)
    original = lesson.content

    changed = [{**e, "question": "Which is bread: bread?"} for e in data["exercises"]]
    mismatch = await async_client.put(
        f"/api/v1/admin/lessons/{lesson.id}/content",
        headers=admin_headers,
        json={"content": {"exercises": changed}, "draft_id": data["draft_id"]},
    )
    assert mismatch.status_code == 200
    assert mismatch.json()["data"]["content"]["provenance"]["origin"] == "legacy"
    assert lesson.content["exercises"] != original["exercises"]

    match = await async_client.put(
        f"/api/v1/admin/lessons/{lesson.id}/content",
        headers=admin_headers,
        json={"content": {"exercises": data["exercises"]}, "draft_id": data["draft_id"]},
    )
    assert match.status_code == 200
    provenance = match.json()["data"]["content"]["provenance"]
    assert provenance["origin"] == "ai_admin_draft"
    assert provenance["model"] and provenance["prompt_version"]
    assert provenance["verification"]["status"] == "verified"
    assert provenance["verification"]["exercises"] == {"g1": "verified", "g2": "verified"}
    assert await db_session.get(LessonGenerationDraft, uuid.UUID(data["draft_id"])) is None


@pytest.mark.asyncio
async def test_a_draft_from_another_lesson_or_past_its_expiry_attaches_nothing(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession
):
    _, lesson = await make_course(db_session)
    _, other = await make_course(db_session)
    data = await draft_for(async_client, admin_headers, db_session, lesson, "g1")
    await db_session.refresh(other)

    wrong = await async_client.put(
        f"/api/v1/admin/lessons/{other.id}/content",
        headers=admin_headers,
        json={"content": {"exercises": data["exercises"]}, "draft_id": data["draft_id"]},
    )
    assert wrong.status_code == 409

    draft = await db_session.get(LessonGenerationDraft, uuid.UUID(data["draft_id"]))
    draft.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    await db_session.commit()
    late = await async_client.put(
        f"/api/v1/admin/lessons/{lesson.id}/content",
        headers=admin_headers,
        json={"content": {"exercises": data["exercises"]}, "draft_id": data["draft_id"]},
    )
    assert late.status_code == 409
    assert late.json()["error"]["details"]["reason"] == "draft_unavailable"


@pytest.mark.asyncio
async def test_ai_drafts_are_refused_for_published_courses(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession
):
    course, lesson = await make_course(db_session)
    data = await draft_for(async_client, admin_headers, db_session, lesson, "g1")
    course.is_published = True
    await db_session.commit()

    save = await async_client.put(
        f"/api/v1/admin/lessons/{lesson.id}/content",
        headers=admin_headers,
        json={"content": {"exercises": data["exercises"]}, "draft_id": data["draft_id"]},
    )
    assert save.status_code == 409
    assert save.json()["error"]["details"]["reason"] == "ai_content_in_published_course"
    assert "unpublish" in save.json()["error"]["message"]

    with patch(GENERATE, autospec=True, return_value=generated("g2")) as generate:
        generate_again = await async_client.post(
            f"/api/v1/admin/lessons/{lesson.id}/generate-exercises", headers=admin_headers
        )
    assert generate_again.status_code == 409
    generate.assert_not_called()


@pytest.mark.asyncio
async def test_hand_edits_to_a_live_lesson_are_allowed_and_withdraw_the_approval(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession
):
    course, lesson = await make_course(db_session, published=True, review_status="legacy")
    edited = [mc("e1", WORDS), {**mc("e2", WORDS), "question": "Which is a food: bread?"}]
    response = await async_client.put(
        f"/api/v1/admin/lessons/{lesson.id}/content", headers=admin_headers, json={"content": {"exercises": edited}}
    )
    assert response.status_code == 200
    assert response.json()["data"]["review_status"] == "needs_review"
    await db_session.refresh(course)
    assert course.is_published is True
    provenance = response.json()["data"]["content"]["provenance"]
    assert provenance["human_edited"] is True
    assert provenance["verification"]["exercises"]["e2"] == "edited"


@pytest.mark.asyncio
async def test_learners_do_not_receive_the_evidence_block(
    async_client: AsyncClient, db_session: AsyncSession, test_user, auth_headers
):
    content = {"exercises": [mc("e1")], "provenance": ce.build_provenance("ai_batch", generator="g", model="secret-model")}
    _, lesson = await make_course(db_session, published=True, content=content)
    response = await async_client.get(f"/api/v1/learning/lessons/{lesson.id}/context", headers=auth_headers)
    assert response.status_code == 200, response.text
    assert "provenance" not in response.json()["data"]["content"]
    assert "secret-model" not in response.text


@pytest.mark.asyncio
async def test_saving_a_draft_without_its_id_still_counts_as_ai_work(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession
):
    _, lesson = await make_course(db_session)
    data = await draft_for(async_client, admin_headers, db_session, lesson, "g1", "g2")

    response = await async_client.put(
        f"/api/v1/admin/lessons/{lesson.id}/content",
        headers=admin_headers,
        json={"content": {"exercises": data["exercises"]}},
    )

    provenance = response.json()["data"]["content"]["provenance"]
    assert provenance["origin"] == "ai_admin_draft"
    assert provenance["verification"]["exercises"] == {"g1": "verified", "g2": "verified"}
    assert await db_session.get(LessonGenerationDraft, uuid.UUID(data["draft_id"])) is None


@pytest.mark.asyncio
async def test_a_partly_edited_draft_keeps_ai_origin_and_marks_the_edit(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession
):
    _, lesson = await make_course(db_session)
    data = await draft_for(async_client, admin_headers, db_session, lesson, "g1", "g2")
    edited = [data["exercises"][0], {**data["exercises"][1], "question": "Which is bread: bread?"}]

    response = await async_client.put(
        f"/api/v1/admin/lessons/{lesson.id}/content", headers=admin_headers, json={"content": {"exercises": edited}}
    )

    provenance = response.json()["data"]["content"]["provenance"]
    assert provenance["origin"] == "ai_admin_draft" and provenance["human_edited"] is True
    assert provenance["verification"]["exercises"] == {"g1": "verified", "g2": "edited"}


@pytest.mark.asyncio
async def test_pasting_a_draft_into_a_published_course_is_refused_without_a_draft_id(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession
):
    course, lesson = await make_course(db_session)
    data = await draft_for(async_client, admin_headers, db_session, lesson, "g1")
    course.is_published = True
    await db_session.commit()

    response = await async_client.put(
        f"/api/v1/admin/lessons/{lesson.id}/content",
        headers=admin_headers,
        json={"content": {"exercises": data["exercises"]}},
    )
    assert response.status_code == 409
    assert response.json()["error"]["details"]["reason"] == "ai_content_in_published_course"


@pytest.mark.asyncio
async def test_a_second_save_with_the_same_draft_id_is_a_409_not_a_500(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession
):
    _, lesson = await make_course(db_session)
    data = await draft_for(async_client, admin_headers, db_session, lesson, "g1")
    body = {"content": {"exercises": data["exercises"]}, "draft_id": data["draft_id"]}
    url = f"/api/v1/admin/lessons/{lesson.id}/content"

    assert (await async_client.put(url, headers=admin_headers, json=body)).status_code == 200
    second = await async_client.put(url, headers=admin_headers, json=body)
    assert second.status_code == 409
    assert second.json()["error"]["details"]["reason"] == "draft_unavailable"


@pytest.mark.asyncio
async def test_old_ai_lessons_can_publish_with_a_recorded_reason_but_new_ones_cannot(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession, fitting_lexicon
):
    old = {"exercises": [mc("e1", WORDS)], "generated_by": "exercise-generation", "model": "m"}
    course, lesson = await make_course(db_session, content=old, outcome="You can name foods.")
    await approve(async_client, admin_headers, lesson)

    blocked = await async_client.put(publish_url(course), headers=admin_headers, json={"is_published": True})
    assert blocked.status_code == 409
    details = blocked.json()["error"]["details"]
    assert details["blockers"] == []
    assert {i["check"] for i in details["overridable"]} == {"ai_evidence_legacy"}

    ok = await async_client.put(
        publish_url(course), headers=admin_headers,
        json={"is_published": True, "overrides": {"ai_evidence_legacy": "Content written before evidence tracking; read by me."}},
    )
    assert ok.status_code == 200, ok.text
    record = (await db_session.execute(select(CoursePublishRecord))).scalar_one()
    assert [o["check"] for o in record.overrides] == ["ai_evidence_legacy"]

    new = {"exercises": [mc("e1", WORDS)], "provenance": ce.build_provenance("ai_batch", generator="g")}
    course2, lesson2 = await make_course(db_session, content=new, outcome="You can name foods.")
    await approve(async_client, admin_headers, lesson2)
    hard = await async_client.put(
        publish_url(course2), headers=admin_headers,
        json={"is_published": True, "overrides": {"ai_evidence_legacy": "Trying to wave through a new AI lesson."}},
    )
    assert hard.status_code == 409
    assert hard.json()["error"]["details"]["blockers"][0]["check"] == "ai_evidence"


@pytest.mark.asyncio
async def test_approval_covers_the_whole_lesson_content_not_just_the_exercises(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession
):
    _, lesson = await make_course(db_session, content={"exercises": [mc("e1")], "reading_text": "A short text."})
    await approve(async_client, admin_headers, lesson)
    await async_client.put(
        f"/api/v1/admin/lessons/{lesson.id}/content",
        headers=admin_headers,
        json={"content": {"exercises": [mc("e1")], "reading_text": "A different text."}},
    )
    await db_session.refresh(lesson)
    assert lesson.review_status == "needs_review"


@pytest.mark.asyncio
async def test_evidence_summary_counts_review_states_and_ai_lessons_missing_evidence(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession
):
    ai = {"exercises": [mc("e1")], "provenance": ce.build_provenance("ai_batch", generator="g")}
    course, lesson = await make_course(db_session, content=ai, outcome="You can name foods.")
    await make_course(db_session)

    response = await async_client.get("/api/v1/admin/content-evidence/summary", headers=admin_headers)

    assert response.status_code == 200
    data = response.json()["data"]
    mine = next(item for item in data["courses"] if item["course_id"] == str(course.id))
    assert mine["ai_lessons"] == 1 and mine["ai_missing_evidence"] == 1 and mine["needs_review"] == 1
    assert data["totals"]["lessons"] >= 2


@pytest.mark.asyncio
async def test_an_unreachable_level_service_makes_level_fit_unknown_and_overridable_never_a_crash(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession, monkeypatch
):
    from app.clients import ai_service_client

    async def down(_groups):
        return None

    monkeypatch.setattr(ai_service_client, "cefr_level_profiles", down)
    course, lesson = await make_course(db_session)
    await approve(async_client, admin_headers, lesson)

    response = await async_client.get(
        f"/api/v1/admin/courses/{course.id}/publish-readiness", headers=admin_headers
    )
    assert response.status_code == 200
    item = response.json()["data"]["overridable"][0]
    assert item["check"] == "level_fit" and "level service unavailable" in item["message"]

    ok = await async_client.put(
        publish_url(course), headers=admin_headers,
        json={"is_published": True, "overrides": {"level_fit": "Level service was down; reviewed by hand."}},
    )
    assert ok.status_code == 200, ok.text


@pytest.mark.asyncio
async def test_remote_level_fit_sends_counts_only_and_matches_the_local_verdict(monkeypatch):
    from app.clients import ai_service_client
    from app.services import cefr_level_fit as fit

    sent = {}
    local = {"bread": "A1", "milk": "A1", "ubiquitous": "C2"}

    async def fake(groups):
        sent["groups"] = groups
        profiles = [fit.level_profile([" ".join(f"{w} " * n for w, n in g.items())], local) for g in groups]
        total = fit.level_profile(
            [" ".join(f"{w} " * n for w, n in g.items()) for g in groups], local
        )
        return {
            "levels": list(fit.LEVELS),
            "profiles": [{"counts": p["counts"], "unlisted": p["unlisted"]} for p in profiles],
            "total": {"counts": total["counts"], "unlisted": total["unlisted"]},
        }

    monkeypatch.setattr(ai_service_client, "cefr_level_profiles", fake)
    course = {
        "title": "T", "level": "A1",
        "lessons": [{"title": "L", "exercises": [{"question": "bread milk ubiquitous bread", "options": [], "correct_answer": "milk"}]}],
    }
    remote = await fit.course_level_fit_remote(course)
    expected = fit.course_level_fit(course, local)
    assert remote["profile"]["counts"] == expected["profile"]["counts"]
    assert remote["verdict"] == expected["verdict"]
    assert all(isinstance(v, int) for g in sent["groups"] for v in g.values())


@pytest.mark.asyncio
async def test_a_renamed_draft_id_carries_its_verification_to_the_new_id(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession
):
    _, lesson = await make_course(db_session)
    stats = {
        "method": "blind-answer-v1", "status": "verified", "checked": 2, "agreed": 1, "dropped": ["e2"],
        "exercises": {"e1": "verified", "e2": "dropped"},
    }
    colliding = VerifiedExercises([mc("e1")], stats)
    with patch(GENERATE, autospec=True, return_value=colliding):
        response = await async_client.post(f"/api/v1/admin/lessons/{lesson.id}/generate-exercises", headers=admin_headers)
    data = response.json()["data"]
    new_id = data["exercises"][0]["id"]
    assert new_id != "e1"
    draft = await db_session.get(LessonGenerationDraft, uuid.UUID(data["draft_id"]))
    marks = draft.provenance["verification"]["exercises"]
    assert marks[new_id] == "verified" and "e1" not in marks
    assert data["verification"]["dropped"] == ["e2"]


@pytest.mark.asyncio
async def test_opening_and_saving_an_unchanged_ai_lesson_leaves_its_marks(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession
):
    content = {
        "exercises": [mc("e1")],
        "provenance": ce.build_provenance(
            "ai_batch", generator="g", model="m", prompt_version="p",
            verification={"status": "verified", "exercises": {"e1": "verified"}},
        ),
    }
    _, lesson = await make_course(db_session, content=content)
    editor = mc("e1")
    editor["options"] = [{"id": "o1", "text": "bread", "is_correct": True}, {"id": "o2", "text": "table", "is_correct": False}]
    response = await async_client.put(
        f"/api/v1/admin/lessons/{lesson.id}/content", headers=admin_headers, json={"content": {"exercises": [editor]}}
    )
    provenance = response.json()["data"]["content"]["provenance"]
    assert provenance["verification"]["exercises"] == {"e1": "verified"} and provenance["human_edited"] is False


@pytest.mark.asyncio
async def test_an_ai_lesson_with_nothing_checkable_passes_the_evidence_check(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession, fitting_lexicon
):
    writing = {
        "id": "w1", "type": "translate", "ui_type": "short_writing_answer",
        "question": "Write about " + " ".join(WORDS[:6]) + ".", "correct_answer": "I like bread.",
        "explanation": "x",
    }
    content = {
        "exercises": [writing],
        "provenance": ce.build_provenance(
            "ai_batch", generator="g", model="m", prompt_version="p",
            verification={"status": "none", "exercises": {"w1": "unverifiable"}},
        ),
    }
    course, lesson = await make_course(db_session, content=content, outcome="You can write about food.")
    await approve(async_client, admin_headers, lesson)
    report = await async_client.get(f"{publish_url(course)}/publish-readiness", headers=admin_headers)
    assert not [b for b in report.json()["data"]["blockers"] if b["check"] == "ai_evidence"]


@pytest.mark.asyncio
async def test_a_retyped_choice_exercise_passes_only_once_the_lesson_is_approved(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession, fitting_lexicon
):
    content = {
        "exercises": [mc("e1")],
        "provenance": ce.build_provenance(
            "ai_agent", generator="llm", model="m", prompt_version="p",
            verification={"status": "verified", "exercises": {"e1": "retyped"}},
        ),
    }
    course, lesson = await make_course(db_session, content=content, outcome="You can name foods.")
    before = await async_client.get(f"{publish_url(course)}/publish-readiness", headers=admin_headers)
    assert any("re-typed" in b["message"] for b in before.json()["data"]["blockers"])
    await approve(async_client, admin_headers, lesson)
    after = await async_client.get(f"{publish_url(course)}/publish-readiness", headers=admin_headers)
    assert not [b for b in after.json()["data"]["blockers"] if b["check"] == "ai_evidence"]


@pytest.mark.asyncio
async def test_every_matching_draft_is_used_and_consumed_and_earlier_evidence_is_kept(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession
):
    content = {
        "exercises": [mc("old")],
        "provenance": ce.build_provenance(
            "ai_agent", generator="llm", model="m", prompt_version="p", source_job_id="job-1",
            verification={"status": "verified", "exercises": {"old": "verified"}},
        ),
    }
    _, lesson = await make_course(db_session, content=content)
    first = await draft_for(async_client, admin_headers, db_session, lesson, "g1")
    second = await draft_for(async_client, admin_headers, db_session, lesson, "g1")
    first_id, second_id = first["exercises"][0]["id"], second["exercises"][0]["id"]
    assert first_id != second_id

    response = await async_client.put(
        f"/api/v1/admin/lessons/{lesson.id}/content",
        headers=admin_headers,
        json={"content": {"exercises": [mc("old"), first["exercises"][0], second["exercises"][0]]}},
    )
    provenance = response.json()["data"]["content"]["provenance"]
    assert provenance["source_job_id"] == "job-1"
    assert provenance["verification"]["exercises"] == {"old": "verified", first_id: "verified", second_id: "verified"}
    remaining = (await db_session.execute(select(LessonGenerationDraft))).scalars().all()
    assert remaining == []


def _ai_content(flags: dict | None = None) -> dict:
    verification = {"method": "blind-answer-v1", "status": "verified", "exercises": {"e1": "verified"}}
    if flags:
        verification["flags"] = flags
    return {
        "exercises": [mc("e1", WORDS)],
        "provenance": ce.build_provenance(
            "ai_batch", generator="exercise-generation", model="m", prompt_version="p1", verification=verification
        ),
    }


@pytest.mark.asyncio
async def test_a_flagged_exercise_must_be_confirmed_before_approval(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession
):
    _, lesson = await make_course(db_session, content=_ai_content({"e1": ["off topic"]}))
    url = f"/api/v1/admin/lessons/{lesson.id}/review"

    refused = await approve(async_client, admin_headers, lesson)
    assert refused.status_code == 409
    details = refused.json()["error"]["details"]
    assert details["reason"] == "unacknowledged_flags" and details["exercise_ids"] == ["e1"]

    ok = await async_client.post(
        url, headers=admin_headers, json={"approve": True, "acknowledged_exercise_ids": ["e1"]}
    )
    assert ok.status_code == 200


@pytest.mark.asyncio
async def test_a_broken_item_rule_blocks_until_waived_and_an_outage_reads_unknown(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession, fitting_lexicon, monkeypatch
):
    course, lesson = await make_course(db_session, content=_ai_content(), outcome="You can name foods.")
    await approve(async_client, admin_headers, lesson)

    async def down(level, exercises):
        return None

    monkeypatch.setattr(ce, "gate_item_lint", down)
    report = await ce.course_readiness(db_session, course.id)
    assert [i["message"] for i in report["overridable"]] == [
        "item quality is unknown: level service unavailable or no CEFR level"
    ]

    async def broken(level, exercises):
        assert level == "A1"
        return [{"blocking": ["needs 3 or 4 options"], "warnings": []} for _ in exercises]

    monkeypatch.setattr(ce, "gate_item_lint", broken)
    blocked = await async_client.put(publish_url(course), headers=admin_headers, json={"is_published": True})
    assert blocked.status_code == 409
    [item] = blocked.json()["error"]["details"]["overridable"]
    assert item["check"] == "item_quality" and "exercise #1: needs 3 or 4 options" in item["message"]

    ok = await async_client.put(
        publish_url(course), headers=admin_headers, json={"is_published": True, "overrides": {"item_quality": REASON}}
    )
    assert ok.status_code == 200, ok.text


@pytest.mark.asyncio
async def test_concept_coverage_is_reported_but_never_changes_the_gate(
    db_session: AsyncSession, fitting_lexicon
):
    bare, _ = await make_course(db_session)
    tagged_content = {"exercises": [{**mc("e1", WORDS), "concept_id": "vocab:bread"}, mc("e2", WORDS[10:])]}
    tagged, _ = await make_course(db_session, content=tagged_content)

    a = await ce.course_readiness(db_session, bare.id)
    b = await ce.course_readiness(db_session, tagged.id)

    assert a["concept_coverage"]["with_concept_id"] == 0 and a["concept_coverage"]["coverage_pct"] == 0.0
    assert b["concept_coverage"]["with_concept_id"] == 1 and b["concept_coverage"]["coverage_pct"] == 50.0
    assert [c["id"] for c in a["checks"]] == [c["id"] for c in b["checks"]]
    assert all("concept" not in c["id"] for c in a["checks"])

    def gate(report):
        items = [(i["check"], i["message"]) for i in report["blockers"] + report["overridable"]]
        return items, report["ready"]

    assert gate(a) == gate(b)


@pytest.mark.asyncio
async def test_bulk_review_approves_clean_lessons_and_skips_the_rest(
    async_client: AsyncClient, admin_headers: dict, db_session: AsyncSession
):
    course, clean = await make_course(db_session)

    async def add(title: str, content: dict, review_status: str | None = None) -> Lesson:
        lesson = Lesson(
            course_id=course.id,
            unit_id=clean.unit_id,
            title=title,
            order_index=1,
            lesson_type="lesson",
            content=content,
        )
        if review_status:
            lesson.review_status = review_status
        db_session.add(lesson)
        await db_session.commit()
        return lesson

    flagged = await add("Flagged", _ai_content({"e1": ["off topic"]}))
    broken = await add("Broken", {"exercises": [{**mc("b1"), "options": ["Cat", "cat.", "dog"], "correct_answer": "dog"}]})
    legacy = await add("Legacy", {"exercises": [mc("l1", WORDS)]}, review_status="legacy")

    response = await async_client.post(
        f"/api/v1/admin/courses/{course.id}/lessons/review-bulk", headers=admin_headers, json={}
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["approved"] == [str(clean.id)]
    assert {(item["lesson_id"], item["reason"]) for item in data["skipped"]} == {
        (str(flagged.id), "unacknowledged_flags"),
        (str(broken.id), "invalid_exercises"),
    }
    await db_session.refresh(clean)
    await db_session.refresh(flagged)
    await db_session.refresh(legacy)
    assert clean.review_status == "approved" and clean.reviewed_content_hash
    assert flagged.review_status == "needs_review"
    assert legacy.review_status == "legacy"

    missing = await async_client.post(
        f"/api/v1/admin/courses/{uuid.uuid4()}/lessons/review-bulk", headers=admin_headers, json={}
    )
    assert missing.status_code == 404
