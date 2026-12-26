"""AI-drafted question_bank rows: review state, the activation gate, and what the exam may draw."""

from datetime import UTC, datetime
from unittest.mock import patch

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients import ai_service_client
from app.models.content import QuestionItem
from app.models.rbac import AuditLog
from app.services import level_exam_service as exam
from app.services import question_review as review

URL = "/api/v1/admin/questions"
CLEAN = [{"blocking": [], "warnings": ["negative question (NOT/EXCEPT)"]}]


def _ai_row(level: str = "C2", prompt: str = "Had the board ___ the risk, it would have acted.", **over) -> QuestionItem:
    values = dict(
        prompt=prompt,
        question_type="mcq",
        options=["foreseen", "foreseeing", "foresee", "to foresee"],
        answer={"correct": "foreseen"},
        explanation="Inverted third conditional takes the past participle.",
        difficulty_level=level,
        is_active=False,
        review_state=review.NEEDS_REVIEW,
        provenance={"origin": "ai", "blueprint": {"kind": "grammar", "level": level}},
    )
    values.update(over)
    return QuestionItem(**values)


async def _saved(db: AsyncSession, row: QuestionItem) -> QuestionItem:
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return row


def _lint(result):
    return patch.object(ai_service_client, "content_lint", autospec=True, return_value=result)


def _approval(row: QuestionItem) -> dict:
    return {"decision": "approve", "expected_hash": review.question_hash(row)}


async def _approve(client: AsyncClient, headers: dict, row: QuestionItem):
    with _lint(CLEAN):
        return await client.post(f"{URL}/{row.id}/review", headers=headers, json=_approval(row))


# --- pure rules ----------------------------------------------------------------


def test_the_hash_covers_what_a_learner_sees_and_nothing_else():
    row = _ai_row()
    base = review.question_hash(row)
    row.is_active, row.tags = True, ["x"]
    assert review.question_hash(row) == base
    for field, value in (("prompt", "Other ___"), ("options", ["a", "b", "c", "d"]), ("answer", {"correct": "foresee"}),
                         ("explanation", "Because."), ("difficulty_level", "C1")):
        changed = _ai_row(**{field: value})
        assert review.question_hash(changed) != base, field


def test_servable_matrix():
    human = QuestionItem(prompt="p", options=["a", "b"], answer="a")
    assert review.is_servable(human)

    pending = _ai_row()
    assert not review.is_servable(pending)

    approved = _ai_row()
    review.apply_review(approved, decision="approve", reviewer_id="r", reason=None, now=datetime.now(UTC))
    assert review.is_servable(approved) and approved.is_active

    approved.options = ["foreseen", "foreseeing", "foresee", "to foresee it"]
    assert not review.is_servable(approved)

    rejected = _ai_row()
    review.apply_review(rejected, decision="reject", reviewer_id="r", reason="x" * 25, now=datetime.now(UTC))
    assert not review.is_servable(rejected) and not rejected.is_active

    corrupt = QuestionItem(prompt="p", options=["a", "b"], answer="a", review_state=review.APPROVED)
    assert not review.is_servable(corrupt)


# --- admin routes ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_list_filters_by_review_state(async_client, admin_headers, db_session):
    await _saved(db_session, _ai_row(prompt="needs ___ one"))
    await _saved(db_session, _ai_row(prompt="rejected ___ one", review_state=review.REJECTED))
    await _saved(db_session, QuestionItem(prompt="human question", difficulty_level="B1"))

    async def prompts(state: str) -> set[str]:
        response = await async_client.get(URL, headers=admin_headers, params={"review_state": state})
        assert response.status_code == 200
        return {q["prompt"] for q in response.json()["data"]}

    assert await prompts("needs_review") == {"needs ___ one"}
    assert await prompts("rejected") == {"rejected ___ one"}
    assert await prompts("human") == {"human question"}
    bad = await async_client.get(URL, headers=admin_headers, params={"review_state": "nope"})
    assert bad.status_code == 422


@pytest.mark.asyncio
async def test_a_client_cannot_set_review_state_or_provenance(async_client, admin_headers, db_session):
    response = await async_client.post(
        URL,
        headers=admin_headers,
        json={
            "prompt": "Pick ___", "options": ["a", "b"], "answer": "a", "difficulty_level": "B1",
            "review_state": "approved", "provenance": {"origin": "human"},
        },
    )
    assert response.status_code == 200
    row = await db_session.get(QuestionItem, response.json()["data"]["id"])
    assert (row.review_state, row.provenance) == (None, None)


@pytest.mark.asyncio
async def test_an_ai_row_cannot_be_switched_on_before_approval(async_client, admin_headers, db_session):
    row = await _saved(db_session, _ai_row())
    response = await async_client.put(f"{URL}/{row.id}", headers=admin_headers, json={"is_active": True})
    assert response.status_code == 422
    assert response.json()["error"]["details"]["reason"] == "needs_review"
    await db_session.refresh(row)
    assert row.is_active is False


@pytest.mark.asyncio
async def test_approval_needs_the_item_rules_to_answer(async_client, admin_headers, db_session):
    row = await _saved(db_session, _ai_row())
    with _lint(None):
        down = await async_client.post(f"{URL}/{row.id}/review", headers=admin_headers, json=_approval(row))
    assert down.status_code == 503
    assert down.json()["error"]["details"]["reason"] == "lint_unavailable"
    with _lint([]):
        empty = await async_client.post(f"{URL}/{row.id}/review", headers=admin_headers, json=_approval(row))
    assert empty.status_code == 503

    blocked_result = [{"blocking": ["the answer is already written in the question"], "warnings": []}]
    with _lint(blocked_result):
        blocked = await async_client.post(f"{URL}/{row.id}/review", headers=admin_headers, json=_approval(row))
    assert blocked.status_code == 422
    assert blocked.json()["error"]["details"]["reason"] == "lint_blocking"

    await db_session.refresh(row)
    assert (row.review_state, row.is_active) == (review.NEEDS_REVIEW, False)


@pytest.mark.asyncio
async def test_approval_names_the_hash_of_the_text_the_reviewer_read(async_client, admin_headers, db_session):
    row = await _saved(db_session, _ai_row())
    shown = review.question_hash(row)
    row.explanation = "Changed by someone else after the reviewer opened it."
    await db_session.commit()

    for stale in (shown, None):
        with _lint(CLEAN):
            response = await async_client.post(
                f"{URL}/{row.id}/review", headers=admin_headers, json={"decision": "approve", "expected_hash": stale}
            )
        assert response.status_code == 409
        assert response.json()["error"]["details"]["reason"] == "content_changed"
    await db_session.refresh(row)
    assert (row.review_state, row.is_active) == (review.NEEDS_REVIEW, False)


@pytest.mark.asyncio
async def test_the_admin_list_carries_the_hash_an_approval_must_name(async_client, admin_headers, db_session):
    row = await _saved(db_session, _ai_row())
    listed = (await async_client.get(URL, headers=admin_headers, params={"review_state": "needs_review"})).json()["data"]
    assert listed[0]["content_hash"] == review.question_hash(row)

    with _lint(CLEAN):
        done = await async_client.post(
            f"{URL}/{row.id}/review", headers=admin_headers,
            json={"decision": "approve", "expected_hash": listed[0]["content_hash"]},
        )
    assert done.status_code == 200 and done.json()["data"]["content_hash"] == listed[0]["content_hash"]


@pytest.mark.asyncio
async def test_approval_stamps_the_hash_switches_it_on_and_is_audited(async_client, admin_headers, admin_user, db_session):
    row = await _saved(db_session, _ai_row())
    response = await _approve(async_client, admin_headers, row)
    assert response.status_code == 200
    data = response.json()["data"]
    assert (data["review_state"], data["is_active"]) == ("approved", True)

    await db_session.refresh(row)
    stamp = row.provenance["review"]
    assert stamp["hash"] == review.question_hash(row) and stamp["by"] == str(admin_user.id)
    assert stamp["lint_warnings"] == CLEAN[0]["warnings"]
    assert review.is_servable(row)
    actions = (await db_session.execute(select(AuditLog.action).where(AuditLog.resource_id == str(row.id)))).scalars().all()
    assert actions == ["question_approve"]


@pytest.mark.asyncio
async def test_rejection_needs_a_reason_and_keeps_it_off(async_client, admin_headers, db_session):
    row = await _saved(db_session, _ai_row())
    short = await async_client.post(f"{URL}/{row.id}/review", headers=admin_headers,
                                    json={"decision": "reject", "reason": "bad"})
    assert short.status_code == 422 and short.json()["error"]["details"]["reason"] == "reason_required"

    done = await async_client.post(f"{URL}/{row.id}/review", headers=admin_headers,
                                   json={"decision": "reject", "reason": "Two options fit the gap in formal prose."})
    assert done.status_code == 200
    await db_session.refresh(row)
    assert (row.review_state, row.is_active) == ("rejected", False)
    assert row.provenance["review"]["reason"].startswith("Two options")
    assert not review.is_servable(row)


@pytest.mark.asyncio
async def test_editing_an_approved_question_withdraws_the_approval(async_client, admin_headers, db_session):
    row = await _saved(db_session, _ai_row())
    await _approve(async_client, admin_headers, row)

    edited = await async_client.put(f"{URL}/{row.id}", headers=admin_headers,
                                    json={"options": ["foreseen", "foreseeing", "foresee", "to foresee it"]})
    assert edited.status_code == 200
    data = edited.json()["data"]
    assert (data["review_state"], data["is_active"]) == ("needs_review", False)
    assert data["provenance"]["edited"] is True and "review" not in data["provenance"]

    again = await async_client.put(f"{URL}/{row.id}", headers=admin_headers, json={"is_active": True})
    assert again.status_code == 422


@pytest.mark.asyncio
async def test_editing_and_activating_in_one_request_is_refused(async_client, admin_headers, db_session):
    row = await _saved(db_session, _ai_row())
    await _approve(async_client, admin_headers, row)
    response = await async_client.put(f"{URL}/{row.id}", headers=admin_headers,
                                      json={"explanation": "A different reason.", "is_active": True})
    assert response.status_code == 422
    await db_session.refresh(row)
    assert (row.review_state, row.is_active) == ("approved", True)


@pytest.mark.asyncio
async def test_a_change_made_behind_the_apis_back_is_not_drawn(db_session):
    approved = await _saved(db_session, _ai_row(prompt="Never ___ seen such a thing."))
    review.apply_review(approved, decision="approve", reviewer_id="r", reason=None,
                        now=datetime.now(UTC))
    await db_session.commit()
    pool, _ = await exam._section_pool(db_session, "C2")
    assert [q.id for q in pool] == [approved.id]

    approved.options = ["foreseen", "foreseeing", "foresee", "tampered"]
    await db_session.commit()
    pool, _ = await exam._section_pool(db_session, "C2")
    assert pool == []


@pytest.mark.asyncio
async def test_a_human_question_behaves_as_before(async_client, admin_headers, db_session):
    row = await _saved(db_session, QuestionItem(prompt="Pick ___", options=["a", "b"], answer="a",
                                                difficulty_level="B1", is_active=False))
    assert review.is_servable(row)
    on = await async_client.put(f"{URL}/{row.id}", headers=admin_headers, json={"is_active": True, "prompt": "Pick the ___"})
    assert on.status_code == 200 and on.json()["data"]["is_active"] is True
    assert on.json()["data"]["review_state"] is None

    nothing = await async_client.post(f"{URL}/{row.id}/review", headers=admin_headers, json={"decision": "approve"})
    assert nothing.status_code == 409
    assert nothing.json()["error"]["details"]["reason"] == "not_ai_drafted"


@pytest.mark.asyncio
async def test_an_imported_question_waits_for_review_like_a_draft(async_client, admin_headers, admin_user, db_session):
    csv_text = (
        "prompt,question_type,difficulty_level,options,answer,explanation,tags\n"
        '"Had the board ___ the risk, it would have acted.",mcq,C2,'
        '"[""foreseen"",""foreseeing"",""foresee"",""to foresee""]","{""correct"": ""foreseen""}",'
        "Inverted third conditional takes the past participle.,grammar\n"
    )
    done = await async_client.post(f"{URL}/bulk-import", headers=admin_headers,
                                   files={"file": ("bank.csv", csv_text.encode(), "text/csv")})
    assert done.status_code == 200 and done.json()["data"]["created"] == 1, done.json()

    row = (await db_session.execute(select(QuestionItem))).scalar_one()
    assert row.is_active is False and row.review_state == review.NEEDS_REVIEW
    assert row.provenance["origin"] == "csv_import" and row.provenance["imported_by"] == str(admin_user.id)
    assert not review.is_servable(row)

    on = await async_client.put(f"{URL}/{row.id}", headers=admin_headers, json={"is_active": True})
    assert on.status_code == 422

    assert (await _approve(async_client, admin_headers, row)).status_code == 200
    await db_session.refresh(row)
    assert row.is_active and review.is_servable(row)
