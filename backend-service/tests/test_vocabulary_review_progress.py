"""Daily review progress measures unique reviewed words, independently of the queue."""

from datetime import UTC, date, datetime, time, timedelta

import pytest

from app.crud.vocabulary import vocabulary_crud
from app.models.user import User
from app.models.vocabulary import (
    DifficultyLevel,
    PartOfSpeech,
    UserVocabulary,
    VocabularyItem,
    VocabularyReview,
)

pytestmark = pytest.mark.asyncio


async def _words(db, user, count):
    result = []
    for index in range(count):
        word = VocabularyItem(
            word=f"progress-{index}", definition=f"A meaningful definition {index}",
            part_of_speech=PartOfSpeech.NOUN, difficulty_level=DifficultyLevel.A1,
        )
        db.add(word)
        await db.flush()
        owned = UserVocabulary(
            user_id=user.id, vocabulary_id=word.id,
            next_review_date=datetime.now(UTC) - timedelta(days=1),
        )
        db.add(owned)
        result.append(owned)
    user.has_seeded_basic_words = True
    await db.commit()
    return result


def _review(word, when, quality=5):
    return VocabularyReview(user_vocabulary_id=word.id, quality=quality, reviewed_at=when)


async def test_unreviewed_due_queue_starts_at_zero_and_limit_cannot_change_progress(
    async_client, db_session, auth_headers, test_user
):
    await _words(db_session, test_user, 21)
    for limit in (1, 20, 50):
        response = await async_client.get(f"/api/v1/vocabulary/due?limit={limit}", headers=auth_headers)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["total_due"] == 21
        assert body["progress_percentage"] == 0
        assert body["daily_target"] == 20


async def test_progress_counts_distinct_words_not_repeated_reviews_or_remaining_queue(
    async_client, db_session, auth_headers, test_user
):
    words = await _words(db_session, test_user, 5)
    now = datetime.now(UTC)
    db_session.add_all([_review(word, now) for word in words])
    db_session.add_all([_review(words[0], now, quality=0), _review(words[0], now)])
    for word in words:
        word.next_review_date = now + timedelta(days=2)
    await db_session.commit()
    for limit in (1, 50):
        response = await async_client.get(f"/api/v1/vocabulary/due?limit={limit}", headers=auth_headers)
        assert response.status_code == 200, response.text
        assert response.json()["items"] == []
        assert response.json()["total_due"] == 0
        assert response.json()["progress_percentage"] == 25


async def test_progress_is_capped_at_daily_target(async_client, db_session, auth_headers, test_user):
    words = await _words(db_session, test_user, 21)
    db_session.add_all([_review(word, datetime.now(UTC)) for word in words])
    await db_session.commit()
    response = await async_client.get("/api/v1/vocabulary/due", headers=auth_headers)
    assert response.status_code == 200, response.text
    assert response.json()["progress_percentage"] == 100


async def test_review_count_uses_learner_day_bounds_and_isolates_users(db_session, test_user):
    day = date(2026, 12, 14)
    start = datetime.combine(day, time.min, tzinfo=UTC)
    words = await _words(db_session, test_user, 4)
    other = User(email="other-progress@example.com", username="other-progress", hashed_password="unused")
    db_session.add(other)
    await db_session.flush()
    other_word = UserVocabulary(user_id=other.id, vocabulary_id=words[0].vocabulary_id)
    db_session.add(other_word)
    await db_session.flush()
    db_session.add_all([
        _review(words[0], start - timedelta(microseconds=1)),
        _review(words[1], start, quality=0),
        _review(words[1], start + timedelta(hours=1)),
        _review(words[2], start + timedelta(days=1) - timedelta(microseconds=1)),
        _review(words[3], start + timedelta(days=1)),
        _review(other_word, start + timedelta(hours=3)),
    ])
    await db_session.commit()
    one_day = timedelta(days=1)
    assert await vocabulary_crud.count_reviewed_on(db_session, test_user.id, start, start + one_day) == 2
    assert await vocabulary_crud.count_reviewed_on(db_session, other.id, start, start + one_day) == 1
    assert await vocabulary_crud.count_reviewed_on(db_session, test_user.id, start - one_day, start) == 1
    assert await vocabulary_crud.count_reviewed_on(db_session, test_user.id, start + one_day, start + 2 * one_day) == 1


async def test_resave_preserves_utc_schedule_in_non_utc_postgres_session(db_session, test_user):
    from sqlalchemy import text

    word = (await _words(db_session, test_user, 1))[0]
    now = datetime.now(UTC) - timedelta(minutes=1)
    word.next_review_date = now + timedelta(days=1)
    await db_session.commit()
    # CASE expressions must bind the same timestamp type as the column. A
    # timestamptz branch otherwise shifts this naive-UTC column by seven hours.
    await db_session.execute(text("SET LOCAL TIME ZONE 'Asia/Ho_Chi_Minh'"))
    changed = await vocabulary_crud.mark_resaved(db_session, word, now=now)
    assert changed is True
    assert word.next_review_date == now
    assert word.last_resaved_at == now
    assert word.is_due is True
    queued = await vocabulary_crud.get_due_vocabulary(db_session, test_user.id)
    assert [item.id for item in queued] == [word.id]
