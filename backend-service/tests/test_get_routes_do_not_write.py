"""App-open reads must not write, and a device registration must not wait on FCM."""

from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import event, select

from app.models.user import User

_WRITES = ("INSERT", "UPDATE", "DELETE")


class _Writes:
    def __init__(self, engine):
        self.engine = engine.sync_engine
        self.statements: list[str] = []

    def __enter__(self):
        event.listen(self.engine, "before_cursor_execute", self._record)
        return self

    def __exit__(self, *_args):
        event.remove(self.engine, "before_cursor_execute", self._record)

    def _record(self, _conn, _cursor, statement, *_rest):
        if statement.lstrip().upper().startswith(_WRITES):
            self.statements.append(statement)


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/api/v1/users/me", "/api/v1/users/me/level-full"])
async def test_profile_reads_write_only_when_the_stored_rank_drifted(
    async_client, auth_headers, db_session, test_user, path
):
    user_id = test_user.id
    row = (await db_session.execute(select(User).where(User.id == user_id))).scalar_one()
    row.rank_score = 987.0
    await db_session.commit()

    with _Writes(db_session.bind) as first:
        assert (await async_client.get(path, headers=auth_headers)).status_code == 200
    with _Writes(db_session.bind) as second:
        assert (await async_client.get(path, headers=auth_headers)).status_code == 200

    assert len(first.statements) == 1 and first.statements[0].lstrip().upper().startswith("UPDATE USERS")
    assert second.statements == []


@pytest.mark.asyncio
async def test_profile_still_reports_a_computed_rank(async_client, auth_headers, db_session, test_user):
    user_id = test_user.id
    row = (await db_session.execute(select(User).where(User.id == user_id))).scalar_one()
    row.rank, row.rank_score = "bronze", 0.0
    await db_session.commit()

    body = (await async_client.get("/api/v1/users/me", headers=auth_headers)).json()
    full = (await async_client.get("/api/v1/users/me/level-full", headers=auth_headers)).json()["data"]

    assert body["rank"] == full["rank"]
    assert body["rank_score"] == pytest.approx(full["rank_score"])


@pytest.mark.asyncio
async def test_device_push_is_scheduled_after_the_response(async_client, auth_headers):
    deliver = AsyncMock()
    payload = {"device_id": "dev-1", "device_type": "android", "device_name": "Pixel", "fcm_token": "tok-1"}

    with patch("app.routes.devices.StarterRewardService.deliver_pending_push", deliver):
        response = await async_client.post("/api/v1/devices", json=payload, headers=auth_headers)

    assert response.status_code == 201, response.text
    assert response.json()["data"]["fcm_token"] == "tok-1"
    deliver.assert_awaited_once()
    assert deliver.await_args.kwargs["tokens"] == ["tok-1"]


@pytest.mark.asyncio
async def test_device_push_failure_does_not_fail_the_registration(async_client, auth_headers):
    deliver = AsyncMock(side_effect=RuntimeError("fcm down"))
    payload = {"device_id": "dev-2", "device_type": "ios", "device_name": "iPhone", "fcm_token": "tok-2"}

    with patch("app.routes.devices.StarterRewardService.deliver_pending_push", deliver):
        response = await async_client.post("/api/v1/devices", json=payload, headers=auth_headers)

    assert response.status_code == 201, response.text


@pytest.mark.asyncio
async def test_device_without_token_schedules_no_push(async_client, auth_headers):
    deliver = AsyncMock()
    payload = {"device_id": "dev-3", "device_type": "ios", "device_name": "iPad"}

    with patch("app.routes.devices.StarterRewardService.deliver_pending_push", deliver):
        response = await async_client.post("/api/v1/devices", json=payload, headers=auth_headers)

    assert response.status_code == 201, response.text
    deliver.assert_not_awaited()


@pytest.mark.asyncio
async def test_a_second_overlapping_registration_does_not_resend_the_starter_push(db_session, test_user):
    from datetime import datetime, timezone

    from app.models.reward_grant import UserRewardGrant
    from app.services.starter_reward_service import StarterRewardService

    user_id = test_user.id
    grant = UserRewardGrant(user_id=user_id, reward_key=StarterRewardService.reward_key, gems_awarded=50)
    db_session.add(grant)
    await db_session.commit()

    sent = AsyncMock(return_value=True)
    with patch("app.services.push_notification_service.PushNotificationService.send_starter_reward", sent):
        first = await StarterRewardService.deliver_pending_push(db_session, user_id, tokens=["t"], lang="en")
        second = await StarterRewardService.deliver_pending_push(db_session, user_id, tokens=["t"], lang="en")

    assert (first, second) == (True, False)
    assert sent.await_count == 1


@pytest.mark.asyncio
async def test_a_failed_send_releases_the_claim_for_the_next_registration(db_session, test_user):
    from app.models.reward_grant import UserRewardGrant
    from app.services.starter_reward_service import StarterRewardService

    user_id = test_user.id
    db_session.add(UserRewardGrant(user_id=user_id, reward_key=StarterRewardService.reward_key, gems_awarded=50))
    await db_session.commit()

    failing = AsyncMock(return_value=False)
    with patch("app.services.push_notification_service.PushNotificationService.send_starter_reward", failing):
        assert not await StarterRewardService.deliver_pending_push(db_session, user_id, tokens=["t"], lang="en")

    ok = AsyncMock(return_value=True)
    with patch("app.services.push_notification_service.PushNotificationService.send_starter_reward", ok):
        assert await StarterRewardService.deliver_pending_push(db_session, user_id, tokens=["t"], lang="en")
