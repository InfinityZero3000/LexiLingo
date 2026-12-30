"""Work a restart left half done is finished or failed, never left hanging."""

import asyncio
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.clients.ai_service_client import grade_ielts_submission
from app.core.database import get_db
from app.core.security import create_access_token
from app.main import app
from app.models.ielts import IeltsAttempt, IeltsGrading, IeltsTest
from app.models.notification_campaign import NotificationCampaignJob
from app.services.ielts_grading_service import GIVE_UP_AFTER, GRADING_STALE_AFTER, sweep_stuck_attempts
from app.services.stale_agent_jobs import JOB_STALE_AFTER, fail_stale_jobs

BASE = "/api/v1/ielts"
WRITING = {
    "sections": [
        {"skill": "writing", "parts": [{"order": 1, "part_key": "writing_task_2", "prompt": "Discuss."}]}
    ]
}


@pytest.fixture
async def client(db_engine, test_user):
    maker = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    async with maker() as s:
        paper = IeltsTest(
            title="Mock", test_type="academic", skill_scope="full", content=WRITING, is_published=True
        )
        s.add(paper)
        await s.commit()

    async def _db():
        async with maker() as s:
            yield s

    app.dependency_overrides[get_db] = _db
    headers = {"Authorization": f"Bearer {create_access_token(data={'sub': str(test_user.id)})}"}
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t", headers=headers) as c:
            yield c, maker, paper.id
    finally:
        app.dependency_overrides.clear()


async def test_concurrent_starts_open_one_attempt(client):
    c, maker, paper_id = client
    replies = await asyncio.gather(*[c.post(f"{BASE}/tests/{paper_id}/start", json={}) for _ in range(3)])
    assert [r.status_code for r in replies] == [200] * 3
    assert len({r.json()["data"]["attempt_id"] for r in replies}) == 1
    async with maker() as s:
        assert await s.scalar(select(func.count()).select_from(IeltsAttempt)) == 1


async def test_a_paper_already_doubled_by_the_old_race_opens_the_newest(client, test_user):
    c, maker, paper_id = client
    now = datetime.now(timezone.utc)
    async with maker() as s:
        old, new = (
            IeltsAttempt(user_id=test_user.id, test_id=paper_id, skill_scope="full", answers={}, started_at=at)
            for at in (now - timedelta(minutes=5), now)
        )
        s.add_all([old, new])
        await s.commit()
    reply = await c.post(f"{BASE}/tests/{paper_id}/start", json={})
    assert reply.status_code == 200
    assert reply.json()["data"]["attempt_id"] == str(new.id)


async def test_concurrent_submits_queue_one_grading(client):
    c, maker, paper_id = client
    attempt_id = (await c.post(f"{BASE}/tests/{paper_id}/start", json={})).json()["data"]["attempt_id"]
    with patch("app.routes.ielts.grade_productive", autospec=True) as grade:
        replies = await asyncio.gather(
            *[
                c.post(f"{BASE}/attempts/{attempt_id}/submit", json={"answers": {"writing_task_2": "An essay."}})
                for _ in range(3)
            ]
        )
    assert [r.status_code for r in replies] == [200] * 3
    assert grade.await_count == 1
    async with maker() as s:
        assert await s.scalar(select(func.count()).select_from(IeltsGrading)) == 1


async def _submitted(db, user, *, minutes_ago: float) -> IeltsAttempt:
    paper = IeltsTest(title="M", test_type="academic", skill_scope="full", content=WRITING, is_published=True)
    db.add(paper)
    await db.flush()
    attempt = IeltsAttempt(
        user_id=user.id, test_id=paper.id, skill_scope="full", answers={}, status="submitted",
        submitted_at=datetime.now(timezone.utc) - timedelta(minutes=minutes_ago),
    )
    db.add(attempt)
    await db.flush()
    db.add(IeltsGrading(
        attempt_id=attempt.id, skill="writing", part_key="writing_task_2", submission_text="An essay.",
    ))
    await db.commit()
    return attempt


async def test_the_sweep_finishes_a_stuck_attempt_and_leaves_a_running_one(db_session, test_user):
    stale = GRADING_STALE_AFTER.total_seconds() / 60
    stuck = await _submitted(db_session, test_user, minutes_ago=stale + 1)
    running = await _submitted(db_session, test_user, minutes_ago=stale - 5)
    grader = AsyncMock(spec=grade_ielts_submission, return_value={"band": 6.5, "criteria": {}, "word_count": 2})
    with patch("app.services.ielts_grading_service.grade_ielts_submission", grader):
        assert await sweep_stuck_attempts(db_session) == 1
        assert await sweep_stuck_attempts(db_session) == 0
    await db_session.refresh(stuck)
    await db_session.refresh(running)
    assert (stuck.status, float(stuck.writing_band)) == ("graded", 6.5)
    assert running.status == "submitted"
    assert grader.await_count == 1


async def test_one_bad_grading_is_closed_and_does_not_block_the_next(db_session, test_user):
    bad = await _submitted(db_session, test_user, minutes_ago=60)
    good = await _submitted(db_session, test_user, minutes_ago=30)
    ok = {"band": 6.0, "criteria": {}, "word_count": 2}
    grader = AsyncMock(spec=grade_ielts_submission, side_effect=[{"band": "not a band"}, ok])
    with patch("app.services.ielts_grading_service.grade_ielts_submission", grader):
        assert await sweep_stuck_attempts(db_session) == 2
        assert await sweep_stuck_attempts(db_session) == 0
    await db_session.refresh(bad)
    await db_session.refresh(good)
    assert (bad.status, bad.writing_band) == ("graded", None)
    assert (good.status, float(good.writing_band)) == ("graded", 6.0)


async def test_no_transaction_is_open_while_the_grader_answers(db_session, test_user):
    await _submitted(db_session, test_user, minutes_ago=60)
    open_during_call: list[bool] = []

    async def grader(**_: object) -> dict:
        open_during_call.append(db_session.in_transaction())
        return {"band": 6.0, "criteria": {}, "word_count": 2}

    with patch("app.services.ielts_grading_service.grade_ielts_submission", grader):
        await sweep_stuck_attempts(db_session)
    assert open_during_call == [False]


async def test_an_old_attempt_is_closed_without_spending_quota(db_session, test_user):
    old = await _submitted(db_session, test_user, minutes_ago=GIVE_UP_AFTER.total_seconds() / 60 + 5)
    grader = AsyncMock(spec=grade_ielts_submission)
    with patch("app.services.ielts_grading_service.grade_ielts_submission", grader):
        assert await sweep_stuck_attempts(db_session) == 1
    await db_session.refresh(old)
    assert old.status == "graded"
    grader.assert_not_awaited()


async def test_only_jobs_a_worker_dropped_are_failed(db_session, test_user):
    old = datetime.now(timezone.utc) - JOB_STALE_AFTER - timedelta(minutes=1)
    fresh = datetime.now(timezone.utc)

    def job(status, at):
        return NotificationCampaignJob(
            id=uuid.uuid4(), requested_by_id=test_user.id, job_type="targeted_push", status=status,
            config={}, progress={}, delivery_stats={}, updated_at=at,
        )

    jobs = {
        "sending": job("sending", old), "segmenting": job("segmenting", old),
        "running": job("generating", fresh), "queued": job("queued", old), "preview": job("preview_ready", old),
    }
    db_session.add_all(jobs.values())
    await db_session.commit()

    assert await fail_stale_jobs(db_session) == 1
    for j in jobs.values():
        await db_session.refresh(j)
    assert {k: j.status for k, j in jobs.items()} == {
        "sending": "sending", "segmenting": "failed",
        "running": "generating", "queued": "queued", "preview": "preview_ready",
    }
