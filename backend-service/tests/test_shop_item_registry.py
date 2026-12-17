"""ITEM_TYPE_REGISTRY is the one list of item types; everything else agrees with it."""

import pytest
from httpx import AsyncClient

from app.core.shop_catalog import ITEM_TYPE_REGISTRY, SHOP_CATALOG
from app.services.item_effects_service import ItemEffectsService
from app.services.shop_item_validation import validate_item


def test_every_registered_type_can_be_used():
    usable = set(ItemEffectsService.ITEM_HANDLERS) | ItemEffectsService.COSMETIC_ITEM_TYPES
    usable.add("bundle")  # opened at purchase, never used from the inventory
    assert set(ITEM_TYPE_REGISTRY) == usable


@pytest.mark.parametrize("item", SHOP_CATALOG, ids=lambda item: item["name"])
def test_every_seeded_item_is_valid(item):
    assert validate_item(item["item_type"], item["effects"]) == []


@pytest.mark.parametrize(
    ("item_type", "effects", "fragment"),
    [
        ("theme", {}, "has no effect"),
        ("time_freeze", {"secs": 10}, "effects.secs is not used"),
        ("time_freeze", {"seconds": 600}, "at most 30"),
        ("time_freeze", {"seconds": 2.5}, "whole number"),
        ("time_freeze", {"seconds": True}, "must be a number"),
        ("lucky_clover", {"chance": 0}, "at least 0.05"),
        ("reveal_hint", {"mode": "word"}, "one of letter"),
    ],
)
def test_unusable_items_are_named(item_type, effects, fragment):
    problems = validate_item(item_type, effects)
    assert any(fragment in p for p in problems), problems


@pytest.mark.asyncio
async def test_changing_only_the_type_is_checked_against_stored_effects(
    async_client: AsyncClient, admin_headers: dict
):
    created = await async_client.post(
        "/api/v1/admin/shop",
        headers=admin_headers,
        json={
            "name": "Freeze",
            "description": "d",
            "item_type": "time_freeze",
            "price_gems": 10,
            "effects": {"seconds": 10},
        },
    )
    item_id = created.json()["data"]["id"]

    response = await async_client.put(
        f"/api/v1/admin/shop/{item_id}",
        headers=admin_headers,
        json={"item_type": "lucky_clover"},
    )

    assert response.status_code == 422
    assert "effects.seconds is not used by lucky_clover" in response.text


@pytest.mark.asyncio
async def test_item_types_endpoint_lists_the_registry(
    async_client: AsyncClient, auth_headers: dict
):
    response = await async_client.get(
        "/api/v1/gamification/item-types", headers=auth_headers
    )
    assert response.status_code == 200
    types = {row["item_type"]: row for row in response.json()["data"]}
    assert set(types) == set(ITEM_TYPE_REGISTRY)
    assert types["time_freeze"]["params"]["seconds"]["max"] == 30
    assert "game:hangman" in types["extra_heart"]["usable_in"]
