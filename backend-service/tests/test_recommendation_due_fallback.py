"""A ranker outage must not hide due reviews behind an abundant course catalog."""

from datetime import UTC, datetime, timedelta

import pytest

from app.models.course import Course
from app.models.vocabulary import (
    DifficultyLevel,
    PartOfSpeech,
    UserVocabulary,
    VocabularyItem,
    VocabularyStatus,
)

pytestmark = pytest.mark.asyncio


async def test_degraded_recommendations_prioritize_oldest_due_reviews_and_filter_archived(
    async_client, db_session, auth_headers, test_user, monkeypatch
):
    monkeypatch.delenv("AI_ADMIN_API_KEY", raising=False)
    db_session.add_all([
        Course(title=f"Published course {index}", language="en", level="A1", is_published=True)
        for index in range(10)
    ])
    now = datetime.now(UTC)
    # Insert newest first so that preserving the review queue's order matters.
    definitions = [
        ("recent-due", "A recently due word", 1, VocabularyStatus.LEARNING),
        ("oldest-due", "The oldest due word", 5, VocabularyStatus.REVIEWING),
        ("archived-due", "An archived word", 9, VocabularyStatus.ARCHIVED),
        ("placeholder-due", "#N/A", 10, VocabularyStatus.LEARNING),
    ]
    ids = {}
    for word, definition, days_ago, status in definitions:
        item = VocabularyItem(
            word=word, definition=definition, part_of_speech=PartOfSpeech.NOUN,
            difficulty_level=DifficultyLevel.A1,
        )
        db_session.add(item)
        await db_session.flush()
        ids[word] = str(item.id)
        db_session.add(UserVocabulary(
            user_id=test_user.id, vocabulary_id=item.id, status=status,
            next_review_date=now - timedelta(days=days_ago),
        ))
    await db_session.commit()

    response = await async_client.get(
        "/api/v1/recommendations?surface=home&limit=3", headers=auth_headers
    )
    assert response.status_code == 200, response.text
    body = response.json()["data"]
    assert body["degraded"] is True
    items = body["items"]
    assert [item["item_id"] for item in items[:2]] == [ids["oldest-due"], ids["recent-due"]]
    assert all(item["item_type"] == "vocab" and item["payload"]["is_due"] for item in items[:2])
    assert items[2]["item_type"] == "course"
    returned_ids = {item["item_id"] for item in items}
    assert ids["archived-due"] not in returned_ids
    assert ids["placeholder-due"] not in returned_ids


async def test_degraded_recommendations_with_no_due_reviews_still_return_available_courses(
    async_client, db_session, auth_headers, test_user, monkeypatch
):
    monkeypatch.delenv("AI_ADMIN_API_KEY", raising=False)
    course = Course(title="Available course", language="en", level="A1", is_published=True)
    db_session.add(course)
    await db_session.commit()
    response = await async_client.get(
        "/api/v1/recommendations?surface=home&limit=1", headers=auth_headers
    )
    assert response.status_code == 200, response.text
    body = response.json()["data"]
    assert body["degraded"] is True
    assert [(item["item_type"], item["item_id"]) for item in body["items"]] == [("course", str(course.id))]
