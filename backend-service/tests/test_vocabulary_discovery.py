"""Discovery operates on reviewable catalogue words and durable learner exclusions."""
import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import func, select

from app.core.config import settings
from app.models.product_event import ProductEvent
from app.models.user import User, UserDevice
from app.models.vocabulary import (
    DifficultyLevel,
    PartOfSpeech,
    UserVocabulary,
    VocabularyDailyWord,
    VocabularyFeedback,
    VocabularyItem,
)
from app.services.vocabulary_discovery import fresh_vocabulary, personalized_word_of_day

pytestmark = pytest.mark.asyncio
PROFILE = {"level": "B1", "allow_stretch": False}
# Before the learner-day cutover, so a learner without a zone of their own is on UTC.
MORNING = datetime(2026, 12, 1, settings.WORD_OF_DAY_LOCAL_HOUR, 15, tzinfo=UTC)
TODAY = MORNING.date()


def _word(word, level="B1", **kw):
    return VocabularyItem(
        word=word, definition=f"A reviewed definition of {word}",
        part_of_speech=PartOfSpeech.NOUN, difficulty_level=DifficultyLevel(level),
        cefr_source="cefr_j", content_status="trusted", **kw,
    )


async def test_band_pool_filters_before_limit_and_covers_all_normal_levels(db_session, test_user):
    rows = [_word(f"word-{level}-{i}", level) for level in ("A1", "A2", "B1", "B2", "C1", "C2") for i in range(25)]
    db_session.add_all(rows)
    await db_session.commit()
    for level in ("A1", "A2", "B1", "B2", "C1", "C2"):
        profile = {"level": level}
        result = await fresh_vocabulary(db_session, test_user.id, profile, 10)
        from app.services.rec_policy import quotas
        actual = {band: sum(item.difficulty_level.value == band for item in result) for band in quotas(profile, 10)}
        assert actual == quotas(profile, 10)
        assert len(result) == 10

    # More than the former prefilter limit are already saved; eligible words
    # still reach the candidate pool because exclusion occurs inside SQL.
    for item in rows:
        if item.difficulty_level == DifficultyLevel.B1:
            db_session.add(UserVocabulary(user_id=test_user.id, vocabulary_id=item.id))
    extra = [_word(f"new-b1-{i}", usage_frequency=0) for i in range(6)]
    db_session.add_all(extra)
    await db_session.commit()
    result = await fresh_vocabulary(db_session, test_user.id, PROFILE, 10)
    assert {item.id for item in result if item.difficulty_level == DifficultyLevel.B1} == {item.id for item in extra}


async def test_known_skip_impressions_and_saved_are_not_discoverable(db_session, test_user):
    now = datetime.now(UTC)
    words = {name: _word(name) for name in (
        "known", "skipped", "impressed", "saved", "expired-skip", "expired-impression", "eligible"
    )}
    words["basic"] = _word("where")
    words["untrusted"] = _word("untrusted")
    words["untrusted"].content_status = "unverified"
    words["frequency"] = _word("frequency")
    words["frequency"].cefr_source = "frequency"
    words["placeholder"] = _word("placeholder")
    words["placeholder"].definition = "#N/A"
    words["homograph"] = _word(" SAVED ")
    db_session.add_all(words.values())
    await db_session.flush()
    db_session.add_all([
        VocabularyFeedback(user_id=test_user.id, vocabulary_id=words["known"].id, action="known", updated_at=now - timedelta(days=100)),
        VocabularyFeedback(user_id=test_user.id, vocabulary_id=words["skipped"].id, action="skip", updated_at=now - timedelta(days=29)),
        VocabularyFeedback(user_id=test_user.id, vocabulary_id=words["expired-skip"].id, action="skip", updated_at=now - timedelta(days=31)),
        UserVocabulary(user_id=test_user.id, vocabulary_id=words["saved"].id),
    ])
    for name, days in (("impressed", 6), ("expired-impression", 8)):
        db_session.add(ProductEvent(
            event_id=uuid.uuid4(), user_id=test_user.id, event_name="content_interaction", source="home",
            properties={"item_type": "vocab", "item_id": str(words[name].id), "action": "impression"},
            client_timestamp=now - timedelta(days=days), created_at=now - timedelta(days=days),
        ))
    db_session.add(ProductEvent(
        event_id=uuid.uuid4(), user_id=test_user.id, event_name="content_interaction", source="home",
        properties={"item_type": "vocab", "item_id": "not-a-uuid", "action": "impression"},
        client_timestamp=now, created_at=now,
    ))
    await db_session.commit()
    result = await fresh_vocabulary(db_session, test_user.id, PROFILE)
    words_found = [item.word for item in result]
    # Unreviewed words fill the pool too, after the reviewed ones.
    assert set(words_found) == {"expired-skip", "expired-impression", "eligible", "untrusted", "frequency"}
    assert words_found[-1] == "untrusted"


async def test_daily_assignment_is_stable_and_does_not_create_saved_words(db_session, test_user):
    db_session.add_all([_word(f"daily-{i}") for i in range(10)])
    await db_session.commit()
    first = await personalized_word_of_day(db_session, test_user.id, PROFILE, day=TODAY)
    await db_session.commit()
    second = await personalized_word_of_day(db_session, test_user.id, PROFILE, day=TODAY)
    assert first.id == second.id
    assert await db_session.scalar(select(func.count()).select_from(VocabularyDailyWord)) == 1
    assert await db_session.scalar(select(func.count()).select_from(ProductEvent)) == 1
    assert await db_session.scalar(select(func.count()).select_from(UserVocabulary)) == 0
    assert first.id not in {item.id for item in await fresh_vocabulary(db_session, test_user.id, PROFILE)}


async def test_personal_daily_endpoint_returns_raw_word_and_requires_auth(async_client, db_session, test_user, auth_headers, monkeypatch):
    monkeypatch.setattr(settings, "RECSYS_ROLLOUT_PERCENT", 100)
    test_user.level = "B1"
    tags = {"source": "anki_5000", "anki_tags": ["Travel", "travel", "daily_life"]}
    item = _word("personal-day", tags=tags)
    db_session.add(item)
    await db_session.commit()
    unauthenticated = await async_client.get("/api/v1/vocabulary/word-of-day/me")
    assert unauthenticated.status_code == 401
    response = await async_client.get("/api/v1/vocabulary/word-of-day/me", headers=auth_headers)
    assert response.status_code == 200, response.text
    assert response.json()["word"] == "personal-day"
    assert "data" not in response.json()
    assert response.json()["tags"] == ["anki_5000", "travel", "daily"]
    retry = await async_client.get("/api/v1/vocabulary/word-of-day/me", headers=auth_headers)
    assert retry.json() == response.json()
    await db_session.refresh(item)
    assert item.tags == tags
    assert await db_session.scalar(select(func.count()).select_from(VocabularyDailyWord)) == 1
    assert await db_session.scalar(select(func.count()).select_from(ProductEvent)) == 1


async def test_failed_daily_response_validation_does_not_commit(db_session, test_user, monkeypatch):
    from pydantic import ValidationError

    from app.routes.vocabulary import get_personal_word_of_day

    monkeypatch.setattr(settings, "RECSYS_ROLLOUT_PERCENT", 100)
    test_user.level = "B1"
    # Legacy JSON is not constrained to a dictionary in the database.
    db_session.add(_word("invalid-translation", translation=["not a dictionary"]))
    await db_session.commit()
    with pytest.raises(ValidationError):
        await get_personal_word_of_day(current_user=test_user, db=db_session)
    await db_session.rollback()  # get_db rolls back failed requests
    assert await db_session.scalar(select(func.count()).select_from(VocabularyDailyWord)) == 0
    assert await db_session.scalar(select(func.count()).select_from(ProductEvent)) == 0


async def test_daily_assignment_rolls_over_on_next_utc_day(db_session, test_user):
    db_session.add_all([_word("day-one"), _word("day-two")])
    await db_session.commit()
    today = datetime.now(UTC).date()
    first = await personalized_word_of_day(db_session, test_user.id, PROFILE, day=today)
    await db_session.commit()
    second = await personalized_word_of_day(db_session, test_user.id, PROFILE, day=today + timedelta(days=1))
    assert first.id != second.id
    assert await db_session.scalar(select(func.count()).select_from(VocabularyDailyWord)) == 2


async def test_enabled_learner_does_not_get_automatic_starter_enrollment(db_session, test_user, monkeypatch):
    from app.crud.vocabulary import vocabulary_crud
    monkeypatch.setattr(settings, "RECSYS_ROLLOUT_PERCENT", 100)
    db_session.add(_word("starter", tags=["basic_200", "daily"]))
    await db_session.commit()
    await vocabulary_crud.ensure_basic_words_for_user(db_session, test_user)
    assert test_user.has_seeded_basic_words is False
    assert await db_session.scalar(select(func.count()).select_from(UserVocabulary)) == 0


async def test_personal_push_uses_same_daily_id_and_batches_by_word_language(db_session, test_user, monkeypatch):
    from app.services.push_notification_service import PushNotificationService
    from app.tasks.content_prefetch import send_word_of_day_notification
    monkeypatch.setattr(settings, "RECSYS_ROLLOUT_PERCENT", 100)
    test_user.level = "B1"
    second = User(email="second-daily@example.com", username="second-daily", hashed_password="unused", is_active=True, native_language="vi", level="B1")
    db_session.add_all([second, _word("shared-daily")])
    await db_session.flush()
    for user, tokens in ((test_user, ("a", "b")), (second, ("c",))):
        for token in tokens:
            db_session.add(UserDevice(user_id=user.id, device_id=f"daily-{token}", device_type="android", fcm_token=token))
    await db_session.commit()
    calls = []
    async def capture(self, **kwargs):
        calls.append(kwargs)
        return True
    monkeypatch.setattr(PushNotificationService, "send_word_of_day", capture)
    result = await send_word_of_day_notification(db_session, MORNING)
    assert result["sent"] == 3
    assert len(calls) == 1
    assert set(calls[0]["tokens"]) == {"a", "b", "c"}
    selected = await personalized_word_of_day(db_session, test_user.id, PROFILE, day=TODAY)
    assert calls[0]["vocabulary_id"] == str(selected.id)


async def test_revoked_daily_assignment_is_not_returned(db_session, test_user):
    item = _word("revocable")
    db_session.add(item)
    await db_session.commit()
    selected = await personalized_word_of_day(db_session, test_user.id, PROFILE, day=TODAY)
    await db_session.commit()
    assert selected.id == item.id
    item.definition = "#N/A"
    await db_session.commit()
    assert await personalized_word_of_day(db_session, test_user.id, PROFILE, day=TODAY) is None


async def test_push_is_claimed_once_and_honors_explicit_opt_out(db_session, test_user, monkeypatch):
    from app.models.reminder import UserReminderPreference
    from app.services.push_notification_service import PushNotificationService
    from app.tasks.content_prefetch import send_word_of_day_notification

    monkeypatch.setattr(settings, "RECSYS_ROLLOUT_PERCENT", 100)
    test_user.level = "B1"
    opted_out = User(email="no-push@example.com", username="no-push", hashed_password="unused", is_active=True, level="B1")
    db_session.add_all([opted_out, _word("once-daily")])
    await db_session.flush()
    db_session.add(UserReminderPreference(user_id=opted_out.id, push_enabled=False))
    for user, token in ((test_user, "allowed"), (opted_out, "blocked")):
        db_session.add(UserDevice(user_id=user.id, device_id=f"once-{token}", device_type="android", fcm_token=token))
    await db_session.commit()
    calls = []
    async def capture(self, **kwargs):
        calls.append(kwargs)
        return True
    monkeypatch.setattr(PushNotificationService, "send_word_of_day", capture)
    assert (await send_word_of_day_notification(db_session, MORNING))["sent"] == 1
    assert (await send_word_of_day_notification(db_session, MORNING))["sent"] == 0
    assert len(calls) == 1
    assert calls[0]["tokens"] == ["allowed"]


@pytest.mark.parametrize("order", [(0, 100), (100, 0)])
async def test_a_learner_gets_one_word_a_day_whichever_kind_comes_first(db_session, test_user, monkeypatch, order):
    from app.models.user import UserDevice
    from app.services.push_notification_service import PushNotificationService
    from app.tasks.content_prefetch import send_word_of_day_notification

    db_session.add_all([_word("harbor"), UserDevice(
        user_id=test_user.id, device_id="one", device_type="android", fcm_token="one-token")])
    test_user.level = "B1"
    await db_session.commit()
    monkeypatch.setattr(PushNotificationService, "send_word_of_day", AsyncMock(return_value=True))
    sent = []
    for hour, rollout in enumerate(order):
        monkeypatch.setattr(settings, "RECSYS_ROLLOUT_PERCENT", rollout)
        sent.append((await send_word_of_day_notification(db_session, MORNING + timedelta(hours=hour)))["sent"])
    assert sent == [1, 0]


@pytest.mark.parametrize("rollout", [0, 100])
@pytest.mark.parametrize(("hours", "sent"), [(-1, 0), (0, 1), (2, 1), (3, 0)])
async def test_a_late_word_of_the_day_run_still_reaches_the_morning(
    db_session, test_user, monkeypatch, hours, sent, rollout
):
    from app.models.user import UserDevice
    from app.services.push_notification_service import PushNotificationService
    from app.tasks.content_prefetch import send_word_of_day_notification

    db_session.add_all([_word("morning"), UserDevice(
        user_id=test_user.id, device_id="late", device_type="android", fcm_token="late-token")])
    monkeypatch.setattr(settings, "RECSYS_ROLLOUT_PERCENT", rollout)
    test_user.level = "B1"
    await db_session.commit()

    async def ok(self, **_kwargs):
        return True
    monkeypatch.setattr(PushNotificationService, "send_word_of_day", ok)
    assert (await send_word_of_day_notification(db_session, MORNING + timedelta(hours=hours)))["sent"] == sent


async def test_simultaneous_daily_requests_commit_one_assignment_and_impression(db_engine, db_session, test_user):
    import asyncio

    from sqlalchemy.ext.asyncio import async_sessionmaker

    db_session.add_all([_word(f"concurrent-day-{i}") for i in range(8)])
    await db_session.commit()
    sessions = async_sessionmaker(db_engine, expire_on_commit=False)
    ready = asyncio.Barrier(2)
    async def choose():
        async with sessions() as session:
            await ready.wait()
            item = await personalized_word_of_day(session, test_user.id, PROFILE, day=TODAY)
            await session.commit()
            return item.id
    chosen = await asyncio.wait_for(asyncio.gather(choose(), choose()), timeout=10)
    assert chosen[0] == chosen[1]
    assert await db_session.scalar(select(func.count()).select_from(VocabularyDailyWord)) == 1
    assert await db_session.scalar(select(func.count()).select_from(ProductEvent)) == 1


async def test_mastered_learner_concepts_are_excluded_before_limit(db_session, test_user):
    from app.models.learner_state import LearnerConceptState

    words = [_word(f"mastered word {i}", usage_frequency=100) for i in range(45)]
    eligible = _word("next new word", usage_frequency=1)
    db_session.add_all([*words, eligible])
    db_session.add_all([LearnerConceptState(
        user_id=test_user.id, concept_id=f"vocab:mastered_word_{i}", mastery_probability=0.9,
    ) for i in range(45)])
    await db_session.commit()
    assert [item.id for item in await fresh_vocabulary(db_session, test_user.id, PROFILE, 1)] == [eligible.id]


@pytest.mark.parametrize("outcome,expected_calls", [(False, 2), (None, 1)])
async def test_daily_push_retry_only_on_definite_failure(
    db_session, test_user, monkeypatch, outcome, expected_calls
):
    from app.services.push_notification_service import PushNotificationService
    from app.tasks.content_prefetch import send_word_of_day_notification

    monkeypatch.setattr(settings, "RECSYS_ROLLOUT_PERCENT", 100)
    test_user.level = "B1"
    db_session.add_all([_word("retry"), UserDevice(
        user_id=test_user.id, device_id="retry", device_type="android", fcm_token="token"
    )])
    await db_session.commit()
    send = AsyncMock(side_effect=[outcome, True])
    monkeypatch.setattr(PushNotificationService, "send_word_of_day", send)
    for _ in range(3):
        await send_word_of_day_notification(db_session, MORNING)
    assert send.await_count == expected_calls


async def test_topic_pool_keeps_only_the_tagged_words_and_shuffles_by_learner(db_session, test_user):
    tagged = [_word(f"trip{i:02d}", tags={"topic": ["Travel"]}) for i in range(12)]
    db_session.add_all([*tagged, _word("ledger", tags=["business"])])
    await db_session.commit()

    result = await fresh_vocabulary(db_session, test_user.id, PROFILE, 12, tag="travel")

    assert sorted(item.word for item in result) == [item.word for item in tagged]
    assert [item.word for item in result] != [item.word for item in tagged]
    again = await fresh_vocabulary(db_session, test_user.id, PROFILE, 12, tag="travel")
    assert [item.id for item in again] == [item.id for item in result]
    assert await fresh_vocabulary(db_session, test_user.id, PROFILE, 12, tag="food") == []


async def test_the_daily_push_waits_for_each_learners_own_morning(db_session, test_user, monkeypatch):
    from app.services.push_notification_service import PushNotificationService
    from app.tasks.content_prefetch import send_word_of_day_notification

    monkeypatch.setattr(settings, "RECSYS_ROLLOUT_PERCENT", 100)
    test_user.level = "B1"
    test_user.timezone, test_user.previous_timezone = "Asia/Ho_Chi_Minh", "UTC"
    test_user.timezone_effective_at = datetime(2026, 1, 1, tzinfo=UTC)
    db_session.add_all([_word("morning"), UserDevice(
        user_id=test_user.id, device_id="m", device_type="android", fcm_token="token"
    )])
    await db_session.commit()
    monkeypatch.setattr(PushNotificationService, "send_word_of_day", AsyncMock(return_value=True))
    sent = [
        (await send_word_of_day_notification(db_session, datetime(2026, 12, 1, hour, tzinfo=UTC)))["sent"]
        for hour in range(24)
    ]
    assert [hour for hour, count in enumerate(sent) if count] == [1], "08:00 in Vietnam is 01:00 UTC"
