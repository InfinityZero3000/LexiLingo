"""
Course Category API Routes

Endpoints for managing course categories and browsing courses by category.
"""

from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
import uuid

from app.core.database import get_db
from app.core.dependencies import get_current_user_optional, require_resource
from app.core.cache import build_cache_key, get_cached, invalidate_cache, set_cached
from app.models.user import User
from app.crud.course_category import CourseCategoryCRUD
from app.schemas.course_category import (
    CourseCategoryResponse,
    CourseCategoryListItem,
    CourseCategoryCreate,
    CourseCategoryUpdate
)
from app.schemas.course import CourseListItem
from app.schemas.common import ApiResponse, PaginatedResponse, PaginationMeta

router = APIRouter(tags=["course-categories"])


# =====================
# Public Endpoints
# =====================

@router.get("", response_model=ApiResponse[list[CourseCategoryListItem]])
async def get_categories(
    active_only: bool = Query(True, description="Only show active categories"),
    db: AsyncSession = Depends(get_db, scope="function")
):
    """
    Get all course categories.
    
    - **active_only**: Filter to only show active categories (default: true)
    
    Returns list of categories ordered by order_index.
    """
    cache_key = build_cache_key("categories", active_only=active_only)
    cached = await get_cached(cache_key)
    if cached:
        return ApiResponse(
            success=True,
            data=cached,
            message="Categories retrieved successfully"
        )
    
    categories, _ = await CourseCategoryCRUD.get_all_categories(
        db,
        active_only=active_only,
        skip=0,
        limit=100  # Get all for now
    )
    
    counts = await CourseCategoryCRUD.published_course_counts(db)
    category_items = [
        {
            **CourseCategoryListItem.model_validate(cat).model_dump(mode="json"),
            "course_count": counts.get(cat.id, 0),
        }
        for cat in categories
    ]
    
    await set_cached(cache_key, category_items, ttl=120)
    
    return ApiResponse(
        success=True,
        data=category_items,
        message="Categories retrieved successfully"
    )


@router.get("/{category_id}", response_model=ApiResponse[CourseCategoryResponse])
async def get_category(
    category_id: uuid.UUID,
    db: AsyncSession = Depends(get_db, scope="function")
):
    """Get detailed information about a specific category."""
    category = await CourseCategoryCRUD.get_category_by_id(db, category_id)
    
    if not category:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Category not found"
        )
    
    return ApiResponse(
        success=True,
        data=CourseCategoryResponse.model_validate(category),
        message="Category retrieved successfully"
    )


@router.get("/slug/{slug}", response_model=ApiResponse[CourseCategoryResponse])
async def get_category_by_slug(
    slug: str,
    db: AsyncSession = Depends(get_db, scope="function")
):
    """Get category by slug."""
    category = await CourseCategoryCRUD.get_category_by_slug(db, slug)
    
    if not category:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Category not found"
        )
    
    return ApiResponse(
        success=True,
        data=CourseCategoryResponse.model_validate(category),
        message="Category retrieved successfully"
    )


@router.get("/{category_id}/courses", response_model=PaginatedResponse[CourseListItem])
async def get_courses_by_category(
    category_id: uuid.UUID,
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(20, ge=1, le=100, description="Items per page"),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: Optional[User] = Depends(get_current_user_optional)
):
    """
    Get all courses in a specific category.
    
    - **page**: Page number (default: 1)
    - **page_size**: Items per page (default: 20, max: 100)
    
    Returns courses with enrollment status if user is authenticated.
    """
    # Verify category exists
    category = await CourseCategoryCRUD.get_category_by_id(db, category_id)
    if not category:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Category not found"
        )
    
    skip = (page - 1) * page_size
    courses, total = await CourseCategoryCRUD.get_courses_by_category(
        db,
        category_id=category_id,
        skip=skip,
        limit=page_size
    )
    
    # Convert to response models
    from app.crud.course import CourseCRUD
    progress = {}
    if current_user:
        progress = await CourseCRUD.get_progress_by_course(
            db, current_user.id, [course.id for course in courses]
        )

    course_items = []
    for course in courses:
        item_dict = {
            "id": course.id,
            "title": course.title,
            "description": course.description,
            "language": course.language,
            "level": course.level,
            "category_id": course.category_id,
            "tags": course.tags or [],
            "thumbnail_url": course.thumbnail_url,
            "total_lessons": course.total_lessons,
            "total_xp": course.total_xp,
            "estimated_duration": course.estimated_duration,
            "is_enrolled": course.id in progress if current_user else None,
            "user_progress": progress.get(course.id),
        }
        
        course_items.append(CourseListItem(**item_dict))
    
    # Calculate pagination
    total_pages = (total + page_size - 1) // page_size
    
    return PaginatedResponse(
        data=course_items,
        pagination=PaginationMeta(
            page=page,
            page_size=page_size,
            total=total,
            total_pages=total_pages
        )
    )


async def _assert_name_free(
    db: AsyncSession, name: str, own_id: Optional[uuid.UUID] = None
) -> None:
    existing = await CourseCategoryCRUD.get_category_by_name(db, name)
    if existing and existing.id != own_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Category with this name already exists",
        )


# =====================
# Admin Endpoints (Protected)
# =====================

@router.post("", response_model=ApiResponse[CourseCategoryResponse], status_code=status.HTTP_201_CREATED)
async def create_category(
    category_data: CourseCategoryCreate,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(require_resource("categories"))
):
    """
    Create a new course category.
    
    **Admin only** - Requires authentication.
    """
    
    # Check if slug already exists
    existing = await CourseCategoryCRUD.get_category_by_slug(db, category_data.slug)
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Category with this slug already exists"
        )
    await _assert_name_free(db, category_data.name)

    category = await CourseCategoryCRUD.create_category(
        db,
        name=category_data.name,
        slug=category_data.slug,
        description=category_data.description,
        icon=category_data.icon,
        color=category_data.color,
        order_index=category_data.order_index,
        is_active=category_data.is_active
    )
    await invalidate_cache("categories")
    
    return ApiResponse(
        success=True,
        data=CourseCategoryResponse.model_validate(category),
        message="Category created successfully"
    )


@router.put("/{category_id}", response_model=ApiResponse[CourseCategoryResponse])
async def update_category(
    category_id: uuid.UUID,
    update_data: CourseCategoryUpdate,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(require_resource("categories"))
):
    """
    Update a course category.
    
    **Admin only** - Requires authentication.
    """
    
    # Check if slug is being changed and if it's already taken
    if update_data.slug:
        existing = await CourseCategoryCRUD.get_category_by_slug(db, update_data.slug)
        if existing and existing.id != category_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Category with this slug already exists"
            )
    
    if update_data.name:
        await _assert_name_free(db, update_data.name, own_id=category_id)

    update_dict = update_data.model_dump(exclude_unset=True)
    category = await CourseCategoryCRUD.update_category(db, category_id, **update_dict)
    
    if not category:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Category not found"
        )
    await invalidate_cache("categories")
    
    return ApiResponse(
        success=True,
        data=CourseCategoryResponse.model_validate(category),
        message="Category updated successfully"
    )


@router.delete("/{category_id}", response_model=ApiResponse[dict])
async def delete_category(
    category_id: uuid.UUID,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(require_resource("categories"))
):
    """
    Delete a course category (soft delete).
    
    **Admin only** - Requires authentication.
    """
    
    success = await CourseCategoryCRUD.delete_category(db, category_id)
    
    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Category not found"
        )
    await invalidate_cache("categories")
    
    return ApiResponse(
        success=True,
        data={"id": str(category_id)},
        message="Category deleted successfully"
    )
