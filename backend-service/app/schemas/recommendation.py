"""Schemas for the recommendation API."""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field


class RecommendationItem(BaseModel):
    recommendation_id: str | None = None
    difficulty_band: str | None = None
    item_id: str
    item_type: str
    title: str = ""
    description: str = ""
    topic: str | None = None
    level: str | None = None
    skill: str | None = None
    score: float = 0.0
    reason: str = ""
    reason_code: str | None = None
    reason_args: dict[str, str] = Field(default_factory=dict)
    features: dict[str, float] = Field(default_factory=dict)
    payload: dict[str, Any] = Field(default_factory=dict)


class RecommendationResponse(BaseModel):
    items: list[RecommendationItem]
    surface: str
    learner_level: str | None = None
    strategy: str = "legacy"
    strategy_version: str = "1"
    cache_hit: bool = False
    degraded: bool = False
    latency_ms: int = 0


class LearningPath(BaseModel):
    strategy_version: str = "2"
    enabled: bool
    current_lesson: RecommendationItem | None = None
    next_course: RecommendationItem | None = None
    weak_skills: list[str] = Field(default_factory=list)


class RecommendationFeedback(BaseModel):
    item_id: UUID
    event_id: UUID
    action: Literal["known", "skip"]
    position: int | None = Field(default=None, ge=0, le=100)
    surface: Literal["vocab", "home", "learning_path", "course"] = "vocab"
    recommendation_id: str | None = Field(default=None, max_length=100)
