"""Learners report an AI answer; admins work through the reports."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.db_locks import lock_users
from app.core.dependencies import get_current_user, require_permission
from app.core.refusal import refusal
from app.models.ai_answer_report import AiAnswerReport
from app.models.user import User
from app.schemas.common import ApiResponse
from app.services.admin_audit import record_admin_action

router = APIRouter(tags=["AI answer reports"])

REPORTS_PER_DAY = 20
MAX_TEXT = 8000
MAX_SENT = 100_000

Source = Literal["lexi_chat", "topic_chat"]
Reason = Literal["wrong", "confusing", "inappropriate", "other"]
Status = Literal["open", "resolved", "dismissed"]


class AiReportCreate(BaseModel):
    source: Source
    message_id: str = Field(min_length=1, max_length=128)
    question: str = Field(default="", max_length=MAX_SENT)
    answer: str = Field(min_length=1, max_length=MAX_SENT)
    reason: Reason
    note: str = Field(default="", max_length=500)

    @field_validator("message_id", "question", "answer", "note", mode="before")
    @classmethod
    def _storable(cls, value: object) -> object:
        # Postgres text cannot hold NUL; stripped before the length checks.
        return value.replace("\x00", "") if isinstance(value, str) else value

    @field_validator("question", "answer")
    @classmethod
    def _cut(cls, value: str) -> str:
        # A long answer must still be reportable.
        return value.strip()[:MAX_TEXT]


class AiReportItem(BaseModel):
    """What an admin sees: the exchange and the complaint, never who sent it."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    source: str
    question: str
    answer: str
    reason: str
    note: str
    status: str
    created_at: datetime
    reviewed_at: datetime | None


class AiReportPage(BaseModel):
    items: list[AiReportItem]
    total: int
    open: int


class AiReportStatus(BaseModel):
    status: Status


@router.post("/ai-reports", response_model=ApiResponse[dict], status_code=status.HTTP_201_CREATED)
async def report_answer(
    body: AiReportCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> ApiResponse[dict]:
    """Report one AI message. Reporting it again changes the complaint and reopens it."""
    if not body.answer:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The reported answer is empty")
    # The lock makes the daily count and the one-row-per-message check safe for two taps at once.
    await lock_users(db, current_user.id)
    row = await db.scalar(
        select(AiAnswerReport).where(
            AiAnswerReport.user_id == current_user.id,
            AiAnswerReport.source == body.source,
            AiAnswerReport.message_id == body.message_id,
        )
    )
    if row is None:
        now = datetime.now(UTC)
        recent = await db.scalar(
            select(func.count()).select_from(AiAnswerReport).where(
                AiAnswerReport.user_id == current_user.id, AiAnswerReport.created_at > now - timedelta(days=1)
            )
        )
        if (recent or 0) >= REPORTS_PER_DAY:
            raise refusal(status.HTTP_429_TOO_MANY_REQUESTS, "Too many reports today", {"reason": "report_limit"})
        row = AiAnswerReport(user_id=current_user.id, created_at=now, **body.model_dump())
        db.add(row)
    else:
        row.reason, row.note = body.reason, body.note
        row.status, row.reviewed_by, row.reviewed_at = "open", None, None
    await db.commit()
    return ApiResponse(data={"reported": True})


@router.get("/admin/ai-reports", response_model=ApiResponse[AiReportPage])
async def list_reports(
    status_filter: Literal["open", "resolved", "dismissed", "all"] = Query("open", alias="status"),
    reason: Reason | None = Query(None),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    _: User = Depends(require_permission("ai_reports:read")),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> ApiResponse[AiReportPage]:
    where = [] if status_filter == "all" else [AiAnswerReport.status == status_filter]
    if reason:
        where.append(AiAnswerReport.reason == reason)
    rows = await db.scalars(
        select(AiAnswerReport).where(*where)
        .order_by(AiAnswerReport.created_at.desc(), AiAnswerReport.id).limit(limit).offset(offset)
    )
    count = select(func.count()).select_from(AiAnswerReport)
    return ApiResponse(
        data=AiReportPage(
            items=[AiReportItem.model_validate(r) for r in rows],
            total=await db.scalar(count.where(*where)) or 0,
            open=await db.scalar(count.where(AiAnswerReport.status == "open")) or 0,
        )
    )


@router.patch("/admin/ai-reports/{report_id}", response_model=ApiResponse[AiReportItem])
async def set_report_status(
    report_id: uuid.UUID,
    body: AiReportStatus,
    request: Request,
    admin: User = Depends(require_permission("ai_reports:update")),
    db: AsyncSession = Depends(get_db, scope="function"),
) -> ApiResponse[AiReportItem]:
    row = await db.get(AiAnswerReport, report_id, with_for_update=True)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Report not found")
    before = row.status
    row.status = body.status
    row.reviewed_by = None if body.status == "open" else admin.id
    row.reviewed_at = None if body.status == "open" else datetime.now(UTC)
    if before != body.status:
        record_admin_action(
            db, admin, "ai_report_status", "ai_answer_report", str(row.id), {"before": before, "after": body.status},
            request,
        )
    item = AiReportItem.model_validate(row)
    await db.commit()
    return ApiResponse(data=item)
