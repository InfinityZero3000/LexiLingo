"""The public word of the day and the size and revision of the catalogue it is picked from."""

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import build_cache_key, get_cached, set_cached
from app.crud.vocabulary import _public_condition, _reviewable_conditions
from app.models.vocabulary import VocabularyItem
from app.schemas.vocabulary import VocabularyItemResponse


async def catalog_snapshot(db: AsyncSession) -> tuple[int, str]:
    """Keep the size and revision together so a cold daily lookup needs only two queries."""
    key = "vocab_revision:v3"
    cached = await get_cached(key)
    if cached is not None:
        return cached["count"], cached["revision"]

    # The count is of words that may be shown (word of the day picks by it); the stamp
    # sums every updated_at so commits out of timestamp order are visible.
    result = await db.execute(
        select(
            func.count(VocabularyItem.id).filter(
                *_reviewable_conditions(), _public_condition()
            ),
            func.sum(func.extract("epoch", VocabularyItem.updated_at)),
        )
    )
    count, stamp = result.one()
    token = f"{count}-{stamp or 0}"
    await set_cached(key, {"count": count, "revision": token}, ttl=3)
    return count, token


async def word_of_the_day(db: AsyncSession) -> VocabularyItemResponse | None:
    """The same word for everyone on one UTC day; None while nothing can be shown."""
    # One word per UTC day for everyone (public, cached); not a learner day.
    today = datetime.now(UTC).date()
    total, revision = await catalog_snapshot(db)
    cache_key = build_cache_key("word_of_day:v2", revision=revision, date=str(today))
    cached = await get_cached(cache_key)
    if cached:
        return VocabularyItemResponse.model_validate(cached)

    if total == 0:
        return None

    offset = today.toordinal() % total
    item_result = await db.execute(
        select(VocabularyItem)
        .where(*_reviewable_conditions(), _public_condition())
        .order_by(VocabularyItem.created_at, VocabularyItem.id)
        .offset(offset)
        .limit(1)
    )
    item = item_result.scalar_one_or_none()
    if item is None:
        return None

    response = VocabularyItemResponse.model_validate(item)
    await set_cached(cache_key, response.model_dump(mode="json"), ttl=86400)
    return response
