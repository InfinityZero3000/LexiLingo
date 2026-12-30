"""Review reminders: decided and committed first, sent after (real database)."""

import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.models.notification import Notification
from app.models.reminder import ReminderDelivery, UserReminderPreference
from app.models.user import User, UserDevice
from app.services.email_service import EmailService
from app.services.fsrs_scheduler_service import FSRSSchedulerService
from app.services.push_notification_service import PushNotificationService
from app.services.reminder_service import ReminderService

pytestmark = pytest.mark.asyncio
NOW = datetime(2026, 12, 1, 2, 5, tzinfo=UTC)  # 09:05 in Vietnam


@pytest.fixture(autouse=True)
def live(monkeypatch):
    monkeypatch.setattr(settings, "REMINDERS_ENABLED", True)
    monkeypatch.setattr(settings, "REMINDER_DRY_RUN", False)


@pytest.fixture
def sessions(db_engine):
    return async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)


def _service(push=True, email=True):
    fsrs = AsyncMock(spec=FSRSSchedulerService)
    fsrs.count_due_vocabulary.return_value = 4
    fsrs.due_words.return_value = ["apple"]
    sender = AsyncMock(spec=PushNotificationService)
    sender.send_review_reminder.side_effect = push if isinstance(push, BaseException) else None
    sender.send_review_reminder.return_value = push
    mail = AsyncMock(spec=EmailService)
    mail.send_vocabulary_review_reminder_email.return_value = email
    return ReminderService(fsrs_scheduler=fsrs, push_service=sender, email_service=mail)


async def _learner(db, name="r", *, email=False, late=5, zone="Asia/Ho_Chi_Minh") -> User:
    user = User(
        email=f"{name}@gmail.com", username=name, hashed_password="x", is_active=True, is_verified=True,
        timezone=zone, previous_timezone="UTC", timezone_effective_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    db.add(user)
    await db.flush()
    db.add_all([
        UserDevice(user_id=user.id, device_id=name, device_type="android", fcm_token=f"tok-{name}"),
        UserReminderPreference(
            user_id=user.id, enabled=True, push_enabled=True, email_enabled=email, reminder_time_local="09:00",
            next_check_at=NOW - timedelta(minutes=late),
        ),
    ])
    await db.commit()
    return user


async def _next(db, user):
    return await db.scalar(
        select(UserReminderPreference.next_check_at).where(UserReminderPreference.user_id == user.id)
    )


async def test_both_channels_send_and_the_next_slot_is_in_the_learners_zone(db_session):
    user = await _learner(db_session, email=True)
    service = _service()
    totals = await service.scan_due_preferences(db_session, now_utc=NOW)
    assert (totals["processed"], totals["sent"]) == (1, 2)
    rows = (await db_session.execute(select(ReminderDelivery.channel, ReminderDelivery.status))).all()
    assert sorted(map(tuple, rows)) == [("email", "sent"), ("push", "sent")]
    # The row's own zone says UTC; users.timezone decides.
    assert await _next(db_session, user) == datetime(2026, 12, 2, 2, 0, tzinfo=UTC)


async def test_an_unconfirmed_address_gets_no_reminder_mail(db_session):
    user = await _learner(db_session, email=True)
    user.is_verified = False
    await db_session.commit()
    service = _service()
    await service.scan_due_preferences(db_session, now_utc=NOW)
    service.email_service.send_vocabulary_review_reminder_email.assert_not_awaited()
    service.push_service.send_review_reminder.assert_awaited_once()
    assert await _next(db_session, user) > NOW


async def test_a_worker_killed_while_sending_does_not_send_again(sessions, db_session):
    user = await _learner(db_session)
    async with sessions() as db:
        with pytest.raises(asyncio.CancelledError):
            await _service(push=asyncio.CancelledError()).scan_due_preferences(db, now_utc=NOW)
    again = _service()
    async with sessions() as db:
        assert (await again.scan_due_preferences(db, now_utc=NOW))["processed"] == 0
        assert await _next(db, user) > NOW
        assert await db.scalar(select(ReminderDelivery.status)) == "queued"
    again.push_service.send_review_reminder.assert_not_awaited()


async def test_two_workers_send_one_reminder(sessions, db_session):
    for n in range(4):
        await _learner(db_session, f"w{n}")
    service = _service()

    async def scan():
        async with sessions() as db:
            return await service.scan_due_preferences(db, now_utc=NOW)

    totals = await asyncio.gather(scan(), scan(), scan())
    assert sum(t["sent"] for t in totals) == 4
    assert service.push_service.send_review_reminder.await_count == 4


async def test_a_failing_channel_or_learner_does_not_stop_the_others(db_session):
    bad, good = await _learner(db_session, "bad", late=9), await _learner(db_session, "good")
    service = _service()

    async def due(_db, *, user_id, now):
        if user_id == bad.id:
            raise RuntimeError("boom")
        return 2

    service.fsrs_scheduler.count_due_vocabulary.side_effect = due
    totals = await service.scan_due_preferences(db_session, now_utc=NOW)
    assert (totals["processed"], totals["failed"], totals["sent"]) == (2, 1, 1)
    assert await _next(db_session, bad) > NOW

    third = await _learner(db_session, "third")
    broken = _service(push=ConnectionError("down"))
    assert (await broken.scan_due_preferences(db_session, now_utc=NOW))["failed"] == 1
    row = await db_session.scalar(select(ReminderDelivery).where(ReminderDelivery.user_id == third.id))
    assert (row.status, row.error, row.sent_at) == ("failed", "ConnectionError", None)
    assert good.id != third.id


async def test_a_reminder_that_is_hours_late_is_skipped(db_session):
    user = await _learner(db_session, late=settings.REMINDER_MAX_LATENESS_MINUTES + 1)
    service = _service()
    assert (await service.scan_due_preferences(db_session, now_utc=NOW))["skipped"] == 1
    service.push_service.send_review_reminder.assert_not_awaited()
    assert await _next(db_session, user) > NOW
    assert await db_session.scalar(select(Notification.id)) is None


async def test_an_email_counts_from_its_claim_and_a_failure_gives_the_cadence_back(db_session):
    async def last(user):
        return await db_session.scalar(
            select(UserReminderPreference.last_email_sent_at).where(UserReminderPreference.user_id == user.id)
        )

    failed = await _learner(db_session, "mailfail", email=True)
    await _service(email=False).scan_due_preferences(db_session, now_utc=NOW)
    assert await last(failed) is None

    killed = await _learner(db_session, "mailkill", email=True)
    service = _service()
    service.email_service.send_vocabulary_review_reminder_email.side_effect = asyncio.CancelledError()
    with pytest.raises(asyncio.CancelledError):
        await service.scan_due_preferences(db_session, now_utc=NOW)
    await db_session.rollback()
    assert await last(killed) == NOW
