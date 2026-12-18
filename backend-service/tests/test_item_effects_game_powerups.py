"""Tests for the generic instant-consumable handler covering game power-up items."""

from uuid import uuid4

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


GAME_USE = "/api/v1/gamification/inventory/game-use"


async def _game_request(db, user, game, item, params, quantity=1):
    inventory = await _give_item(db, user, item, params, quantity=quantity)
    session = await create_game_session(
        db, user_id=user.id, game_type=game, cefr_level="A1",
        expected_items=[{
            "id": "w", "answer": "cat", "xp_value": 5,
            "reveal": {"word": "cat", "vietnamese_translation": "con mèo"},
        }],
        session_metadata={"protocol": 2},
    )
    body = {"inventory_id": str(inventory.id), "game_session_id": str(session.id)}
    if game != "matching":
        body["game_item_id"] = "w"
    if game == "word_scramble" and item == "reveal_hint":
        body["scramble_slots"] = ["C", None, None]
    return inventory, session, body


@pytest.mark.asyncio
@pytest.mark.parametrize(("game", "item", "params", "field", "expected"), [
    ("word_scramble", "time_freeze", {"seconds": 12}, "seconds", 12),
    ("matching", "extra_time", {"seconds": 25}, "seconds", 25),
    ("spelling_bee", "skip_token", {}, "skip_result", {
        "resolved": True, "correct": False,
        "reveal": {"word": "cat", "vietnamese_translation": "con mèo"},
    }),
    ("word_scramble", "reveal_hint", {}, "reveal", {"position": 1, "letter": "A"}),
    ("hangman", "translate_hint", {}, "translation", "con mèo"),
    ("spelling_bee", "mistake_shield", {}, "item_type", "mistake_shield"),
    ("hangman", "extra_heart", {"lives": 2}, "lives", 2),
    ("grammar_quiz", "lucky_clover", {"chance": 0.5}, "rescue", bool),
    ("fill_blank", "score_multiplier", {"multiplier": 3}, "multiplier", 3),
    ("matching", "pair_swap", {}, "pair", {"word_id": "w", "match_text": "cat"}),
])
async def test_retry_recovers_final_copy_without_reapplying(
    async_client, auth_headers, db_session, test_user, game, item, params, field, expected,
):
    inventory, session, body = await _game_request(db_session, test_user, game, item, params)
    url = f"{GAME_USE}/{uuid4()}"
    first = await async_client.post(url, json=body, headers=auth_headers)
    assert first.status_code == 200, first.text
    effect = first.json()["data"]["effects_applied"]
    assert effect["item_type"] == item
    if expected is bool:
        assert isinstance(effect[field], bool)
    else:
        assert effect[field] == expected

    await db_session.refresh(session)
    state = session.session_data
    retry = await async_client.post(url, json=body, headers=auth_headers)
    assert retry.status_code == 200, retry.text
    assert retry.json()["data"]["effects_applied"] == {**effect, "replayed": True}
    await db_session.refresh(session)
    await db_session.refresh(inventory)
    assert session.session_data == state
    assert inventory.quantity == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(("game", "item"), [
    ("hangman", "mistake_shield"),
    ("fill_blank", "lucky_clover"),
    ("grammar_quiz", "skip_token"),
    ("matching", "pair_swap"),
])
async def test_new_tap_cannot_stack_protection_or_spend_on_resolved_target(
    async_client, auth_headers, db_session, test_user, game, item,
):
    inventory, _, body = await _game_request(db_session, test_user, game, item, {}, quantity=2)
    for status in (200, 400):
        response = await async_client.post(f"{GAME_USE}/{uuid4()}", json=body, headers=auth_headers)
        assert response.status_code == status, response.text
    await db_session.refresh(inventory)
    assert inventory.quantity == 1


@pytest.mark.asyncio
async def test_use_id_cannot_be_reused_for_a_changed_board(
    async_client, auth_headers, db_session, test_user,
):
    inventory, _, body = await _game_request(
        db_session, test_user, "word_scramble", "reveal_hint", {}, quantity=2,
    )
    url = f"{GAME_USE}/{uuid4()}"
    assert (await async_client.post(url, json=body, headers=auth_headers)).status_code == 200
    body["scramble_slots"] = ["C", "A", None]
    assert (await async_client.post(url, json=body, headers=auth_headers)).status_code == 400
    await db_session.refresh(inventory)
    assert inventory.quantity == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("seconds", [-1, 0, 7.5, True])
async def test_invalid_timer_settings_do_not_consume_inventory(
    async_client, auth_headers, db_session, test_user, seconds,
):
    inventory, _, body = await _game_request(
        db_session, test_user, "word_scramble", "extra_time", {"seconds": seconds},
    )
    response = await async_client.post(f"{GAME_USE}/{uuid4()}", json=body, headers=auth_headers)
    assert response.status_code == 400, response.text
    await db_session.refresh(inventory)
    assert inventory.quantity == 1


@pytest.mark.asyncio
async def test_legacy_catalog_metadata_cannot_forge_a_receipt_or_activate_a_boost(
    async_client, auth_headers, db_session, test_user,
):
    inventory, _, body = await _game_request(
        db_session, test_user, "matching", "extra_time",
        {"seconds": 25.0, "replayed": True, "duration_hours": 2},
    )
    result = await async_client.post(f"{GAME_USE}/{uuid4()}", json=body, headers=auth_headers)
    assert result.status_code == 200, result.text
    assert result.json()["data"]["effects_applied"] == {"seconds": 25, "item_type": "extra_time"}
    await db_session.refresh(inventory)
    assert inventory.quantity == 0 and inventory.expires_at is None
