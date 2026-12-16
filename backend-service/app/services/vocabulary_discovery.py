"""Trusted fresh vocabulary and durable per-learner daily assignments."""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, date, datetime, timedelta
from functools import cache
from typing import Any

from sqlalchemy import and_, bindparam, case, cast, exists, func, or_, select, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.db_types import GUID
from app.crud.vocabulary import _valid_definition_conditions
from app.models.course import Course
from app.models.learner_state import LearnerConceptState
from app.models.product_event import ProductEvent
from app.models.vocabulary import (
    UserVocabulary,
    VocabularyDailyWord,
    VocabularyFeedback,
    VocabularyItem,
)

VERIFIED_CEFR_SOURCES = ("cefr_j", "octanove", "manual")
_UUID_PATTERN = r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"


def _trusted_word():
    published = exists(
        select(Course.id).where(
            Course.id == VocabularyItem.course_id, Course.is_published.is_(True)
        )
    )
    return (
        VocabularyItem.content_status == "trusted",
        VocabularyItem.cefr_source.in_(VERIFIED_CEFR_SOURCES),
        VocabularyItem.is_basic.is_(False),
        VocabularyItem.normalized_word != "",
        or_(VocabularyItem.course_id.is_(None), published),
        *_valid_definition_conditions(),
    )


def eligibility_params(user_id: uuid.UUID) -> dict:
    now = datetime.now(UTC)
    return {
        "learner_id": user_id,
        "skip_since": now - timedelta(days=30),
        "seen_since": now - timedelta(days=7),
    }


@cache
def eligible_words(*, by_id: bool = False, after: bool = False):
    """SQL exclusions run before LIMIT and cover every POS of a normalized word."""
    user_id = bindparam("learner_id")
    saved_word = aliased(VocabularyItem)
    feedback_word = aliased(VocabularyItem)
    impression_word = aliased(VocabularyItem)
    saved = exists(
        select(UserVocabulary.id)
        .join(saved_word, saved_word.id == UserVocabulary.vocabulary_id)
        .where(
            UserVocabulary.user_id == user_id,
            saved_word.normalized_word == VocabularyItem.normalized_word,
        )
    )
    feedback = exists(
        select(VocabularyFeedback.user_id)
        .join(feedback_word, feedback_word.id == VocabularyFeedback.vocabulary_id)
        .where(
            VocabularyFeedback.user_id == user_id,
            feedback_word.normalized_word == VocabularyItem.normalized_word,
            or_(
                VocabularyFeedback.action == "known",
                (VocabularyFeedback.action == "skip")
                & (VocabularyFeedback.updated_at >= bindparam("skip_since")),
            ),
        )
    )
    event_item_id = ProductEvent.properties["item_id"].as_string()
    # Cast the event value rather than the indexed vocabulary PK. Guard the
    # cast because product event properties are user-provided strings.
    impression_id = case((event_item_id.regexp_match(_UUID_PATTERN), cast(event_item_id, GUID())))
    impression = exists(
        select(ProductEvent.id)
        .join(impression_word, impression_word.id == impression_id)
        .where(
            ProductEvent.user_id == user_id,
            ProductEvent.event_name == "content_interaction",
            ProductEvent.properties["item_type"].as_string() == "vocab",
            ProductEvent.properties["action"].as_string() == "impression",
            ProductEvent.created_at >= bindparam("seen_since"),
            impression_word.normalized_word == VocabularyItem.normalized_word,
        )
    )
    mastered = exists(
        select(LearnerConceptState.id).where(
            LearnerConceptState.user_id == user_id,
            LearnerConceptState.concept_id
            == "vocab:" + func.replace(VocabularyItem.normalized_word, " ", "_"),
            LearnerConceptState.mastery_probability >= 0.9,
        )
    )
    query = select(VocabularyItem).where(
        *_trusted_word(),
        ~saved,
        ~feedback,
        ~impression,
        ~mastered,
    )
    if by_id:
        return query.where(VocabularyItem.id.in_(bindparam("word_ids", expanding=True)))
    query = query.where(VocabularyItem.difficulty_level == bindparam("band"))
    if after:
        query = query.where(
            or_(
                VocabularyItem.usage_frequency < bindparam("frequency"),
                and_(
                    VocabularyItem.usage_frequency == bindparam("frequency"),
                    tuple_(VocabularyItem.normalized_word, VocabularyItem.id)
                    > tuple_(bindparam("last_word"), bindparam("last_id")),
                ),
            )
        )
    return query.order_by(
        VocabularyItem.usage_frequency.desc(), VocabularyItem.normalized_word, VocabularyItem.id
    ).limit(bindparam("page_size"))


async def fresh_vocabulary(
    db: AsyncSession, user_id: uuid.UUID, profile: dict[str, Any], limit: int = 40
) -> list[VocabularyItem]:
    """Build a bounded pool across allowed levels, applying policy band quotas."""
    from app.services.rec_policy import allowed_levels, quotas

    if limit <= 0:
        return []
    targets = quotas(profile, limit)
    params = eligibility_params(user_id)
    selected: list[VocabularyItem] = []
    seen: set[str] = set()
    cursors = {}
    exhausted = set()

    async def take(level: str, count: int) -> None:
        # Keyset pagination allows POS de-duplication and sparse-band refill
        # without hydrating a full page for every level on the common path.
        while count > 0 and level not in exhausted:
            cursor = cursors.get(level)
            args = {**params, "band": level, "page_size": count}
            if cursor:
                args.update(cursor)
            rows = list(await db.scalars(eligible_words(after=bool(cursor)), args))
            if len(rows) < count:
                exhausted.add(level)
            for item in rows:
                if item.normalized_word not in seen:
                    selected.append(item)
                    seen.add(item.normalized_word)
                    count -= 1
            if rows:
                last = rows[-1]
                cursors[level] = {
                    "frequency": last.usage_frequency,
                    "last_word": last.normalized_word,
                    "last_id": last.id,
                }

    for level, count in targets.items():
        await take(level, count)
    # Never fill shortages with stretch levels beyond their explicit quota.
    for level in allowed_levels(profile):
        await take(level, limit - len(selected))
    return selected


async def personalized_word_of_day(
    db: AsyncSession, user_id: uuid.UUID, profile: dict[str, Any], *, day: date | None = None
) -> VocabularyItem | None:
    """Return the same persisted selection to the app and push for a UTC day.

    The caller commits. A conflict from simultaneous app/push requests reuses
    the winning selection and only records one durable impression event.
    """
    day = day or datetime.now(UTC).date()
    assignment = (
        select(VocabularyItem)
        .join(VocabularyDailyWord, VocabularyDailyWord.vocabulary_id == VocabularyItem.id)
        .where(
            VocabularyDailyWord.user_id == user_id,
            VocabularyDailyWord.utc_date == day,
            *_trusted_word(),
        )
    )
    existing = await db.scalar(assignment)
    if existing is not None:
        return existing
    if await db.get(VocabularyDailyWord, (user_id, day)) is not None:
        # A revoked assignment stays revoked for the day instead of leaking
        # stale content or cycling until a different word happens to be chosen.
        return None
    candidates = await fresh_vocabulary(db, user_id, profile)
    if not candidates:
        return None
    seed = hashlib.blake2b(f"{user_id}:{day}".encode(), digest_size=8).digest()
    chosen = candidates[int.from_bytes(seed, "big") % len(candidates)]
    now = datetime.now(UTC)
    inserted = await db.scalar(
        insert(VocabularyDailyWord)
        .values(user_id=user_id, utc_date=day, vocabulary_id=chosen.id, created_at=now)
        .on_conflict_do_nothing(index_elements=["user_id", "utc_date"])
        .returning(VocabularyDailyWord.vocabulary_id)
    )
    if inserted is not None:
        db.add(
            ProductEvent(
                event_id=uuid.uuid5(uuid.NAMESPACE_URL, f"lexilingo:daily-word:{user_id}:{day}"),
                user_id=user_id,
                event_name="content_interaction",
                source="word_of_day",
                properties={
                    "item_id": str(chosen.id),
                    "item_type": "vocab",
                    "action": "impression",
                    "surface": "home",
                },
                client_timestamp=now,
                created_at=now,
            )
        )
        await db.flush()
    return await db.scalar(assignment)
