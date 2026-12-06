"""/challenges/daily caches progress numbers (never claim state) per learner and UTC day."""

from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import pytest

from app.core import cache
from app.services.xp_service import invalidate_reward_caches

DAILY = "/api/v1/challenges/daily"


@pytest.fixture(autouse=True)
def _cache_on(monkeypatch):
    cache._memory_cache.clear()
    monkeypatch.setattr(cache, "_cache_disabled", lambda: False)
    monkeypatch.setattr(cache.RedisClient, "get_instance", AsyncMock(return_value=None))
    yield
    cache._memory_cache.clear()


@pytest.mark.asyncio
async def test_second_read_is_served_from_cache(async_client, auth_headers):
    progress = AsyncMock(return_value=0)
    with patch("app.routes.challenges.calculate_challenge_progress", progress):
        first = await async_client.get(DAILY, headers=auth_headers)
        calls_after_first = progress.await_count
        second = await async_client.get(DAILY, headers=auth_headers)

    assert first.status_code == second.status_code == 200
    assert calls_after_first > 0
    assert progress.await_count == calls_after_first
    assert first.json()["data"] == second.json()["data"]


@pytest.mark.asyncio
async def test_a_reward_write_drops_the_cached_day(async_client, auth_headers, test_user):
    progress = AsyncMock(return_value=0)
    with patch("app.routes.challenges.calculate_challenge_progress", progress):
        await async_client.get(DAILY, headers=auth_headers)
        calls = progress.await_count
        await invalidate_reward_caches(test_user.id)
        await async_client.get(DAILY, headers=auth_headers)

    assert progress.await_count == 2 * calls


@pytest.mark.asyncio
async def test_the_cache_is_per_learner(async_client, auth_headers, test_user):
    progress = AsyncMock(return_value=0)
    with patch("app.routes.challenges.calculate_challenge_progress", progress):
        await async_client.get(DAILY, headers=auth_headers)
        calls = progress.await_count
        await invalidate_reward_caches("00000000-0000-0000-0000-0000000000ff")
        await async_client.get(DAILY, headers=auth_headers)

    assert progress.await_count == calls


@pytest.mark.asyncio
async def test_progress_shows_up_after_the_cache_is_dropped(async_client, auth_headers, test_user):
    with patch("app.routes.challenges.calculate_challenge_progress", AsyncMock(return_value=0)):
        before = (await async_client.get(DAILY, headers=auth_headers)).json()["data"]
    with patch("app.routes.challenges.calculate_challenge_progress", AsyncMock(return_value=1)):
        stale = (await async_client.get(DAILY, headers=auth_headers)).json()["data"]
        await invalidate_reward_caches(test_user.id)
        fresh = (await async_client.get(DAILY, headers=auth_headers)).json()["data"]

    assert stale == before
    assert sum(c["current"] for c in fresh["challenges"]) > sum(c["current"] for c in before["challenges"])
    assert fresh["date"] == datetime.now(timezone.utc).date().isoformat()


@pytest.mark.asyncio
async def test_claim_state_is_never_served_from_the_cache(async_client, auth_headers, db_session, test_user):
    from datetime import datetime as dt

    from app.models.gamification import ChallengeRewardClaim
    from app.routes.challenges import get_challenges_for_user

    today = dt.now(timezone.utc).date()
    first_id = get_challenges_for_user(test_user.id, today)[0]["id"]

    with patch("app.routes.challenges.calculate_challenge_progress", AsyncMock(return_value=0)):
        before = (await async_client.get(DAILY, headers=auth_headers)).json()["data"]
        db_session.add(ChallengeRewardClaim(user_id=test_user.id, challenge_id=first_id, xp_reward=1,
                                            claim_date=dt.now(timezone.utc)))
        await db_session.commit()
        after = (await async_client.get(DAILY, headers=auth_headers)).json()["data"]

    assert before["total_claimed"] == 0 and after["total_claimed"] == 1
