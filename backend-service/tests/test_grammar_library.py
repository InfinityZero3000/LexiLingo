"""Learners read published grammar lessons only, and a placeholder cannot be published."""

import pytest
from sqlalchemy import select

from app.core.cefr import CEFR_LEVELS
from app.models.content import GrammarItem
from app.models.rbac import AuditLog
from app.services.grammar_library import (
    add_vietnamese,
    ensure_publishable,
    fill_drafts,
    load_drafts,
    publish_problems,
    publish_reviewed,
)

API = "/api/v1/grammar"
EXAMPLES = ["She works here.", "Do you work here?", "He does not work here."]


async def _lesson(db, title="Present simple", level="A1", published=True, **fields) -> GrammarItem:
    lesson = GrammarItem(
        title=title, level=level, topic="Tenses", summary="Habits and facts.",
        content="Use the present simple for habits. " * 8, examples=EXAMPLES, is_published=published, **fields,
    )
    db.add(lesson)
    await db.commit()
    return lesson


async def _titles(client, headers, query="") -> list[str]:
    response = await client.get(f"{API}{query}", headers=headers)
    assert response.status_code == 200, response.text
    return [item["title"] for item in response.json()["data"]["items"]]


async def test_only_published_lessons_are_listed_and_read(async_client, auth_headers, db_session):
    shown = await _lesson(db_session)
    draft = await _lesson(db_session, "Draft", published=False)
    retired = await _lesson(db_session, "Retired", is_active=False)
    assert await _titles(async_client, auth_headers) == ["Present simple"]
    body = (await async_client.get(f"{API}/{shown.id}", headers=auth_headers)).json()["data"]
    assert body["examples"] == EXAMPLES and body["content"]
    for hidden in (draft, retired):
        assert (await async_client.get(f"{API}/{hidden.id}", headers=auth_headers)).status_code == 404
    assert (await async_client.get(API)).status_code == 401


async def test_filter_search_and_paging(async_client, auth_headers, db_session):
    await _lesson(db_session)
    await _lesson(db_session, "Past simple", "A2")
    await _lesson(db_session, "Used to", "B1")
    assert await _titles(async_client, auth_headers, "?level=A2") == ["Past simple"]
    assert await _titles(async_client, auth_headers, "?q=SIMPLE") == ["Present simple", "Past simple"]
    assert await _titles(async_client, auth_headers, "?q=%25") == []
    assert await _titles(async_client, auth_headers, "?limit=1&offset=2") == ["Used to"]
    data = (await async_client.get(f"{API}?level=A2", headers=auth_headers)).json()["data"]
    assert data["levels"] == ["A1", "A2", "B1"] and data["total"] == 1
    assert (await async_client.get(f"{API}?level=Z9", headers=auth_headers)).status_code == 422


def test_a_placeholder_cannot_be_published():
    seeded = GrammarItem(
        title="Past Simple", level="A2", summary=None, is_published=True,
        content="Explanation and guided examples for Past Simple.", examples=["Example sentence for Past Simple."],
    )
    assert len(publish_problems(seeded)) == 3
    with pytest.raises(Exception) as refused:
        ensure_publishable(seeded)
    assert refused.value.status_code == 422
    ready = GrammarItem(**load_drafts()[0], is_active=False)
    assert publish_problems(ready) == ["switch the lesson on"]
    seeded.is_published = False
    ensure_publishable(seeded)


def test_every_written_draft_is_complete():
    drafts = load_drafts()
    assert len({(d["level"], d["title"]) for d in drafts}) == len(drafts) >= 24
    for draft in drafts:
        assert publish_problems(GrammarItem(**draft)) == [], draft["title"]
        assert len(draft["summary"]) <= 500 and draft["level"] in CEFR_LEVELS


async def test_drafts_fill_placeholders_and_leave_written_lessons_alone(db_session):
    for title in ("Past Simple", "Comparatives"):
        db_session.add(GrammarItem(title=title, level="A2", content=f"Explanation and guided examples for {title}.", is_active=False))
    mine = GrammarItem(title="Superlatives", level="A2", content="My own text.")
    db_session.add(mine)
    await db_session.commit()

    done = await fill_drafts(db_session)
    await db_session.commit()
    assert done["filled"] == ["A2 Past Simple", "A2 Comparatives"] and done["kept"] == ["A2 Superlatives"]
    rows = list(await db_session.scalars(select(GrammarItem)))
    assert len(rows) == len(load_drafts()) and not any(row.is_published for row in rows)
    assert mine.content == "My own text."
    assert all(row.is_active for row in rows), "a filled lesson must be readable once published"
    again = await fill_drafts(db_session)
    assert not again["added"] and not again["filled"]


async def test_only_the_reviewed_text_is_published_and_the_review_is_recorded(async_client, auth_headers, db_session):
    await fill_drafts(db_session)
    drafts = load_drafts()
    edited = await db_session.scalar(select(GrammarItem).where(GrammarItem.title == drafts[1]["title"]))
    edited.content += " Not reviewed."
    await db_session.commit()

    published = await publish_reviewed(db_session, "two AI reviewers")
    await db_session.commit()
    assert len(published) == len(drafts) - 1 and not edited.is_published
    rows = list(await db_session.scalars(select(AuditLog).where(AuditLog.action == "grammar_publish")))
    assert len(rows) == len(published)
    assert all(row.user_id is None and "two AI reviewers" in row.details for row in rows)
    assert await publish_reviewed(db_session, "two AI reviewers") == []

    shown = await _titles(async_client, auth_headers, "?level=A1")
    assert shown == [d["title"] for d in drafts if d["level"] == "A1" and d["title"] != edited.title]
    await _lesson(db_session, "A lesson of my own")
    assert (await _titles(async_client, auth_headers, "?level=A1"))[-1] == "A lesson of my own"


def test_every_beginner_lesson_has_a_vietnamese_summary():
    for draft in load_drafts():
        text = draft.get("summary_vi") or ""
        assert bool(text) == (draft["level"] in ("A1", "A2")), draft["title"]
        assert not text or ("**Lỗi hay gặp:**" in text and text.count("*") % 2 == 0), draft["title"]


async def test_vietnamese_reaches_published_lessons_once_and_only_for_unchanged_english(
    async_client, auth_headers, db_session
):
    await fill_drafts(db_session)
    drafts = [d for d in load_drafts() if d.get("summary_vi")]
    rows = {row.title: row for row in await db_session.scalars(select(GrammarItem))}
    for row in rows.values():
        row.summary_vi, row.is_published = None, True
    shown, edited, mine = (rows[d["title"]] for d in drafts[:3])
    edited.content += " Changed since."
    mine.summary_vi = "Bản của giáo viên."
    await db_session.commit()

    done = await add_vietnamese(db_session, "two readers")
    await db_session.commit()
    assert len(done) == len(drafts) - 2
    assert edited.summary_vi is None and mine.summary_vi == "Bản của giáo viên."
    body = (await async_client.get(f"{API}/{shown.id}", headers=auth_headers)).json()["data"]
    assert body["summary_vi"] == drafts[0]["summary_vi"]
    logs = list(await db_session.scalars(select(AuditLog).where(AuditLog.action == "grammar_summary_vi")))
    assert len(logs) == len(done)
    assert await add_vietnamese(db_session, "two readers") == []
    assert await _titles(async_client, auth_headers, "?q=hiện tại đơn") != []
