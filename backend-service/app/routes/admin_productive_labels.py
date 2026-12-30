"""Blind human labels for the shadow writing grader: next answer, rate it, aggregate report.

The rater never sees the model's grade, the learner or anyone else's label. The report is aggregates only.
"""
from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import require_permission
from app.models.productive_label import LABEL_CRITERIA
from app.models.user import User
from app.services import productive_labels

router = APIRouter(prefix="/admin/productive-labels", tags=["Admin"])
rater = require_permission("productive_labels:rate")
reader = require_permission("productive_labels:read")


class RatingBody(BaseModel):
    task_fulfilment: int | None = Field(default=None, ge=0, le=3)
    coherence: int | None = Field(default=None, ge=0, le=3)
    grammar: int | None = Field(default=None, ge=0, le=3)
    vocabulary: int | None = Field(default=None, ge=0, le=3)
    unratable: bool = False
    note: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def _all_four_or_unratable(self) -> RatingBody:
        given = [getattr(self, c) is not None for c in LABEL_CRITERIA]
        if self.unratable and any(given):
            raise ValueError("an unratable answer carries no scores")
        if not self.unratable and not all(given):
            raise ValueError("score all four criteria, or mark the answer unratable")
        return self


def _ok(data: Any) -> dict:
    return {"success": True, "data": data}


@router.get("/next")
async def next_answer(
    skip: list[uuid.UUID] = Query(default=[], max_length=50),
    admin_user: User = Depends(rater),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    return _ok({"item": await productive_labels.next_for_rater(db, admin_user.id, skip)})


@router.post("/{question_attempt_id}/ratings", status_code=201)
async def rate_answer(
    question_attempt_id: uuid.UUID,
    body: RatingBody,
    admin_user: User = Depends(rater),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> dict:
    await productive_labels.rate(
        db,
        admin_user.id,
        question_attempt_id,
        {c: getattr(body, c) for c in LABEL_CRITERIA},
        body.unratable,
        (body.note or "").strip() or None,
    )
    return _ok({"saved": True})


@router.get("/report")
async def report(_: User = Depends(reader), db: AsyncSession = Depends(get_db, scope="function")) -> dict:
    return _ok(await productive_labels.build_report(db))
