"""Synced mistake notebook API routes."""

import uuid
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.services.achievement_checker_service import unlock_after_activity
from app.models.mistake import MistakeNotebookEntry
from app.models.user import User
from app.schemas.common import ApiResponse, MessageResponse
from app.schemas.mistakes import (
    MistakeNotebookEntryCreate,
    MistakeNotebookEntryResponse,
)
from app.services.mistake_notebook_service import upsert_mistake

router = APIRouter(prefix="/mistakes", tags=["Mistakes"])


@router.get("", response_model=ApiResponse[list[MistakeNotebookEntryResponse]])
async def list_mistakes(
    status_filter: Literal["open", "reviewed", "all"] = Query("open", alias="status"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """List the current user's mistake notebook entries."""
    query = select(MistakeNotebookEntry).where(
        MistakeNotebookEntry.user_id == current_user.id
    )
    if status_filter != "all":
        query = query.where(MistakeNotebookEntry.status == status_filter)

    result = await db.execute(
        query.order_by(MistakeNotebookEntry.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    entries = result.scalars().all()
    return ApiResponse(data=[_to_response(entry) for entry in entries])


@router.post(
    "",
    response_model=ApiResponse[MistakeNotebookEntryResponse],
    status_code=status.HTTP_201_CREATED,
)
async def create_mistake(
    payload: MistakeNotebookEntryCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Create or refresh a mistake notebook entry for the current user."""
    entry = await upsert_mistake(db, current_user.id, payload, datetime.now(UTC))
    await db.commit()
    await db.refresh(entry)
    return ApiResponse(data=_to_response(entry))


@router.patch(
    "/{mistake_id}/review",
    response_model=ApiResponse[MistakeNotebookEntryResponse],
)
async def mark_mistake_reviewed(
    mistake_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Mark a mistake as reviewed and increment its review count."""
    entry = await _get_user_entry(db, current_user.id, mistake_id)
    now = datetime.now(UTC)
    entry.status = "reviewed"
    entry.reviewed_at = now
    entry.review_count += 1
    entry.updated_at = now
    await db.commit()
    await unlock_after_activity(db, current_user.id)
    await db.refresh(entry)
    return ApiResponse(data=_to_response(entry))


@router.patch(
    "/{mistake_id}/reopen",
    response_model=ApiResponse[MistakeNotebookEntryResponse],
)
async def reopen_mistake(
    mistake_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Move a reviewed mistake back into the active review queue."""
    entry = await _get_user_entry(db, current_user.id, mistake_id)
    entry.status = "open"
    entry.reviewed_at = None
    entry.updated_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(entry)
    return ApiResponse(data=_to_response(entry))


@router.delete("/{mistake_id}", response_model=MessageResponse)
async def delete_mistake(
    mistake_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Delete a current user's mistake notebook entry."""
    entry = await _get_user_entry(db, current_user.id, mistake_id)
    await db.delete(entry)
    await db.commit()
    return MessageResponse(message="Mistake deleted")


async def _get_user_entry(
    db: AsyncSession,
    user_id: uuid.UUID,
    mistake_id: str,
) -> MistakeNotebookEntry:
    conditions = [MistakeNotebookEntry.client_id == mistake_id]
    try:
        conditions.append(MistakeNotebookEntry.id == uuid.UUID(mistake_id))
    except ValueError:
        pass

    result = await db.execute(
        select(MistakeNotebookEntry).where(
            MistakeNotebookEntry.user_id == user_id,
            or_(*conditions),
        )
    )
    entry = result.scalar_one_or_none()
    if not entry:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Mistake not found",
        )
    return entry


def _to_response(entry: MistakeNotebookEntry) -> MistakeNotebookEntryResponse:
    return MistakeNotebookEntryResponse(
        id=entry.client_id or str(entry.id),
        source_type=entry.source_type,
        source_id=entry.source_id,
        source_title=entry.source_title,
        question=entry.question,
        selected_answer=entry.selected_answer,
        correct_answer=entry.correct_answer,
        explanation=entry.explanation,
        skill=entry.skill,
        status=entry.status,
        created_at=entry.created_at,
        updated_at=entry.updated_at,
        reviewed_at=entry.reviewed_at,
        review_count=entry.review_count,
        attempt_count=entry.attempt_count,
        metadata=entry.extra_data,
    )
