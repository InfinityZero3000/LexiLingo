"""Which avatar URLs a learner may set on their own profile.

Avatars are shown to other learners (leaderboard, friends), so an arbitrary URL would let one
learner make every viewer's device call a host of their choosing. Shop avatars are bought and
equipped through `/gamification/inventory/avatar/equip`, never set here.
"""
from urllib.parse import urlsplit

from fastapi import status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.refusal import refusal
from app.models.gamification import ShopItem
from app.models.user import User

MAX_AVATAR_URL_LENGTH = 500  # users.avatar_url

# Free preset avatars and photos people commonly paste.
EXTERNAL_AVATAR_HOSTS = ("api.dicebear.com", "gravatar.com", "googleusercontent.com")


def _host_allowed(host: str, allowed: tuple[str, ...]) -> bool:
    return any(host == entry or host.endswith(f".{entry}") for entry in allowed)


def _own_media_hosts() -> tuple[str, ...]:
    hosts = {urlsplit(url).hostname for url in (settings.MEDIA_PUBLIC_BASE_URL, settings.API_PUBLIC_URL)}
    return tuple(sorted(host.lower() for host in hosts if host))


def _refuse(reason: str, message: str, code: int = status.HTTP_422_UNPROCESSABLE_CONTENT):
    return refusal(code, message, {"reason": reason, "field": "avatar_url"})


async def checked_avatar_url(db: AsyncSession, user: User, value: str | None) -> str | None:
    """The value to store, or a refusal. Empty clears; the current value is always kept."""
    text = (value or "").strip()
    if not text:
        return None
    if text == (user.avatar_url or ""):
        return user.avatar_url
    if len(text) > MAX_AVATAR_URL_LENGTH:
        raise _refuse("avatar_url_too_long", "Avatar URL is too long.")
    try:
        parts = urlsplit(text)
        host = (parts.hostname or "").lower()
        port = parts.port
    except ValueError:
        raise _refuse("avatar_url_invalid", "Avatar URL is not a valid URL.") from None
    if parts.scheme != "https" or not host or parts.username or parts.password or port not in (None, 443):
        raise _refuse("avatar_url_invalid", "Avatar URL must be a plain https:// address.")

    if _host_allowed(host, _own_media_hosts()):
        if not parts.path.startswith((f"/media/avatars/{user.id}-", f"/static/avatars/{user.id}-")):
            raise _refuse("avatar_url_not_yours", "Upload the picture to use it as your avatar.")
        return text
    if not _host_allowed(host, EXTERNAL_AVATAR_HOSTS):
        raise _refuse("avatar_host_not_allowed", "Avatars from this site are not allowed.")

    sold = await db.scalar(
        select(ShopItem.id).where(
            ShopItem.item_type == "avatar",
            (ShopItem.icon_url == text) | (ShopItem.effects["avatar_url"].as_string() == text),
        ).limit(1)
    )
    if sold is not None:
        raise _refuse(
            "avatar_is_shop_item",
            "This avatar is sold in the shop: buy it, then equip it from your inventory.",
            status.HTTP_403_FORBIDDEN,
        )
    return text
