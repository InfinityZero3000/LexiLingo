"""PUT /users/me only stores avatars from allowed https hosts; shop avatars go through equip."""
import pytest

from app.core.config import settings
from app.models.gamification import ShopItem

URL = "/api/v1/users/me"
PRESET = "https://api.dicebear.com/7.x/adventurer/svg?seed=Leo"
SOLD = "https://api.dicebear.com/7.x/adventurer/svg?seed=Zenith"


async def _put(client, headers, value):
    return await client.put(URL, json={"avatar_url": value}, headers=headers)


def _reason(response):
    return response.json()["error"]["details"]["reason"]


@pytest.mark.asyncio
async def test_a_free_preset_and_a_pasted_google_photo_are_stored(async_client, auth_headers):
    ok = await _put(async_client, auth_headers, PRESET)
    assert ok.status_code == 200, ok.text
    assert ok.json()["avatar_url"] == PRESET

    google = "https://lh3.googleusercontent.com/a/abc=s96-c"
    assert (await _put(async_client, auth_headers, google)).json()["avatar_url"] == google


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("value", "reason"),
    [
        ("https://tracker.example.com/pixel.png", "avatar_host_not_allowed"),
        ("http://api.dicebear.com/7.x/adventurer/svg?seed=Leo", "avatar_url_invalid"),
        ("javascript:alert(1)", "avatar_url_invalid"),
        ("https://user:pw@api.dicebear.com/x", "avatar_url_invalid"),
        ("https://api.dicebear.com:8443/x", "avatar_url_invalid"),
        ("https://api.dicebear.com.evil.io/x", "avatar_host_not_allowed"),
        ("https://evilgravatar.com/x", "avatar_host_not_allowed"),
        ("https://api.dicebear.com/" + "a" * 2100, "avatar_url_too_long"),
    ],
)
async def test_other_urls_are_refused_and_nothing_else_changes(
    async_client, auth_headers, test_user, value, reason
):
    response = await async_client.put(
        URL, json={"avatar_url": value, "display_name": "Changed"}, headers=auth_headers
    )

    assert response.status_code == 422, response.text
    assert _reason(response) == reason
    me = await async_client.get(URL, headers=auth_headers)
    assert me.json()["avatar_url"] is None
    assert me.json()["display_name"] == "Test User"


@pytest.mark.asyncio
async def test_only_your_own_uploaded_picture_on_our_host(
    async_client, auth_headers, test_user, monkeypatch
):
    monkeypatch.setattr(settings, "MEDIA_PUBLIC_BASE_URL", "https://api.lexilingo.me")
    own = f"https://api.lexilingo.me/media/avatars/{test_user.id}-abc123.webp"
    other = "https://api.lexilingo.me/media/avatars/00000000-0000-0000-0000-000000000000-x.webp"

    assert (await _put(async_client, auth_headers, own)).status_code == 200
    refused = await _put(async_client, auth_headers, other)
    assert refused.status_code == 422
    assert _reason(refused) == "avatar_url_not_yours"
    lookalike = await _put(async_client, auth_headers, f"https://api.lexilingo.me/admin?{test_user.id}")
    assert _reason(lookalike) == "avatar_url_not_yours"


@pytest.mark.asyncio
async def test_a_shop_avatar_cannot_be_set_without_buying_it(async_client, auth_headers, db_session):
    db_session.add(
        ShopItem(
            name="Zenith Avatar", description="d", item_type="avatar", price_gems=500,
            icon_url=SOLD, effects={"avatar_url": SOLD}, is_available=True,
        )
    )
    await db_session.commit()

    response = await _put(async_client, auth_headers, SOLD)

    assert response.status_code == 403
    assert _reason(response) == "avatar_is_shop_item"


@pytest.mark.asyncio
async def test_a_stored_avatar_is_kept_on_resend_and_empty_clears(
    async_client, auth_headers, test_user, db_session
):
    legacy = "https://cdn.example.org/old.png"
    test_user.avatar_url = legacy
    await db_session.commit()

    kept = await async_client.put(
        URL, json={"avatar_url": legacy, "display_name": "Ada"}, headers=auth_headers
    )
    assert kept.status_code == 200
    assert kept.json()["avatar_url"] == legacy

    cleared = await _put(async_client, auth_headers, "  ")
    assert cleared.status_code == 200
    assert cleared.json()["avatar_url"] is None
