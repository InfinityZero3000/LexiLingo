"""A word one learner saves is theirs; nobody else is offered it."""

import pytest
from sqlalchemy import select

from app.core.security import create_access_token
from app.models.user import User
from app.models.games import GameWord
from app.models.vocabulary import UserVocabulary, VocabularyItem
from app.services.game_fsrs_service import record_game_vocab_lapse
from app.services.reference_content import fetch_reference
from app.services.vocabulary_catalog import upsert_vocabulary_batch
from app.services.vocabulary_provenance import invalidate_edited_provenance


@pytest.mark.asyncio
async def test_a_saved_word_is_not_offered_to_other_learners(
    async_client, db_session, test_user, auth_headers
):
    saved = await async_client.post(
        "/api/v1/vocabulary/collection/quick-save",
        headers=auth_headers,
        json={
            "word": "zzprivate",
            "definition": "text only its author chose",
            "translation": "nghia rieng",
        },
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

    # A game miss by someone else must not enrol them in it.
    game_word = GameWord(word="zzprivate", definition="d", cefr_level="A1", category="x")
    db_session.add(game_word)
    await db_session.commit()
    await record_game_vocab_lapse(db_session, user_id=other.id, game_word_id=str(game_word.id))
    assert not await db_session.scalar(
        select(UserVocabulary.id).where(UserVocabulary.user_id == other.id)
    )

    # Nor does it travel with the reference content.
    exported = await fetch_reference(await db_session.connection())
    assert "zzprivate" not in [row["word"] for row in exported["vocabulary_items"]]

    # An admin edit does not publish it.
    item.difficulty_level = "B2"
    invalidate_edited_provenance(item)
    assert item.content_status == "user"

    # An admin rewriting the definition makes it a catalogue word.
    await db_session.commit()
    await db_session.refresh(item)
    item.definition = "an edited definition"
    invalidate_edited_provenance(item)
    assert (item.content_status, item.translation) == ("unverified", None)
    await db_session.rollback()
    await db_session.refresh(item)
    await db_session.refresh(test_user)

    # So does a course that teaches it, with the course's own text.
    await upsert_vocabulary_batch(
        db_session,
        [{"word": "zzprivate", "part_of_speech": "noun", "definition": "the course text"}],
    )
    await db_session.commit()
    await db_session.refresh(item)
    assert (item.content_status, item.definition) == ("unverified", "the course text")

    # Its author still reviews it.
    mine = await async_client.get("/api/v1/vocabulary/collection", headers=auth_headers)
    assert "zzprivate" in mine.text
