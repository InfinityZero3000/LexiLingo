"""A confirmed campaign reaches everyone once, whatever happens to the worker (real database)."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.notification import Notification
from app.models.notification_campaign import NotificationCampaignJob, NotificationCampaignRecipient
from app.models.user import User, UserDevice
from app.services.notification_campaign import delivery
from app.services.notification_campaign.delivery import deliver, due_job_ids, prune_recipients
from app.services.notification_campaign_jobs import NotificationCampaignJobService

pytestmark = pytest.mark.asyncio
NOW = datetime.now(UTC)


@pytest.fixture(autouse=True)
def _now(monkeypatch):
    """Per test: late in a long run the import time is minutes behind the real clock `onupdate` uses."""
    monkeypatch.setitem(globals(), "NOW", datetime.now(UTC))


@pytest.fixture
def sessions(db_engine):
    return async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)


@pytest.fixture
def phone(monkeypatch):
    """Records every token pushed; `phone.answer` decides the outcome."""

    class Phone:
        pushed: list[str] = []
        answer = staticmethod(lambda token: "sent")

        async def send(self, tokens, **_copy):
            await asyncio.sleep(0)
            self.pushed = [*self.pushed, *tokens]
            return {t: self.answer(t) for t in tokens}

    fake = Phone()
    monkeypatch.setattr(delivery, "push_to_tokens", fake.send)
    monkeypatch.setattr(delivery, "BATCH_USERS", 2)
    return fake


async def _audience(db, count=5):
    users = [
        User(email=f"c{n}@gmail.com", username=f"c{n}", hashed_password="x", is_active=True, is_verified=True)
        for n in range(count)
    ]
    db.add_all(users)
    await db.flush()
    db.add_all(
        UserDevice(user_id=u.id, device_id=u.username, device_type="android", fcm_token=f"tok-{u.username}")
        for u in users
    )
    await db.commit()
    return users


async def _job(db, *, status="scheduled", job_type="targeted_push", at=None, updated=None):
    at, updated = at or NOW, updated or NOW
    job = NotificationCampaignJob(
        job_type=job_type, status=status, scheduled_at=at, updated_at=updated, progress={}, delivery_stats={},
        config={"audience": {"type": "all", "filters": {}}, "content": {"title": "T", "body": "B"}},
    )
    db.add(job)
    await db.commit()
    return job.id


async def test_everyone_is_reached_once_and_the_job_completes(db_session, phone):
    await _audience(db_session)
    job_id = await _job(db_session)
    result = await deliver(db_session, job_id, NOW)
    assert (result["status"], result["sent"], result["total"]) == ("completed", 5, 5)
    assert sorted(phone.pushed) == [f"tok-c{n}" for n in range(5)]
    await deliver(db_session, job_id, NOW)
    assert len(phone.pushed) == 5


async def test_a_worker_killed_while_sending_never_sends_twice(sessions, db_session, phone, monkeypatch):
    await _audience(db_session)
    job_id = await _job(db_session)
    real = phone.send

    async def killed(tokens, **copy):
        await real(tokens, **copy)
        if len(phone.pushed) == 4:
            raise asyncio.CancelledError  # FCM has the second batch, the worker is gone

    async def second_batch_dies(tokens, **copy):
        answer = {t: "sent" for t in tokens}
        await killed(tokens, **copy)
        return answer

    monkeypatch.setattr(delivery, "push_to_tokens", second_batch_dies)
    async with sessions() as db:
        with pytest.raises(asyncio.CancelledError):
            await deliver(db, job_id, NOW)

    monkeypatch.setattr(delivery, "push_to_tokens", real)
    soon = NOW + timedelta(minutes=6)
    async with sessions() as db:
        assert await due_job_ids(db, soon) == [job_id]
        assert (await deliver(db, job_id, soon))["status"] == "sending", "two learners are still in doubt"
    later = NOW + timedelta(minutes=30)
    async with sessions() as db:
        done = await deliver(db, job_id, later)
    assert (done["status"], done["sent"], done["unknown"]) == ("completed", 3, 2)
    assert sorted(phone.pushed) == [f"tok-c{n}" for n in range(5)]


async def test_two_workers_share_one_campaign(sessions, db_session, phone):
    await _audience(db_session, 9)
    job_id = await _job(db_session)

    async def run():
        async with sessions() as db:
            await deliver(db, job_id, NOW)

    await asyncio.gather(run(), run(), run())
    assert sorted(phone.pushed) == [f"tok-c{n}" for n in range(9)]
    async with sessions() as db:
        assert (await deliver(db, job_id, NOW))["status"] == "completed"


async def test_a_retry_reaches_only_those_who_definitely_got_nothing(db_session, phone):
    await _audience(db_session, 3)
    job_id = await _job(db_session)
    phone.answer = lambda token: {"tok-c0": "failed", "tok-c1": "unknown"}.get(token, "sent")
    await deliver(db_session, job_id, NOW)
    job = await NotificationCampaignJobService.get(db_session, job_id, lock=True)
    assert job.delivery_stats == {"sent": 1, "failed": 1, "skipped": 0, "unknown": 1, "total": 3}
    job.status = "scheduled"
    await db_session.commit()

    phone.pushed = []
    phone.answer = lambda token: "sent"
    await deliver(db_session, job_id, NOW)
    assert phone.pushed == ["tok-c0"]


async def test_a_scheduled_campaign_waits_for_its_time(db_session, phone):
    await _audience(db_session, 1)
    at = NOW + timedelta(hours=2)
    job_id = await _job(db_session, job_type="scheduled_push", at=at)
    assert await due_job_ids(db_session, NOW) == []
    assert (await deliver(db_session, job_id, NOW))["status"] == "scheduled"
    assert phone.pushed == []
    assert await due_job_ids(db_session, at) == [job_id]
    assert (await deliver(db_session, job_id, at))["status"] == "completed"


async def test_a_campaign_that_missed_its_time_is_failed_not_sent_late(db_session, phone, monkeypatch):
    await _audience(db_session, 2)
    late = await _job(db_session, at=NOW - delivery.START_WITHIN - timedelta(minutes=1))
    assert (await deliver(db_session, late, NOW))["status"] == "failed"
    assert phone.pushed == []
    assert await due_job_ids(db_session, NOW) == []

    # A start that raises is tried again until then, and ends there.
    async def broken(*_a, **_k):
        raise RuntimeError("segment")

    job_id = await _job(db_session, at=NOW)
    monkeypatch.setattr(delivery, "segment_users", broken)
    with pytest.raises(RuntimeError):
        await deliver(db_session, job_id, NOW)
    await db_session.rollback()
    assert await due_job_ids(db_session, NOW) == [job_id]
    later = NOW + delivery.START_WITHIN + timedelta(minutes=1)
    assert (await deliver(db_session, job_id, later))["status"] == "failed"


@pytest.mark.parametrize("stop", ["cancel", "switch"])
async def test_a_running_campaign_stops_before_the_next_batch(sessions, db_session, phone, monkeypatch, stop):
    await _audience(db_session, 5)
    job_id = await _job(db_session)
    real = delivery.push_to_tokens

    async def then_stop(tokens, **copy):
        if stop == "switch":
            monkeypatch.setattr(delivery.settings, "NOTIFICATION_CAMPAIGN_ENABLED", False)
        else:
            async with sessions() as other:
                job = await NotificationCampaignJobService.get(other, job_id, lock=True)
                await NotificationCampaignJobService.transition(other, job, "cancelled")
                await other.commit()
        return await real(tokens, **copy)

    monkeypatch.setattr(delivery, "push_to_tokens", then_stop)
    result = await deliver(db_session, job_id, NOW)
    assert result["status"] == ("cancelled" if stop == "cancel" else "sending")
    assert len(phone.pushed) == delivery.BATCH_USERS
    if stop == "switch":
        assert await due_job_ids(db_session, NOW + timedelta(hours=1)) == []


async def test_in_app_needs_no_device_and_writes_one_row_each(db_session, phone):
    await _audience(db_session, 3)
    db_session.add(User(email="no@gmail.com", username="no", hashed_password="x", is_active=True, is_verified=True))
    job_id = await _job(db_session, job_type="in_app_broadcast")
    result = await deliver(db_session, job_id, NOW)
    await deliver(db_session, job_id, NOW)
    assert (result["status"], result["sent"]) == ("completed", 4)
    assert await db_session.scalar(select(func.count()).select_from(Notification)) == 4
    assert phone.pushed == []


async def test_a_send_left_by_the_previous_release_is_failed_not_repeated(db_session, phone):
    await _audience(db_session, 1)
    job_id = await _job(db_session, status="sending", updated=NOW - timedelta(hours=1))
    assert (await deliver(db_session, job_id, NOW))["status"] == "failed"
    assert phone.pushed == []


async def test_a_cancelled_campaign_sends_nothing(db_session, phone):
    await _audience(db_session, 1)
    job_id = await _job(db_session, status="cancelled")
    assert (await deliver(db_session, job_id, NOW))["status"] == "cancelled"
    assert phone.pushed == []


async def test_old_recipient_lists_go_and_the_totals_stay(db_session, phone):
    await _audience(db_session, 2)
    job_id = await _job(db_session)
    await deliver(db_session, job_id, NOW)
    job = await NotificationCampaignJobService.get(db_session, job_id)
    assert await prune_recipients(db_session, job.updated_at + timedelta(days=89)) == 0
    assert await prune_recipients(db_session, job.updated_at + timedelta(days=91)) == 2
    assert await db_session.scalar(select(func.count()).select_from(NotificationCampaignRecipient)) == 0
    await db_session.refresh(job)
    assert job.delivery_stats["sent"] == 2


async def test_an_unknown_job_is_harmless(db_session, phone):
    assert (await deliver(db_session, uuid.uuid4(), NOW))["status"] is None
