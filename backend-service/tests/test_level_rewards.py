import pytest
from sqlalchemy import func, select

from app.crud.gamification import WalletCRUD
from app.models.gamification import WalletTransaction
from app.models.reward_grant import UserRewardGrant
from app.services.level_rewards import LEVEL_REWARDS
from app.services.level_service import total_xp_for_level

BASE = "/api/v1/gamification/level-rewards"


async def _reach(db_session, user, level: int) -> None:
    user.numeric_level = level
    user.total_xp = total_xp_for_level(level)
    await db_session.commit()


def _by_level(body: dict) -> dict:
    return {row["level"]: row for row in body["data"]["rewards"]}


@pytest.mark.asyncio
async def test_overview_marks_reached_levels_claimable(async_client, auth_headers, db_session, test_user):
    await _reach(db_session, test_user, 5)
    response = await async_client.get(BASE, headers=auth_headers)
    assert response.status_code == 200, response.text
    rows = _by_level(response.json())
    assert rows[5]["status"] == "claimable" and rows[5]["gems"] == LEVEL_REWARDS[5]
    assert rows[10]["status"] == "locked"
    assert rows[10]["xp_required"] == total_xp_for_level(10)
    assert response.json()["data"]["numeric_level"] == 5


@pytest.mark.asyncio
async def test_claim_pays_once(async_client, auth_headers, db_session, test_user):
    await _reach(db_session, test_user, 5)
    user_id = test_user.id
    first = await async_client.post(f"{BASE}/5/claim", headers=auth_headers)
    again = await async_client.post(f"{BASE}/5/claim", headers=auth_headers)
    assert first.status_code == again.status_code == 200, first.text
    assert first.json()["data"]["gems_awarded"] == LEVEL_REWARDS[5]
    assert again.json()["data"]["gems_awarded"] == 0
    assert again.json()["data"]["already_claimed"] is True
    assert again.json()["data"]["gems"] == first.json()["data"]["gems"]
    wallet = await WalletCRUD.get_or_create_wallet(db_session, user_id)
    assert wallet.gems == LEVEL_REWARDS[5]
    assert await db_session.scalar(
        select(func.count(WalletTransaction.id)).where(WalletTransaction.source == "level_reward")
    ) == 1
    rows = _by_level((await async_client.get(BASE, headers=auth_headers)).json())
    assert rows[5]["status"] == "claimed"


@pytest.mark.asyncio
async def test_claim_below_level_is_refused_and_pays_nothing(async_client, auth_headers, db_session, test_user):
    await _reach(db_session, test_user, 4)
    response = await async_client.post(f"{BASE}/5/claim", headers=auth_headers)
    assert response.status_code == 422
    assert await db_session.scalar(select(func.count(UserRewardGrant.id))) == 0


@pytest.mark.asyncio
async def test_a_level_without_a_reward_is_404(async_client, auth_headers, db_session, test_user):
    await _reach(db_session, test_user, 6)
    assert (await async_client.post(f"{BASE}/6/claim", headers=auth_headers)).status_code == 404


@pytest.mark.asyncio
async def test_requires_login(async_client):
    assert (await async_client.get(BASE)).status_code in (401, 403)
