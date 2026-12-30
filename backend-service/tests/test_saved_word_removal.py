"""Deleting one saved word ends its reviews and keeps what was earned."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from app.core.learner_time import load_learner_clock
from app.core.security import create_access_token
from app.models.games import XPTransaction
from app.models.learner_state import LearnerConceptState
from app.models.user import User
from app.models.progress import DailyActivity
from app.models.vocabulary import (
    DifficultyLevel,
    PartOfSpeech,
    UserVocabulary,
    VocabularyDeck,
    VocabularyDeckItem,
    VocabularyItem,
    VocabularyReview,
)
from app.routes.challenges import calculate_challenge_progress
from app.services.learner_state import get_due_concepts_for_user


async def _save(db, user, word="harbor", part=PartOfSpeech.NOUN) -> UserVocabulary:
    item = VocabularyItem(
        word=word, definition=f"{word} as a {part.value}", part_of_speech=part, difficulty_level=DifficultyLevel.B1
    )
    db.add(item)
    await db.flush()
    saved = UserVocabulary(
        user_id=user.id, vocabulary_id=item.id, next_review_date=datetime.now(UTC) - timedelta(days=1)
    )
    db.add(saved)
    await db.commit()
    return saved


async def _count(db, model) -> int:
    return await db.scalar(select(func.count()).select_from(model))


async def test_the_card_its_reviews_and_deck_places_go_and_the_xp_stays(
    async_client, auth_headers, db_session, test_user
):
    saved, kept = await _save(db_session, test_user), await _save(db_session, test_user, "anchor")
    saved_id, user_id = saved.id, test_user.id
    deck = VocabularyDeck(user_id=user_id, name="Sea")
    db_session.add(deck)
    await db_session.flush()
    db_session.add(VocabularyDeckItem(deck_id=deck.id, user_vocabulary_id=saved_id))
    await db_session.commit()
    reviewed = await async_client.post(
        f"/api/v1/vocabulary/review/{saved_id}", json={"quality": 4, "time_spent_ms": 3000}, headers=auth_headers
    )
    assert reviewed.json()["xp_awarded"] > 0, reviewed.text
    await db_session.refresh(test_user)
    earned = test_user.total_xp

    response = await async_client.delete(f"/api/v1/vocabulary/collection/{saved_id}", headers=auth_headers)
    assert response.status_code == 200, response.text
    assert (await db_session.scalars(select(UserVocabulary.id))).all() == [kept.id]
    assert (await _count(db_session, VocabularyReview), await _count(db_session, VocabularyDeckItem)) == (0, 0)
    assert await _count(db_session, VocabularyItem) == 2, "the dictionary entry is shared"
    await db_session.refresh(test_user)
    assert test_user.total_xp == earned
    assert await _count(db_session, XPTransaction) == 1
    later = datetime.now(UTC) + timedelta(days=400)
    assert await get_due_concepts_for_user(db_session, user_id, now=later) == []
    again = await async_client.delete(f"/api/v1/vocabulary/collection/{saved_id}", headers=auth_headers)
    assert again.status_code == 404


async def test_the_concept_stays_scheduled_while_another_sense_is_saved(
    async_client, auth_headers, db_session, test_user
):
    noun = await _save(db_session, test_user)
    verb = await _save(db_session, test_user, part=PartOfSpeech.VERB)
    now = datetime.now(UTC)
    db_session.add(LearnerConceptState(user_id=test_user.id, concept_id="vocab:harbor", next_review_at=now))
    await db_session.commit()
    later = now + timedelta(days=1)
    for saved_id, due in ((noun.id, 1), (verb.id, 0)):
        assert (
            await async_client.delete(f"/api/v1/vocabulary/collection/{saved_id}", headers=auth_headers)
        ).status_code == 200
        assert len(await get_due_concepts_for_user(db_session, test_user.id, now=later)) == due


async def test_nobody_else_can_delete_it(async_client, db_session, test_user):
    saved = await _save(db_session, test_user)
    other = User(id=uuid.uuid4(), email="other@gmail.com", username="other", hashed_password="x", is_active=True)
    db_session.add(other)
    await db_session.commit()
    headers = {"Authorization": f"Bearer {create_access_token(data={'sub': str(other.id)})}"}
    path = f"/api/v1/vocabulary/collection/{saved.id}"
    assert (await async_client.delete(path, headers=headers)).status_code == 404
    assert await _count(db_session, UserVocabulary) == 1


async def _review(client, headers, saved_id, minutes=10):
    response = await client.post(
        f"/api/v1/vocabulary/review/{saved_id}",
        json={"quality": 4, "time_spent_ms": minutes * 60_000}, headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()["xp_awarded"]


async def test_deleting_and_saving_again_pays_no_second_review_and_invents_no_time(
    async_client, auth_headers, db_session, test_user
):
    user_id = test_user.id
    first = await _save(db_session, test_user)
    item_id = first.vocabulary_id
    paid = [await _review(async_client, auth_headers, first.id)]
    saved_id = first.id
    for _ in range(2):
        gone = await async_client.delete(f"/api/v1/vocabulary/collection/{saved_id}", headers=auth_headers)
        assert gone.status_code == 200
        again = UserVocabulary(
            user_id=user_id, vocabulary_id=item_id, next_review_date=datetime.now(UTC) - timedelta(days=1)
        )
        db_session.add(again)
        await db_session.commit()
        saved_id = again.id
        paid.append(await _review(async_client, auth_headers, saved_id))
    assert paid[0] > 0 and paid[1:] == [0, 0]
    assert await db_session.scalar(select(func.sum(DailyActivity.study_time_minutes))) == 10
    # A word reviewed today still counts toward the quest after its card is gone, once.
    quest = {"id": "review_vocab", "category": "vocabulary"}
    today = (await load_learner_clock(db_session, user_id)).today
    assert await calculate_challenge_progress(db_session, user_id, quest, today) == 1


async def test_another_sense_of_a_reviewed_word_is_still_a_new_card(
    async_client, auth_headers, db_session, test_user
):
    noun = await _save(db_session, test_user)
    verb = await _save(db_session, test_user, part=PartOfSpeech.VERB)
    ids = noun.id, verb.id
    assert [await _review(async_client, auth_headers, i) > 0 for i in ids] == [True, True]


async def test_the_review_quest_counts_each_word_once(async_client, auth_headers, db_session, test_user):
    user_id = test_user.id
    harbor, anchor = await _save(db_session, test_user), await _save(db_session, test_user, "anchor")
    for saved_id in (harbor.id, harbor.id, harbor.id, anchor.id):
        await _review(async_client, auth_headers, saved_id)
    today = (await load_learner_clock(db_session, user_id)).today
    for quest_id in ("review_vocab", "review_flashcards"):
        quest = {"id": quest_id, "category": "vocabulary"}
        assert await calculate_challenge_progress(db_session, user_id, quest, today) == 2
