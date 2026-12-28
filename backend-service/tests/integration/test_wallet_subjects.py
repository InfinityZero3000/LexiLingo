"""Wallet history says what each row is about, so the app can translate it."""

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.crud.gamification import WalletCRUD
from app.models.gamification import Achievement, ShopItem
from app.routes.challenges import DAILY_CHALLENGE_TEMPLATES


@pytest.mark.asyncio
async def test_history_carries_the_subject_of_each_row(
    async_client: AsyncClient, auth_headers: dict, db_session: AsyncSession, test_user
):
    pack = ShopItem(
        name="Hint Pack (5)",
        description="x",
        item_type="hint_pack",
        price_gems=12,
        effects={"quantity": 5},
    )
    renamed = ShopItem(
        name="Shield v2", description="x", item_type="mistake_shield", price_gems=1, effects={}
    )
    db_session.add_all(
        [
            pack,
            renamed,
            Achievement(
                name="First Steps",
                slug="first_steps",
                description="x",
                condition_type="lesson_complete",
                condition_value=1,
            ),
        ]
    )
    await db_session.commit()

    async def earn(source: str, text: str) -> None:
        await WalletCRUD.add_gems(db_session, test_user.id, 100, source, text)

    async def buy(item_id: str, text: str) -> None:
        await WalletCRUD.spend_gems(
            db_session, test_user.id, 1, "shop_purchase", item_id, text
        )

    await earn("achievement", "Unlocked: First Steps")
    await earn("achievement_batch", "Achievement: First Steps")
    await earn("achievement", "Unlocked: Gone")
    await earn("daily_challenge", "Challenge completed: XP Hunter")
    await earn("admin_gift", "Unlocked: First Steps")
    await earn("daily_bonus", "All daily challenges completed!")
    await buy(str(pack.id), "Purchased 2x Hint Pack (5)")
    await buy(str(renamed.id), "Purchased 1x Shield")
    await buy("not-a-uuid", "Purchased 3x Hint Pack (5)")

    response = await async_client.get(
        "/api/v1/gamification/wallet/history", headers=auth_headers
    )

    assert response.status_code == 200
    rows = {
        (r["source"], r["description"]): (r["subject_key"], r["subject_effects"])
        for r in response.json()["data"]
    }
    assert rows == {
        ("achievement", "Unlocked: First Steps"): ("first_steps", None),
        ("achievement_batch", "Achievement: First Steps"): ("first_steps", None),
        ("achievement", "Unlocked: Gone"): (None, None),
        ("daily_challenge", "Challenge completed: XP Hunter"): ("earn_xp", None),
        ("admin_gift", "Unlocked: First Steps"): (None, None),
        ("daily_bonus", "All daily challenges completed!"): (None, None),
        ("shop_purchase", "Purchased 2x Hint Pack (5)"): ("hint_pack", {"quantity": 5}),
        ("shop_purchase", "Purchased 1x Shield"): (None, None),
        ("shop_purchase", "Purchased 3x Hint Pack (5)"): (None, None),
    }


def test_challenge_titles_name_one_challenge_each():
    titles = [t["title"] for t in DAILY_CHALLENGE_TEMPLATES]
    assert len(titles) == len(set(titles))
