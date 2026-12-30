"""Personalized recommendations, next steps and durable explicit feedback."""

import logging
from datetime import UTC, datetime
from time import perf_counter
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db, release_read_transaction
from app.core.dependencies import get_current_user
from app.crud.vocabulary import _reviewable_conditions
from app.models.product_event import ProductEvent
from app.models.user import User
from app.models.vocabulary import VocabularyFeedback, VocabularyItem
from app.routes.product_events import signal_content_interaction
from app.schemas.common import ApiResponse
from app.schemas.recommendation import LearningPath, RecommendationFeedback, RecommendationResponse
from app.services import rec_policy
from app.services.course_discovery import discover_courses
from app.services.rec_ranking import cached_words, display_item, rank_snapshot
from app.services.recommendation_service import (
    _lesson_candidates,
    _word_item,
    attach_mastery,
    build_candidates,
    build_profile,
    discovery_profile,
)

log = logging.getLogger(__name__)
router = APIRouter(prefix="/recommendations", tags=["Recommendations"])


@router.get("", response_model=ApiResponse[RecommendationResponse])
async def get_recommendations(
    surface: Literal["home", "practice", "vocab", "course", "video"] = Query("home"),
    limit: int = Query(10, ge=1, le=30),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    started = perf_counter()
    uid = current_user.id
    # Word suggestions are for everyone; the rollout still gates the other surfaces.
    enabled = rec_policy.enabled(uid) or surface == "vocab"
    profile = await build_profile(
        db, uid, include_due=not enabled or surface in ("home", "practice")
    )
    if enabled:
        profile["strategy_version"] = rec_policy.VERSION
        if surface != "home":
            profile["required_types"] = [rec_policy.SURFACES[surface]]
    elif surface == "course":
        # New surface is not part of the legacy contract.
        return ApiResponse(data=RecommendationResponse(items=[], surface=surface))
    data = None
    if surface == "vocab" and profile.get("strategy_version") == rec_policy.VERSION:
        data = await cached_words(db, uid, limit, profile)
    if data is None:
        candidates = await build_candidates(db, uid, profile, surface)
        await attach_mastery(db, uid, profile, candidates)
        await release_read_transaction(db)
        data = await rank_snapshot(uid, surface, limit, profile, candidates)
    else:
        await release_read_transaction(db)
    log.info(
        "recommendations surface=%s strategy=%s cache_hit=%s degraded=%s items=%d elapsed_ms=%.1f",
        surface,
        data.strategy,
        data.cache_hit,
        data.degraded,
        len(data.items),
        (perf_counter() - started) * 1000,
    )
    return ApiResponse(data=data)


@router.get("/learning-path", response_model=ApiResponse[LearningPath])
async def learning_path(
    current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db, scope="function")
):
    uid = current_user.id
    if not rec_policy.enabled(uid):
        return ApiResponse(data=LearningPath(enabled=False))
    profile = await discovery_profile(db, uid)
    lessons = await _lesson_candidates(db, uid, profile)
    courses = await discover_courses(db, uid, profile)
    if lessons and lessons[0]["level"] == profile["level"]:
        # Prefer the next band once the active band is already being studied.
        harder = [c for c in courses if rec_policy.difficulty_band(c, profile) == "challenge"]
        aligned = [c for c in harder if c["payload"].get("goal_fit") or "ielts" not in c["tags"]]
        courses = aligned or courses
    return ApiResponse(
        data=LearningPath(
            enabled=True,
            weak_skills=profile["weak_skills"],
            current_lesson=display_item(lessons[0], profile) if lessons else None,
            next_course=display_item(courses[0], profile) if courses else None,
        )
    )


@router.post("/feedback", response_model=ApiResponse[dict])
async def feedback(
    request: RecommendationFeedback,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    uid = current_user.id
    item = await db.scalar(
        select(VocabularyItem).where(
            VocabularyItem.id == request.item_id,
            *_reviewable_conditions(),
        )
    )
    if item is None:
        raise HTTPException(404, "Word not available")
    now = datetime.now(UTC)
    props = {
        "item_type": "vocab",
        "item_id": str(item.id),
        "action": request.action,
        "position": request.position,
        "surface": request.surface,
        "topic": _word_item(item, False)["topic"],
        "strategy_version": rec_policy.VERSION,
        "recommendation_id": request.recommendation_id,
    }
    inserted = await db.scalar(
        insert(ProductEvent)
        .values(
            event_id=request.event_id,
            user_id=uid,
            event_name="content_interaction",
            properties=props,
            source="recommendations",
            client_timestamp=now,
        )
        .on_conflict_do_nothing(index_elements=["user_id", "event_id"])
        .returning(ProductEvent.id)
    )
    if inserted:
        await db.execute(
            insert(VocabularyFeedback)
            .values(
                user_id=uid,
                vocabulary_id=item.id,
                action=request.action,
                updated_at=now,
            )
            .on_conflict_do_update(
                index_elements=["user_id", "vocabulary_id"],
                set_={"action": request.action, "updated_at": now},
                where=VocabularyFeedback.action != "known",
            )
        )
        await db.commit()
        await signal_content_interaction(uid)
    return ApiResponse(data={"accepted": True})
