"""Rank immutable snapshots. Only the backend catalog supplies IDs, metadata and links."""

import asyncio
import logging
import uuid

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import compute_cache_version, get_cached, set_cached
from app.schemas.recommendation import RecommendationItem, RecommendationResponse
from app.services import rec_policy
from app.services.recommendation_client import RecommendationClient
from app.services.vocabulary_discovery import eligibility_params, eligible_words

log = logging.getLogger(__name__)
_pending: dict[str, asyncio.Task[RecommendationResponse]] = {}


class _Score(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    item_id: str
    item_type: str
    score: float
    reason: str = ""
    reason_code: str | None = None
    reason_args: dict[str, str] = Field(default_factory=dict)
    features: dict[str, float] = Field(default_factory=dict)


def display_item(item: dict, profile: dict) -> RecommendationItem:
    payload = item["payload"]
    fallback = (
        "due"
        if payload.get("is_due")
        else "progress"
        if item["item_type"] == "lesson"
        else "goal"
        if payload.get("goal_fit")
        else "skill"
        if payload.get("skill_fit")
        else "level"
    )
    return RecommendationItem.model_validate(
        {
            **item,
            "recommendation_id": str(uuid.uuid4()),
            "difficulty_band": rec_policy.difficulty_band(item, profile),
            "reason_code": item.get("reason_code") or fallback,
        }
    )


def _ordered(pool: list[dict], ranked: dict | None) -> list[dict] | None:
    if not ranked or not ranked.get("recommendations") or ranked.get("metadata", {}).get("error"):
        return None
    eligible = {(row["item_type"], row["item_id"]): row for row in pool}
    ordered = []
    try:
        for raw in ranked["recommendations"]:
            score = _Score.model_validate(raw)
            source = eligible.pop((score.item_type, score.item_id))
            ordered.append({**source, **score.model_dump()})
    except (ValidationError, KeyError, TypeError):
        log.warning("Rejected invalid or ineligible recommendation ranking")
        return None
    return ordered + list(eligible.values())


def _vocab_key(uid, limit, profile):
    # State epoch versions concept scores. Exclude the candidate-specific lookup.
    digest = compute_cache_version({k: v for k, v in profile.items() if k != "mastery"})
    return f"rec:words:v{rec_policy.VERSION}:{uid}:{limit}:{digest}"


async def cached_words(db: AsyncSession, uid: uuid.UUID, limit: int, profile: dict):
    """Check only the displayed rows on repeat visits. Never serve stale exclusions."""
    from app.services.recommendation_service import _word_item

    raw = await get_cached(_vocab_key(uid, limit, profile))
    if not raw:
        return None
    try:
        response = RecommendationResponse.model_validate(raw)
        ids = {uuid.UUID(item.item_id) for item in response.items}
    except ValueError:
        return None
    if len(ids) != limit:
        return None
    rows = await db.scalars(
        eligible_words(by_id=True), {**eligibility_params(uid), "word_ids": list(ids)}
    )
    current = {str(row.id): _word_item(row, False) for row in rows}
    for item in response.items:
        word = current.get(item.item_id)
        if not word or item.item_type != "vocab":
            return None
        if any(getattr(item, k) != word[k] for k in ("level", "title", "description", "topic")):
            return None
        if word["payload"]["pronunciation"] != item.payload.get("pronunciation"):
            return None
    return response.model_copy(update={"cache_hit": True})


async def rank_snapshot(
    user_id: uuid.UUID, surface: str, limit: int, profile: dict, candidates: list[dict]
) -> RecommendationResponse:
    # Recompute eligibility before any cache lookup. Even without Redis invalidations,
    # edits, reviews, saves, completion, level and publication changes change the key.
    version = profile.get("strategy_version", "1")
    fingerprint = compute_cache_version([profile, candidates])
    key = f"rec:resp:v{version}:{user_id}:{surface}:{limit}:{fingerprint}"
    task = _pending.get(key)
    if task is None:
        task = asyncio.create_task(
            _rank(key, version, user_id, surface, limit, profile, candidates)
        )
        _pending[key] = task
        task.add_done_callback(lambda _: _pending.pop(key, None))
    # Share even failures. One disconnected caller must not cancel the whole batch.
    return await asyncio.shield(task)


async def _rank(
    key, version, user_id, surface, limit, profile, candidates
) -> RecommendationResponse:
    words = surface == "vocab" and version == rec_policy.VERSION
    cached = None if words else await get_cached(key)
    if cached:
        try:
            response = RecommendationResponse.model_validate(cached)
            valid = {(item["item_type"], item["item_id"]) for item in candidates}
            if all((item.item_type, item.item_id) in valid for item in response.items):
                return response.model_copy(update={"cache_hit": True})
        except ValidationError:
            pass
    v2 = version == rec_policy.VERSION
    count = len(candidates) if v2 and surface == "vocab" else limit
    result = None
    if candidates:
        try:
            result = await asyncio.wait_for(
                RecommendationClient().rank(
                    user_id=str(user_id),
                    surface=surface,
                    k=min(count, 50),
                    profile=profile,
                    candidates=candidates,
                ),
                timeout=4.0,
            )
        except TimeoutError:
            log.warning("Recommendation rank timeout")
    ordered = _ordered(candidates, result)
    degraded = ordered is None and bool(candidates)
    if ordered is None:
        ordered = sorted(candidates, key=lambda row: not row["payload"].get("is_due", False))
    if v2 and surface == "vocab":
        ordered = rec_policy.select_words(ordered, profile, limit)
    elif v2 and surface == "home":
        # One optional review, no stretch outside the explicit discovery quota.
        ordered = [
            item
            for item in ordered
            if item["item_type"] != "vocab"
            or item["payload"].get("is_due")
            or item["level"] in rec_policy.allowed_levels(profile)
        ]
        if degraded:
            ordered = _mixed_fallback(ordered)
    meta = (result or {}).get("metadata") or {}
    response = RecommendationResponse(
        items=[display_item(row, profile) for row in ordered[:limit]],
        surface=surface,
        strategy_version=version,
        learner_level=profile["level"],
        strategy=("local" if degraded else "rec_graph") if v2 else "legacy",
        degraded=degraded or bool(meta.get("embedding_degraded")),
        cache_hit=bool(meta.get("cache_hit")),
        latency_ms=meta.get("latency_ms", 0) if isinstance(meta.get("latency_ms"), int) else 0,
    )
    if response.items and not response.degraded:
        cache_key = _vocab_key(user_id, limit, profile) if words else key
        await set_cached(cache_key, response.model_dump(mode="json"), ttl=90)
    return response


def _mixed_fallback(ordered: list[dict]) -> list[dict]:
    """Keep one of each available category above the fold even without AI."""
    first = {}
    rest = []
    for row in ordered:
        if row["item_type"] in first:
            rest.append(row)
        else:
            first[row["item_type"]] = row
    return list(first.values()) + rest
