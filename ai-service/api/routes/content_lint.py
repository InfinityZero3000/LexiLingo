"""Internal endpoint: the item-writing rules, for exercises written outside this service.

Reasons carry counts only; the CEFR list is licensed, so no word -> level pair leaves.
"""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Security
from pydantic import BaseModel, Field

from api.core.auth import verify_internal_admin_key
from api.services.content_agent.item_rules import RULES_VERSION, lint_item

router = APIRouter(prefix="/api/v1/internal/content-lint")

MAX_EXERCISES = 2000


class LintRequest(BaseModel):
    level: Literal["A1", "A2", "B1", "B2", "C1", "C2"]
    exercises: list[dict[str, Any]] = Field(min_length=1, max_length=MAX_EXERCISES)


class ItemResult(BaseModel):
    blocking: list[str]
    warnings: list[str]


class LintResponse(BaseModel):
    rules: str
    results: list[ItemResult]


@router.post("", response_model=LintResponse, dependencies=[Security(verify_internal_admin_key)])
def content_lint(body: LintRequest) -> LintResponse:
    results = []
    for exercise in body.exercises:
        raw_targets = exercise.get("targets") if isinstance(exercise, dict) else None
        targets = (
            [str(t) for t in raw_targets if isinstance(t, str) and t.strip()]
            if isinstance(raw_targets, list)
            else []
        )
        blocking, warnings = lint_item(exercise, level=body.level, targets=targets)
        results.append(ItemResult(blocking=blocking, warnings=warnings))
    return LintResponse(rules=RULES_VERSION, results=results)
