"""A word one learner saves is theirs; nobody else is offered it."""

import pytest
from sqlalchemy import select

from app.core.security import create_access_token
from app.models.user import User
from app.models.vocabulary import VocabularyItem


@pytest.mark.asyncio
async def test_a_saved_word_is_not_offered_to_other_learners(
    async_client, db_session, test_user, auth_headers
):
    saved = await async_client.post(
        "/api/v1/vocabulary/collection/quick-save",
        headers=auth_headers,
        json={"word": "zzprivate", "definition": "text only its author chose"},
    )
    assert saved.status_code in (200, 201), saved.text
    item = await db_session.scalar(select(VocabularyItem).where(VocabularyItem.word == "zzprivate"))
    assert item.content_status == "user"

    other = User(email="other@example.com", username="other", hashed_password="x", is_active=True)
    db_session.add(other)
    await db_session.commit()
    headers = {"Authorization": f"Bearer {create_access_token({'sub': str(other.id)})}"}

    for path in (
        "/api/v1/vocabulary/study",
        "/api/v1/vocabulary/items",
        "/api/v1/vocabulary/items?search=zzprivate",
        "/api/v1/recommendations?surface=vocab&limit=10",
    ):
        response = await async_client.get(f"{path}", headers=headers)
        assert response.status_code == 200, (path, response.text)
        assert "zzprivate" not in response.text, path
    for path in ("/api/v1/vocabulary/word-of-day", "/api/v1/vocabulary/word-of-day/me"):
        response = await async_client.get(path, headers=headers)
        assert "zzprivate" not in response.text, path

    # Its author still reviews it.
    mine = await async_client.get("/api/v1/vocabulary/collection", headers=auth_headers)
    assert "zzprivate" in mine.text
