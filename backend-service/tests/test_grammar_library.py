"""Learners read published grammar lessons only, and a placeholder cannot be published."""

import pytest

from app.models.content import GrammarItem
from app.services.grammar_library import ensure_publishable, publish_problems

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
    seeded.is_published = False
    ensure_publishable(seeded)
