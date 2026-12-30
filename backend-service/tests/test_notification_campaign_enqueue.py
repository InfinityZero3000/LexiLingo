"""A campaign job is committed before the worker hears of it, and failed when the broker refuses it."""

from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from app.core.config import settings
from app.models.notification_campaign import NotificationCampaignJob
from app.routes import notification_campaign as routes

pytestmark = pytest.mark.asyncio
JOBS = "/api/v1/admin/notification-campaign/jobs"
PAYLOAD = {
    "job_type": "in_app_broadcast",
    "config": {"audience": {"type": "all", "filters": {}}, "content": {"title": "T", "body": "B"}},
}


@pytest.fixture
def broker(monkeypatch, db_session):
    """Notes, for each message, whether the request still had an open transaction."""
    monkeypatch.setattr(settings, "NOTIFICATION_CAMPAIGN_ENABLED", True)
    seen = SimpleNamespace(sent=[], down=False, uncommitted=[])

    def delay(job_id):
        if seen.down:
            raise ConnectionError("broker down")
        seen.uncommitted.append(bool(db_session.sync_session.in_transaction()))
        seen.sent.append(job_id)
        return SimpleNamespace(id="task-1")

    monkeypatch.setattr(routes.run_notification_campaign_job, "delay", delay)
    return seen


async def test_a_new_job_is_committed_before_it_is_sent(async_client, db_session, super_admin_headers, broker):
    response = await async_client.post(JOBS, json=PAYLOAD, headers=super_admin_headers)

    assert response.status_code == 202, response.text
    assert broker.sent == [response.json()["data"]["id"]]
    assert broker.uncommitted == [False]
    assert (await db_session.scalar(select(NotificationCampaignJob.celery_task_id))) == "task-1"


async def test_a_refused_job_is_failed_and_can_be_retried(async_client, db_session, super_admin_headers, broker):
    broker.down = True
    assert (await async_client.post(JOBS, json=PAYLOAD, headers=super_admin_headers)).status_code == 503
    job = await db_session.scalar(select(NotificationCampaignJob).execution_options(populate_existing=True))
    assert job.status == "failed"

    assert (await async_client.post(f"{JOBS}/{job.id}/retry", headers=super_admin_headers)).status_code == 503
    await db_session.refresh(job)
    assert job.status == "failed"

    broker.down = False
    response = await async_client.post(f"{JOBS}/{job.id}/retry", headers=super_admin_headers)
    assert response.status_code == 202, response.text
    assert broker.uncommitted == [False]
    await db_session.refresh(job)
    assert (job.status, job.error_message) == ("queued", None)
    assert await db_session.scalar(select(func.count(NotificationCampaignJob.id))) == 1
