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


@pytest.mark.asyncio
async def test_badges_use_catalog_and_ownership_without_awarding(
    async_client, auth_headers, db_session, test_user, admin_user
):
    from app.models.gamification import Achievement, UserAchievement

    def badge(level, hidden=False):
        return Achievement(
            name=f"Level {level}", slug=f"level_{level}", description=f"Reach level {level}",
            condition_type="numeric_level", condition_value=level,
            category="level", rarity="rare", xp_reward=40, gems_reward=20,
            is_hidden=hidden,
        )

    normal = badge(25)
    badge_only = badge(100)
    secret = badge(300, hidden=True)
    earned_secret = badge(500, hidden=True)
    unrelated = Achievement(
        name="XP 25", slug="xp_25", description="Reach 25 XP",
        condition_type="xp_earned", condition_value=25, category="xp",
    )
    db_session.add_all([normal, badge_only, secret, earned_secret, unrelated])
    await db_session.flush()
    db_session.add_all([
        UserAchievement(user_id=test_user.id, achievement_id=normal.id),
        UserAchievement(user_id=test_user.id, achievement_id=earned_secret.id),
        UserAchievement(user_id=admin_user.id, achievement_id=secret.id),
    ])
    await _reach(db_session, test_user, 25)
    response = await async_client.get(BASE, headers=auth_headers)
    assert response.status_code == 200, response.text
    rows = response.json()["data"]["level_badges"]
    assert [row["achievement"]["slug"] for row in rows] == [
        "level_25", "level_100", "level_500",
    ]
    assert [row["is_unlocked"] for row in rows] == [True, False, True]
    assert rows[1]["xp_required"] == total_xp_for_level(100)
    assert rows[0]["achievement"]["gems_reward"] == 20
    assert _by_level(response.json())[25]["status"] == "claimable"
    assert await db_session.scalar(select(func.count(UserRewardGrant.id))) == 0
    assert await db_session.scalar(select(func.count(UserAchievement.id))) == 3


@pytest.mark.asyncio
async def test_stale_numeric_level_cannot_create_or_hide_reward(
    async_client, auth_headers, db_session, test_user
):
    await _reach(db_session, test_user, 4)
    test_user.numeric_level = 99
    await db_session.commit()
    response = await async_client.get(BASE, headers=auth_headers)
    assert response.json()["data"]["numeric_level"] == 4
    assert _by_level(response.json())[5]["status"] == "locked"
    assert (await async_client.post(f"{BASE}/5/claim", headers=auth_headers)).status_code == 422
    await _reach(db_session, test_user, 5)
    test_user.numeric_level = 1
    await db_session.commit()
    response = await async_client.get(BASE, headers=auth_headers)
    assert _by_level(response.json())[5]["status"] == "claimable"
    assert (await async_client.post(f"{BASE}/5/claim", headers=auth_headers)).status_code == 200
