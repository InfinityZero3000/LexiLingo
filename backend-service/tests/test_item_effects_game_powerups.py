"""Tests for the generic instant-consumable handler covering game power-up items."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.shop_catalog import GAME_POWERUP_ITEM_TYPES
from app.crud.games import create_game_session
from app.models.gamification import ShopItem, UserInventory
from app.models.user import User
from app.services.item_effects_service import ItemEffectsService


async def _give_item(
    db_session: AsyncSession,
    user: User,
    item_type: str,
    effects: dict,
    quantity: int = 1,
) -> UserInventory:
    shop_item = ShopItem(
        name=f"Test {item_type}",
        description="test item",
        item_type=item_type,
        price_gems=10,
        effects=effects,
        is_available=True,
    )
    db_session.add(shop_item)
    await db_session.flush()

    inventory = UserInventory(
        user_id=user.id,
        shop_item_id=shop_item.id,
        quantity=quantity,
    )
    db_session.add(inventory)
    await db_session.commit()
    return inventory


@pytest.mark.asyncio
@pytest.mark.parametrize("item_type", GAME_POWERUP_ITEM_TYPES)
async def test_instant_game_powerup_consumes_one_and_echoes_effects(
    db_session: AsyncSession,
    test_user: User,
    item_type: str,
):
    effects = {"seconds": 10} if "time" in item_type else {"chance": 0.3}
    inventory = await _give_item(db_session, test_user, item_type, effects, quantity=2)

    service = ItemEffectsService(db_session)
    success, message, applied_effects = await service.use_item(test_user.id, inventory.id)

    assert success is True
    assert message
    assert applied_effects["item_type"] == item_type
    for key, value in effects.items():
        assert applied_effects[key] == value

    await db_session.refresh(inventory)
    assert inventory.quantity == 1
    # Instant power-ups have no duration_hours, so they never become a
    # timed "active boost" like double_xp does.
    assert inventory.is_active is False
    assert inventory.expires_at is None


@pytest.mark.asyncio
async def test_instant_game_powerup_rejects_when_out_of_stock(
    db_session: AsyncSession,
    test_user: User,
):
    inventory = await _give_item(db_session, test_user, "skip_token", {}, quantity=0)

    service = ItemEffectsService(db_session)
    success, message, applied_effects = await service.use_item(test_user.id, inventory.id)

    assert success is False
    assert applied_effects is None
    assert "remaining" in message.lower()


@pytest.mark.asyncio
@pytest.mark.parametrize("stock", [1, 2])
async def test_scramble_inventory_only_charges_for_a_new_reveal(
    async_client, auth_headers, db_session, test_user, stock,
):
    inventory = await _give_item(db_session, test_user, "reveal_hint", {}, quantity=stock)
    session = await create_game_session(
        db_session,
        user_id=test_user.id,
        game_type="word_scramble",
        cefr_level="B2",
        expected_items=[{"id": "w", "answer": "enormous", "xp_value": 20}],
        session_metadata={"protocol": 2},
    )
    request = {
        "inventory_id": str(inventory.id),
        "game_session_id": str(session.id),
        "game_item_id": "w",
        "scramble_slots": ["E", "N"] + [None] * 6,
    }
    url = "/api/v1/gamification/inventory/use"
    response = await async_client.post(url, json=request, headers=auth_headers)
    assert response.status_code == 200, response.text
    assert response.json()["data"]["effects_applied"]["reveal"] == {"position": 2, "letter": "O"}

    # A retry after a lost reply restores the paid O without spending another.
    response = await async_client.post(url, json=request, headers=auth_headers)
    assert response.status_code == 200, response.text
    replay = response.json()["data"]["effects_applied"]
    assert replay["replayed"] and replay["reveal"] == {"position": 2, "letter": "O"}
    for slots in (list("ENORMOUS"), list("EEEEEEEE")):
        response = await async_client.post(
            url, json={**request, "scramble_slots": slots}, headers=auth_headers,
        )
        assert response.status_code == 400, response.text
    await db_session.refresh(inventory)
    assert inventory.quantity == stock - 1
    if stock == 1:
        # Recovery of the last paid tile must not grant the next one.
        response = await async_client.post(
            url, json={**request, "scramble_slots": ["E", "N", "O"] + [None] * 5}, headers=auth_headers,
        )
        assert response.status_code == 400, response.text
        await db_session.refresh(session)
        assert session.session_data["revealed_positions"] == {"w": [2]}
