"""Banner API — public active-banner lookup plus admin CRUD."""

from datetime import datetime, timezone
from typing import Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db, release_read_transaction
from app.core.dependencies import get_current_user_optional, require_resource
from app.crud.banner import BannerCRUD
from app.models.user import User
from app.schemas.banner import (
    BannerCreate,
    BannerPublic,
    BannerResponse,
    BannerUpdate,
)
from app.schemas.common import ApiResponse
from app.services.entitlement_service import EntitlementService

router = APIRouter(prefix="/banners", tags=["Banners"])


def _assert_window(start_at: Optional[datetime], end_at: Optional[datetime]) -> None:
    """A window that ends before it starts is a banner nobody ever sees."""
    if start_at is None or end_at is None:
        return
    start, end = (v if v.tzinfo else v.replace(tzinfo=timezone.utc) for v in (start_at, end_at))
    if end <= start:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The end date must be after the start date",
        )


# =====================
# Public endpoint
# =====================

@router.get("/active", response_model=ApiResponse[list[BannerPublic]])
async def get_active_banners(
    position: str = Query("hero", pattern="^(hero|sidebar|interstitial)$"),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """Active banners for the given slot, filtered by the caller's level/language.

    Anonymous callers only see untargeted banners (no level/language restriction).
    Premium is ad-free: a confirmed subscription skips the lookup entirely.
    """
    if current_user and await EntitlementService.is_active(db, current_user.id):
        await release_read_transaction(db)
        return ApiResponse(success=True, data=[])

    level = current_user.level if current_user else None
    language = current_user.target_language if current_user else None

    banners = await BannerCRUD.list_active(
        db, position=position, level=level, language=language
    )
    await release_read_transaction(db)
    return ApiResponse(
        success=True,
        data=[BannerPublic.model_validate(b) for b in banners],
    )


# =====================
# Admin endpoints
# =====================

@router.get("", response_model=ApiResponse[list[BannerResponse]])
async def list_banners(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=200),
    db: AsyncSession = Depends(get_db, scope="function"),
    admin: User = Depends(require_resource("banners")),
):
    banners = await BannerCRUD.list_all(db, skip=skip, limit=limit)
    return ApiResponse(success=True, data=[BannerResponse.model_validate(b) for b in banners])


@router.post("", response_model=ApiResponse[BannerResponse], status_code=status.HTTP_201_CREATED)
async def create_banner(
    payload: BannerCreate,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin: User = Depends(require_resource("banners")),
):
    _assert_window(payload.start_at, payload.end_at)
    banner = await BannerCRUD.create(db, created_by_id=admin.id, **payload.model_dump())
    return ApiResponse(success=True, data=BannerResponse.model_validate(banner))


@router.put("/{banner_id}", response_model=ApiResponse[BannerResponse])
async def update_banner(
    banner_id: uuid.UUID,
    payload: BannerUpdate,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin: User = Depends(require_resource("banners")),
):
    fields = payload.model_dump(exclude_unset=True)
    if "start_at" in fields or "end_at" in fields:
        current = await BannerCRUD.get_by_id(db, banner_id)
        if current:
            _assert_window(
                fields.get("start_at", current.start_at), fields.get("end_at", current.end_at)
            )
    banner = await BannerCRUD.update(db, banner_id, **fields)
    if not banner:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Banner not found")
    return ApiResponse(success=True, data=BannerResponse.model_validate(banner))


@router.delete("/{banner_id}", response_model=ApiResponse[dict])
async def delete_banner(
    banner_id: uuid.UUID,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin: User = Depends(require_resource("banners")),
):
    deleted = await BannerCRUD.delete(db, banner_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Banner not found")
    return ApiResponse(success=True, data={"id": str(banner_id)})
