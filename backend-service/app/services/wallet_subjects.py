"""What a gem ledger row is about, as a key the app can translate."""

import re
from collections.abc import Mapping, Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.gamification import Achievement, ShopItem, WalletTransaction

_NAMED = {
    "achievement": re.compile(r"^Unlocked: (.+)$"),
    "achievement_batch": re.compile(r"^Achievement: (.+)$"),
    "daily_challenge": re.compile(r"^Challenge completed: (.+)$"),
    "shop_purchase": re.compile(r"^Purchased \d+x (.+)$"),
}

Subject = tuple[str, dict[str, Any] | None]


def _as_uuid(value: str | None) -> UUID | None:
    try:
        return UUID(value) if value else None
    except ValueError:
        return None


async def wallet_subjects(
    db: AsyncSession,
    transactions: Sequence[WalletTransaction],
    challenge_ids: Mapping[str, str],
) -> dict[UUID, Subject]:
    """Row id -> (achievement slug, challenge id or item type, item effects).

    Matched by the name written in the row, so a row whose subject was renamed
    or deleted since is left out and keeps its own text.
    """
    names: dict[UUID, tuple[str, str]] = {}
    for row in transactions:
        pattern = _NAMED.get(row.source or "")
        match = pattern.match(row.description or "") if pattern else None
        if match:
            names[row.id] = (row.source, match[1])

    achievement_names = {n for s, n in names.values() if s.startswith("achievement")}
    slugs: dict[str, str] = {}
    if achievement_names:
        found = await db.execute(
            select(Achievement.name, Achievement.slug).where(
                Achievement.name.in_(achievement_names), Achievement.slug.is_not(None)
            )
        )
        slugs = {name: slug for name, slug in found}

    bought = {
        row.id: item_id
        for row in transactions
        if row.id in names
        and row.source == "shop_purchase"
        and (item_id := _as_uuid(row.reference_id))
    }
    items: dict[UUID, tuple[str, str, dict[str, Any] | None]] = {}
    if bought:
        found = await db.execute(
            select(ShopItem.id, ShopItem.name, ShopItem.item_type, ShopItem.effects).where(
                ShopItem.id.in_(set(bought.values()))
            )
        )
        items = {row_id: (name, kind, effects) for row_id, name, kind, effects in found}

    subjects: dict[UUID, Subject] = {}
    for row_id, (source, name) in names.items():
        if source == "shop_purchase":
            item = items.get(bought.get(row_id))
            if item and item[0] == name:
                subjects[row_id] = (item[1], item[2])
            continue
        key = challenge_ids.get(name) if source == "daily_challenge" else slugs.get(name)
        if key:
            subjects[row_id] = (key, None)
    return subjects
