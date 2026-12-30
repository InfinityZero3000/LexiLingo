"""A learner who turned push off is never pushed to, and dead tokens are forgotten."""

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from firebase_admin import messaging
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.models.reminder import UserReminderPreference
from app.models.user import User, UserDevice
from app.services import nurture_service, push_devices
from app.services.notification_campaign.segmenter import audience_filters, segment_users


async def _user(db, name, *, push=None, email=None) -> User:
    user = User(
        id=uuid.uuid4(), email=email or f"{name}@gmail.com", username=name, hashed_password="x",
        is_active=True, is_verified=True,
    )
    db.add(user)
    await db.flush()
    db.add(UserDevice(user_id=user.id, device_id=f"d-{name}", device_type="android", fcm_token=f"t-{name}"))
    if push is not None:
        db.add(UserReminderPreference(user_id=user.id, push_enabled=push))
    await db.commit()
    return user


async def test_campaigns_skip_push_opt_outs_and_seed_accounts(db_session):
    default = await _user(db_session, "default")
    on = await _user(db_session, "on", push=True)
    off = await _user(db_session, "off", push=False)
    await _user(db_session, "seed", email="seed@lexilingo.test")

    push = await segment_users(
        db_session, audience_type="all", filters=audience_filters("targeted_push", {})
    )
    assert set(push.user_ids) == set(push.fcm_token_map) == {str(default.id), str(on.id)}

    # An inbox message is not a push: the opt-out does not cover it.
    inbox = await segment_users(
        db_session, audience_type="all", filters=audience_filters("in_app_broadcast", {})
    )
    assert set(inbox.user_ids) == {str(default.id), str(on.id), str(off.id)}


@pytest.mark.parametrize("stored", [{}, {"has_fcm_token": True}, {"has_fcm_token": False}])
def test_the_job_type_decides_whether_a_device_is_needed(stored):
    audience = {"filters": {"min_streak": 3, **stored}}
    assert audience_filters("in_app_broadcast", audience) == {"min_streak": 3, "has_fcm_token": False}
    assert audience_filters("targeted_push", audience) == {"min_streak": 3, "has_fcm_token": True}


async def test_nurture_finds_no_token_for_an_opted_out_learner(db_session):
    on = await _user(db_session, "on")
    off = await _user(db_session, "off", push=False)
    assert await nurture_service._tokens(db_session, on.id) == ["t-on"]
    assert await nurture_service._tokens(db_session, off.id) == []


async def test_only_unregistered_tokens_are_forgotten(db_engine, db_session, monkeypatch):
    dead, busy = await _user(db_session, "dead"), await _user(db_session, "busy")
    response = SimpleNamespace(responses=[
        SimpleNamespace(exception=messaging.UnregisteredError("gone")),
        SimpleNamespace(exception=messaging.QuotaExceededError("later")),
        SimpleNamespace(exception=None),
    ])
    tokens = push_devices.unregistered_tokens(["t-dead", "t-busy", "t-ok"], response)
    assert tokens == ["t-dead"]

    monkeypatch.setattr(
        push_devices, "AsyncSessionLocal", async_sessionmaker(db_engine, class_=AsyncSession)
    )
    await push_devices.forget_tokens(tokens)
    assert await nurture_service._tokens(db_session, dead.id) == []
    assert await nurture_service._tokens(db_session, busy.id) == ["t-busy"]


async def test_forgetting_a_token_never_breaks_the_send(monkeypatch):
    monkeypatch.setattr(push_devices, "AsyncSessionLocal", Mock(side_effect=RuntimeError("db down")))
    await push_devices.forget_tokens(["t"])


async def test_word_of_the_day_skips_opt_outs_and_seed_accounts(db_session, monkeypatch):
    from app.models.vocabulary import VocabularyItem
    from app.services.push_notification_service import PushNotificationService
    from app.tasks.content_prefetch import send_word_of_day_notification

    word = VocabularyItem(
        word="river", definition="water that flows", part_of_speech="noun", difficulty_level="A1",
        translation={"vi": "sông"},
    )
    db_session.add(word)
    await db_session.commit()
    await _user(db_session, "on")
    await _user(db_session, "off", push=False)
    await _user(db_session, "seed", email="seed@lexilingo.test")
    monkeypatch.setattr("app.services.word_of_day.word_of_the_day", AsyncMock(return_value=word))
    send = AsyncMock(return_value=True)
    monkeypatch.setattr(PushNotificationService, "send_word_of_day", send)

    morning = datetime(2026, 12, 1, settings.WORD_OF_DAY_LOCAL_HOUR, tzinfo=UTC)
    await send_word_of_day_notification(db_session, morning)
    assert [t for call in send.await_args_list for t in call.kwargs["tokens"]] == ["t-on"]
    # A later hour of the window does not repeat the shared word.
    await send_word_of_day_notification(db_session, morning + timedelta(hours=1))
    assert send.await_count == 1


async def test_the_starter_gift_push_respects_the_opt_out(db_session, monkeypatch):
    from app.models.reward_grant import UserRewardGrant
    from app.services.push_notification_service import PushNotificationService
    from app.services.starter_reward_service import StarterRewardService as Starter

    send = AsyncMock(return_value=True)
    monkeypatch.setattr(PushNotificationService, "send_starter_reward", send)
    for name, push, delivered in (("off", False, False), ("on", None, True)):
        user = await _user(db_session, name, push=push)
        db_session.add(UserRewardGrant(user_id=user.id, reward_key=Starter.reward_key, gems_awarded=100))
        await db_session.commit()
        assert await Starter.deliver_pending_push(db_session, user.id, tokens=[f"t-{name}"]) is delivered
    assert [call.kwargs["tokens"] for call in send.await_args_list] == [["t-on"]]
