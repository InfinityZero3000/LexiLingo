"""Following someone is announced once, and the answer says whether they are followed now."""

import pytest
from sqlalchemy import func, select

from app.models.notification import Notification
from app.models.user import User

pytestmark = pytest.mark.asyncio


async def test_following_again_is_not_announced_again(async_client, db_session, test_user, auth_headers):
    target = User(email="t@gmail.com", username="t", hashed_password="x", is_active=True, is_verified=True)
    other = User(email="o@gmail.com", username="o", hashed_password="x", is_active=True, is_verified=True)
    db_session.add_all([target, other])
    await db_session.commit()
    url = f"/api/v1/gamification/users/{target.id}/follow"

    first = (await async_client.post(url, headers=auth_headers)).json()["data"]
    repeated = (await async_client.post(url, headers=auth_headers)).json()["data"]
    assert (first["success"], first["is_following"]) == (True, True)
    assert (repeated["success"], repeated["is_following"]) == (False, True)

    for _ in range(3):
        assert (await async_client.post(url.replace("/follow", "/unfollow"), headers=auth_headers)).status_code == 200
        assert (await async_client.post(url, headers=auth_headers)).json()["data"]["success"] is True
    await async_client.post(f"/api/v1/gamification/users/{other.id}/follow", headers=auth_headers)

    async def announced(user):
        return await db_session.scalar(select(func.count(Notification.id)).where(Notification.user_id == user.id))

    assert (await announced(target), await announced(other)) == (1, 1)


async def test_nobody_follows_themselves(async_client, test_user, auth_headers):
    data = (await async_client.post(f"/api/v1/gamification/users/{test_user.id}/follow", headers=auth_headers)).json()["data"]
    assert (data["success"], data["is_following"]) == (False, False)
