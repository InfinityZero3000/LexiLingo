"""
User Management Routes (Admin Panel - Phase 2)
Provides user CRUD operations, role management, and activity tracking.
"""
import logging
import uuid
from datetime import date, datetime, time, timedelta, timezone
from typing import Optional, List
from uuid import UUID

from fastapi import APIRouter, Depends, Query, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select, func, or_, and_, desc
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.learner_view_cache import bump_learner_views
from app.core.database import get_db
from app.core.db_locks import lock_users
from app.schemas.response import ApiResponse
from app.core.dependencies import get_current_super_admin, require_permission
from app.core.learner_time import learner_clock
from app.core.firebase_auth import revoke_all_refresh_tokens
from app.core.refusal import refusal
from app.core.security import get_password_hash_async
from app.core.token_blacklist import InactiveUserFlag, SessionCut
from app.models.user import User
from app.models.rbac import Role
from app.models.progress import DailyActivity, LessonCompletion, UserCourseProgress, Streak
from app.services.admin_audit import record_admin_action
from app.services.admin_receipts import IdempotencyKey, queue_receipt, replayed_response
from app.services.gem_limits import get_gem_limits, reserve_gems
from app.services.role_guard import ensure_may_change_privileged_account
from app.services.ai_data_purge import queue_ai_data_purge
from app.services.media_storage import delete_avatars
from app.services.user_deletion_service import permanently_delete_user


router = APIRouter(prefix="/admin/users", tags=["Admin - User Management"])


def _audit(
    db: AsyncSession, admin: User, action: str, target: User, details: dict, request: Request
) -> None:
    record_admin_action(db, admin, action, "user", target.id, details, request)


# ============================================================================
# Request/Response Models
# ============================================================================

class UserListResponse(BaseModel):
    """User list response with metadata"""
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: str
    username: str
    display_name: Optional[str] = None
    is_active: bool
    is_verified: bool
    role_slug: str  # user, admin, super_admin
    role_level: int  # 0, 1, 2
    provider: List[str]  # ["local"], ["google"], etc.
    created_at: datetime
    last_login: Optional[datetime] = None
    avatar_url: Optional[str] = None
    total_xp: int = 0
    numeric_level: int = 1
    rank: str = "bronze"
    cefr_level: str = "A1"
    streak_days: int = 0


class UserDetailResponse(BaseModel):
    """Detailed user information"""
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: str
    username: str
    display_name: Optional[str] = None
    avatar_url: Optional[str] = None
    is_active: bool
    is_verified: bool
    role_slug: str  # user, admin, super_admin
    role_level: int  # 0, 1, 2
    provider: List[str]  # ["local"], ["google"], etc.
    created_at: datetime
    last_login: Optional[datetime] = None
    total_xp: int = 0
    courses_enrolled: int = 0
    courses_completed: int = 0
    lessons_completed: int = 0
    daily_activities: int = 0
    streak_days: int = 0


class UserUpdateRequest(BaseModel):
    """Admin can update user information"""
    display_name: Optional[str] = Field(None, max_length=100)
    is_active: Optional[bool] = None


# Several roles can share a level ('test' has a user's privileges), so a
# level alone names a role only through this map.
_ROLE_SLUG_FOR_LEVEL = {0: "user", 1: "admin", 2: "super_admin"}


class RoleUpdateRequest(BaseModel):
    """Update user role: by `slug` (any role), or by `level` for the three main roles."""
    level: Optional[int] = Field(None, ge=0, le=2, description="0=user, 1=admin, 2=super_admin")
    slug: Optional[str] = Field(None, pattern=r"^[a-z][a-z0-9_]{1,49}$")
    # Admins sign in with Google only. Granting an admin role to an account that also has
    # a password removes the password, so the caller confirms that explicitly.
    remove_password: bool = False

    @model_validator(mode="after")
    def _one_target(self) -> "RoleUpdateRequest":
        if (self.level is None) == (self.slug is None):
            raise ValueError("Give exactly one of level or slug")
        return self

    @property
    def role_slug(self) -> str:
        return self.slug or _ROLE_SLUG_FOR_LEVEL[self.level]


class StatusUpdateRequest(BaseModel):
    """Update user status"""
    is_active: bool


class BulkActionRequest(BaseModel):
    """Bulk operations on users"""
    user_ids: List[str] = Field(..., max_length=100)
    action: str = Field(..., description="activate, deactivate, delete (disables the account)")


class ActivityLogResponse(BaseModel):
    """User activity log entry"""
    model_config = ConfigDict(from_attributes=True)

    activity_date: str
    activity_type: str
    description: str
    xp_earned: int = 0


class PaginatedUsersResponse(BaseModel):
    """Paginated user list"""
    users: List[UserListResponse]
    total: int
    page: int
    page_size: int
    total_pages: int


# ============================================================================
# User List & Search
# ============================================================================

@router.get("", response_model=ApiResponse[PaginatedUsersResponse])
async def list_users(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    search: Optional[str] = Query(None, description="Search by name or email"),
    role: Optional[int] = Query(None, ge=0, le=2, description="Filter by role level"),
    role_slug: Optional[str] = Query(None, max_length=50, description="Filter by role slug, e.g. test"),
    is_active: Optional[bool] = Query(None, description="Filter by active status"),
    date_from: Optional[date] = Query(None, description="Joined on or after this date"),
    date_to: Optional[date] = Query(None, description="Joined on or before this date"),
    sort_by: str = Query("created_at", pattern="^(created_at|last_login|email|role|total_xp)$"),
    order: str = Query("desc", pattern="^(asc|desc)$"),
    admin: User = Depends(require_permission("users:read")),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """
    List all users with pagination, filtering, and sorting.
    
    **Filters:**
    - search: Search in email and display_name
    - role: 0=user, 1=admin, 2=super_admin
    - is_active: true/false
    
    **Sort options:**
    - created_at, last_login, email, role, total_xp
    """
    # Build query with Role outerjoin for filtering/sorting
    # Use outerjoin so users without a role (role_id=NULL) are still included
    query = select(User, Streak.current_streak).outerjoin(User.role).outerjoin(Streak, Streak.user_id == User.id)
    
    # Apply filters
    filters = []
    if search:
        search_pattern = f"%{search}%"
        filters.append(
            or_(
                User.email.ilike(search_pattern),
                User.display_name.ilike(search_pattern)
            )
        )
    
    if role is not None:
        # An account with no role row is a plain user everywhere else (User.role_level).
        by_level = Role.level == role
        filters.append(or_(by_level, User.role_id.is_(None)) if role == 0 else by_level)
    if role_slug:
        by_slug = Role.slug == role_slug
        filters.append(or_(by_slug, User.role_id.is_(None)) if role_slug == "user" else by_slug)
    
    if is_active is not None:
        filters.append(User.is_active == is_active)

    if date_from is not None:
        filters.append(User.created_at >= datetime.combine(date_from, time.min, tzinfo=timezone.utc))
    if date_to is not None:
        filters.append(
            User.created_at < datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=timezone.utc)
        )
    
    if filters:
        query = query.where(and_(*filters))
    
    # Apply sorting
    if sort_by == "role":
        sort_column = Role.level
    else:
        sort_column = getattr(User, sort_by)
    
    if order == "desc":
        query = query.order_by(desc(sort_column))
    else:
        query = query.order_by(sort_column)
    
    # Get total count
    count_query = select(func.count()).select_from(query.subquery())
    total = await db.scalar(count_query) or 0
    
    # Apply pagination
    offset = (page - 1) * page_size
    query = query.offset(offset).limit(page_size)
    
    # Execute query
    result = await db.execute(query)
    rows = result.all()
    
    # Convert to response model
    users_list = [
        UserListResponse(
            id=str(row[0].id),
            email=row[0].email,
            username=row[0].username,
            display_name=row[0].display_name or row[0].username,
            is_active=row[0].is_active,
            is_verified=row[0].is_verified,
            role_slug=row[0].role_slug,
            role_level=row[0].role_level,
            created_at=row[0].created_at,
            last_login=row[0].last_login,
            provider=row[0].provider if isinstance(row[0].provider, list) else [row[0].provider],
            avatar_url=row[0].avatar_url,
            total_xp=row[0].total_xp,
            numeric_level=row[0].numeric_level,
            rank=row[0].rank,
            cefr_level=row[0].cefr_level,
            streak_days=row[1] or 0,
        )
        for row in rows
    ]
    
    total_pages = (total + page_size - 1) // page_size
    
    return ApiResponse(
        success=True,
        message=f"Retrieved {len(users_list)} users",
        data=PaginatedUsersResponse(
            users=users_list,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
        )
    )


# ============================================================================
# User Detail
# ============================================================================

async def _streak_days(db: AsyncSession, user: User) -> int:
    """The streak as the learner sees it today, not the stored counter."""
    row = (
        await db.execute(select(Streak.current_streak, Streak.last_activity_date).where(Streak.user_id == user.id))
    ).one_or_none()
    return learner_clock(user).streak_days(*row) if row else 0


@router.get("/{user_id}", response_model=ApiResponse[UserDetailResponse])
async def get_user_detail(
    user_id: UUID,
    admin: User = Depends(require_permission("users:read")),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """
    Get detailed information about a specific user.
    """
    # Get user
    result = await db.execute(
        select(User).where(User.id == user_id)
    )
    user = result.scalar_one_or_none()
    
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )
    
    # Get stats
    courses_enrolled = await db.scalar(
        select(func.count(UserCourseProgress.id))
        .where(UserCourseProgress.user_id == user_id)
    ) or 0
    
    courses_completed = await db.scalar(
        select(func.count(UserCourseProgress.id))
        .where(
            and_(
                UserCourseProgress.user_id == user_id,
                UserCourseProgress.progress_percentage >= 100
            )
        )
    ) or 0
    
    lessons_completed = await db.scalar(
        select(func.count(LessonCompletion.id))
        .where(LessonCompletion.user_id == user_id)
    ) or 0
    
    daily_activities = await db.scalar(
        select(func.count(DailyActivity.id))
        .where(DailyActivity.user_id == user_id)
    ) or 0
    
    return ApiResponse(
        success=True,
        message="User details retrieved successfully",
        data=UserDetailResponse(
            id=str(user.id),
            email=user.email,
            username=user.username,
            display_name=user.display_name or user.username,
            avatar_url=user.avatar_url,
            is_active=user.is_active,
            is_verified=user.is_verified,
            role_slug=user.role_slug,
            role_level=user.role_level,
            provider=user.provider,
            created_at=user.created_at,
            last_login=user.last_login,
            total_xp=user.total_xp,
            courses_enrolled=courses_enrolled,
            courses_completed=courses_completed,
            lessons_completed=lessons_completed,
            daily_activities=daily_activities,
            streak_days=await _streak_days(db, user),
        )
    )


async def _assert_may_change_status(
    db: AsyncSession, admin: User, user: User, is_active: bool
) -> None:
    """The one rule for both status routes. Switching on is as much a change as off."""
    if user.id == admin.id:
        if not is_active:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot deactivate your own account",
            )
        return
    await ensure_may_change_privileged_account(db, admin, user, revoking=not is_active)


# ============================================================================
# User Update
# ============================================================================

@router.put("/{user_id}", response_model=ApiResponse[UserDetailResponse])
async def update_user(
    user_id: UUID,
    data: UserUpdateRequest,
    request: Request,
    admin: User = Depends(require_permission("users:update")),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """
    Update user information (basic profile fields).
    
    **Permissions:**
    - Admins can update basic info and activate/deactivate
    - Use separate endpoint to change user roles
    """
    # Get user
    result = await db.execute(
        select(User).where(User.id == user_id)
    )
    user = result.scalar_one_or_none()
    
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )
    
    if data.is_active is not None and data.is_active != user.is_active:
        await _assert_may_change_status(db, admin, user, data.is_active)

    # Update fields
    changes = {}
    if data.display_name is not None:
        changes["display_name"] = {"from": user.display_name, "to": data.display_name}
        user.display_name = data.display_name

    if data.is_active is not None:
        changes["is_active"] = {"from": user.is_active, "to": data.is_active}
        user.is_active = data.is_active
        if not data.is_active:
            await revoke_all_refresh_tokens(db, user.id)

    if changes:
        _audit(db, admin, "update", user, changes, request)
    await db.commit()
    try:
        await bump_learner_views(user_id)
    except Exception:
        logging.getLogger(__name__).warning("Learner view invalidation failed", exc_info=True)
    await db.refresh(user)
    if data.is_active is not None:
        await InactiveUserFlag.sync(user.id, user.is_active)
    
    # Get stats for response
    courses_enrolled = await db.scalar(
        select(func.count(UserCourseProgress.id))
        .where(UserCourseProgress.user_id == user_id)
    ) or 0
    
    courses_completed = await db.scalar(
        select(func.count(UserCourseProgress.id))
        .where(
            and_(
                UserCourseProgress.user_id == user_id,
                UserCourseProgress.progress_percentage >= 100
            )
        )
    ) or 0
    
    lessons_completed = await db.scalar(
        select(func.count(LessonCompletion.id))
        .where(LessonCompletion.user_id == user_id)
    ) or 0
    
    daily_activities = await db.scalar(
        select(func.count(DailyActivity.id))
        .where(DailyActivity.user_id == user_id)
    ) or 0
    
    return ApiResponse(
        success=True,
        message="User updated successfully",
        data=UserDetailResponse(
            id=str(user.id),
            email=user.email,
            username=user.username,
            display_name=user.display_name or user.username,
            avatar_url=user.avatar_url,
            is_active=user.is_active,
            is_verified=user.is_verified,
            role_slug=user.role_slug,
            role_level=user.role_level,
            provider=user.provider,
            created_at=user.created_at,
            last_login=user.last_login,
            total_xp=user.total_xp,
            courses_enrolled=courses_enrolled,
            courses_completed=courses_completed,
            lessons_completed=lessons_completed,
            daily_activities=daily_activities,
            streak_days=await _streak_days(db, user),
        )
    )


# ============================================================================
# Role Management
# ============================================================================

@router.put("/{user_id}/role")
async def update_user_role(
    user_id: UUID,
    data: RoleUpdateRequest,
    request: Request,
    admin: User = Depends(get_current_super_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """
    Update user role (super_admin only).

    Body: `{"slug": "user|test|admin|super_admin"}` or `{"level": 0|1|2}`.
    """
    # Get user
    result = await db.execute(
        select(User).where(User.id == user_id)
    )
    user = result.scalar_one_or_none()
    
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )
    
    new_role = (
        await db.execute(select(Role).where(Role.slug == data.role_slug))
    ).scalar_one_or_none()
    if not new_role:
        raise HTTPException(
            status_code=422,
            detail=f"Role {data.role_slug} not found"
        )

    # Prevent self-demotion
    if user.id == admin.id and new_role.level < admin.role_level:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot demote yourself"
        )
    
    if not new_role.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Role {new_role.slug} is not active"
        )

    await ensure_may_change_privileged_account(
        db, admin, user, revoking=new_role.level < user.role_level
    )

    providers = list(user.provider or [])
    password_removed = False
    if new_role.level >= 1:
        # Admins sign in with Google only: the account must already have done so.
        if "google" not in providers or not user.is_verified:
            raise refusal(
                status.HTTP_409_CONFLICT,
                "Admin roles go only to accounts that have signed in with Google. "
                "Ask this person to sign in with Google once, then try again.",
                {"reason": "google_sign_in_required"},
            )
        if user.has_local_auth:
            if not data.remove_password:
                raise refusal(
                    status.HTTP_409_CONFLICT,
                    "This account also signs in with a password. Admins sign in with Google "
                    "only, so granting this role removes the password.",
                    {"reason": "password_will_be_removed", "email": user.email},
                )
            user.hashed_password = await get_password_hash_async(uuid.uuid4().hex)
            user.provider = [p for p in providers if p != "local"]
            await revoke_all_refresh_tokens(db, user.id)
            password_removed = True

    old_role = user.role_slug
    user.role_id = new_role.id
    details = {"from": old_role, "to": new_role.slug}
    if password_removed:
        details["password_removed"] = True
    _audit(db, admin, "assign_role", user, details, request)
    await db.commit()
    await db.refresh(user)
    if password_removed:
        # The backend refuses old tokens by the password change; ai-service learns it here.
        await SessionCut.publish(user.id)
    
    return ApiResponse(
        success=True,
        message="User role updated successfully",
        data={
            "user_id": str(user.id),
            "new_level": new_role.level,
            "new_role": user.role_slug,
            "password_removed": password_removed,
        }
    )


# ============================================================================
# Status Management
# ============================================================================

@router.put("/{user_id}/status")
async def update_user_status(
    user_id: UUID,
    data: StatusUpdateRequest,
    request: Request,
    admin: User = Depends(require_permission("users:update")),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """
    Activate or deactivate a user account.
    """
    # Get user
    result = await db.execute(
        select(User).where(User.id == user_id)
    )
    user = result.scalar_one_or_none()
    
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )
    
    await _assert_may_change_status(db, admin, user, data.is_active)

    user.is_active = data.is_active
    if not data.is_active:
        # Otherwise switching the account back on would revive every old session.
        await revoke_all_refresh_tokens(db, user.id)
    _audit(
        db,
        admin,
        "activate" if data.is_active else "deactivate",
        user,
        {"username": user.username, "is_active": data.is_active},
        request,
    )
    await db.commit()
    await InactiveUserFlag.sync(user.id, data.is_active)

    return ApiResponse(
        success=True,
        message=f"User {'activated' if data.is_active else 'deactivated'} successfully",
        data={
            "user_id": str(user.id),
            "is_active": data.is_active
        }
    )


@router.delete("/{user_id}/permanent")
async def permanently_delete_user_account(
    user_id: UUID,
    request: Request,
    admin: User = Depends(get_current_super_admin),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """
    Permanently delete a user account and all of their data (GDPR hard delete).
    Only super_admins may perform this action.
    """
    if user_id == admin.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot delete your own account"
        )

    result = await db.execute(
        select(User).where(User.id == user_id)
    )
    user = result.scalar_one_or_none()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )

    if user.role_level >= admin.role_level:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot delete users with equal or higher role level"
        )

    # Recorded first, with who the account was: afterwards nothing else says.
    _audit(
        db, admin, "permanent_delete", user,
        {"email": user.email, "username": user.username, "role": user.role_slug},
        request,
    )
    deleted_user_id = user.id
    await permanently_delete_user(db, user)
    await db.commit()
    await delete_avatars(deleted_user_id)
    await InactiveUserFlag.sync(deleted_user_id, False)
    queue_ai_data_purge(deleted_user_id)

    return ApiResponse(
        success=True,
        message="User permanently deleted",
        data={"user_id": str(user_id)}
    )


# ============================================================================
# User Activity Timeline
# ============================================================================

@router.get("/{user_id}/activity", response_model=ApiResponse[List[ActivityLogResponse]])
async def get_user_activity(
    user_id: UUID,
    days: int = Query(30, ge=1, le=365),
    admin: User = Depends(require_permission("users:read")),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """
    Get user activity timeline for the last N days.
    
    Shows:
    - Daily activities (login, lessons completed)
    - Course enrollments
    - Achievements
    """
    # Check user exists
    result = await db.execute(
        select(User).where(User.id == user_id)
    )
    user = result.scalar_one_or_none()
    
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )
    
    # Get activity from last N days
    start_date = datetime.now(timezone.utc) - timedelta(days=days)
    
    # Daily activities
    activities_result = await db.execute(
        select(DailyActivity)
        .where(
            and_(
                DailyActivity.user_id == user_id,
                DailyActivity.activity_date >= start_date.date()
            )
        )
        .order_by(desc(DailyActivity.activity_date))
    )
    activities = activities_result.scalars().all()
    
    # Convert to response
    activity_log = []
    
    for activity in activities:
        activity_log.append(
            ActivityLogResponse(
                activity_date=activity.activity_date.isoformat(),
                activity_type="daily_activity",
                description=f"Completed {activity.lessons_completed} lessons, earned {activity.xp_earned} XP",
                xp_earned=activity.xp_earned,
            )
        )
    
    # Lesson completions
    lessons_result = await db.execute(
        select(LessonCompletion)
        .where(
            and_(
                LessonCompletion.user_id == user_id,
                LessonCompletion.completed_at >= start_date
            )
        )
        .order_by(desc(LessonCompletion.completed_at))
        .limit(50)
    )
    lessons = lessons_result.scalars().all()
    
    for lesson in lessons:
        activity_log.append(
            ActivityLogResponse(
                activity_date=lesson.completed_at.isoformat() if lesson.completed_at else "",
                activity_type="lesson_completed",
                description=f"{'Completed' if lesson.is_passed else 'Attempted'} lesson (best score: {lesson.best_score}%)",
            )
        )
    
    # Sort by date descending
    activity_log.sort(key=lambda x: x.activity_date, reverse=True)
    
    return ApiResponse(
        success=True,
        message=f"Retrieved {len(activity_log)} activity logs",
        data=activity_log
    )


# ============================================================================
# Bulk Operations
# ============================================================================

@router.post("/bulk-action")
async def bulk_user_action(
    data: BulkActionRequest,
    request: Request,
    admin: User = Depends(require_permission("users:update")),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """
    Perform bulk operations on multiple users.
    
    **Actions:**
    - activate: Activate selected users
    - deactivate: Deactivate selected users
    - delete: Disable selected users like deactivate, but only a super_admin may (the
      accounts are kept; use the permanent-delete endpoint to erase one)
    """
    if not data.user_ids:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No user IDs provided"
        )
    
    # Convert string IDs to UUIDs
    try:
        user_uuids = [UUID(uid) for uid in data.user_ids]
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid user ID format"
        )
    
    # Prevent self-action
    if admin.id in user_uuids:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot perform bulk action on your own account"
        )
    
    # Get users
    result = await db.execute(
        select(User).where(User.id.in_(user_uuids))
    )
    users = result.scalars().all()
    
    if not users:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No users found with provided IDs"
        )
    
    # Filter out users with equal or higher role level (prevent privilege escalation)
    actionable_users = []
    skipped_count = 0
    for user in users:
        if user.role_level >= admin.role_level:
            skipped_count += 1
        else:
            actionable_users.append(user)
    
    # Perform action
    updated_count = 0
    
    if data.action == "activate":
        for user in actionable_users:
            user.is_active = True
            updated_count += 1
    
    elif data.action == "deactivate":
        for user in actionable_users:
            user.is_active = False
            updated_count += 1
    
    elif data.action == "delete":
        # Require super_admin for deletion
        if admin.role_level < 2:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only super_admins can delete users"
            )
        
        for user in actionable_users:
            user.is_active = False
            # In a real app, you might mark as deleted or actually delete
            updated_count += 1
    
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown action: {data.action}"
        )
    
    if data.action in ("deactivate", "delete"):
        for user in actionable_users:
            await revoke_all_refresh_tokens(db, user.id)

    record_admin_action(
        db, admin, f"bulk_{data.action}", "user", None,
        {
            "user_ids": [str(u.id) for u in actionable_users],
            "requested": len(data.user_ids),
            "skipped_equal_or_higher_role": skipped_count,
        },
        request,
    )
    await db.commit()
    if data.action in ("activate", "deactivate", "delete"):
        for u in actionable_users:
            await InactiveUserFlag.sync(u.id, data.action == "activate")
    
    return ApiResponse(
        success=True,
        message=f"Bulk {data.action} completed",
        data={
            "updated_count": updated_count,
            "requested_count": len(data.user_ids)
        }
    )


# ============================================================================
# Admin Gifting
# ============================================================================

from enum import Enum

class GiftType(str, Enum):
    course = "course"
    avatar = "avatar"
    shop_item = "shop_item"
    gems = "gems"

class GiftRequest(BaseModel):
    gift_type: GiftType
    course_id: Optional[UUID] = None
    shop_item_id: Optional[UUID] = None
    amount: Optional[int] = Field(None, ge=1, le=1_000_000, description="Number of gems or item quantity")
    reason: str = Field(..., min_length=5, max_length=300, description="Why this gift is being given")


@router.post("/{user_id}/gift", response_model=ApiResponse[dict])
async def send_gift_to_user(
    user_id: UUID,
    data: GiftRequest,
    request: Request,
    admin: User = Depends(require_permission("gifts:grant")),
    db: AsyncSession = Depends(get_db, scope="function"),
    idempotency_key: IdempotencyKey = None,
):
    """
    Send a gift to a user from Admin.
    Allows gifting Gems, Course enrollment, Avatars, or other Shop Items.
    """
    if user_id == admin.id and admin.role_level < 2:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You cannot gift to your own account"
        )

    # 1. Verify user exists
    user_result = await db.execute(select(User).where(User.id == user_id))
    user = user_result.scalar_one_or_none()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )

    from app.crud.gamification import ShopCRUD, WalletCRUD

    # Item row, then user rows: the lock order of ShopCRUD.purchase_item.
    item = None
    if data.gift_type in (GiftType.avatar, GiftType.shop_item) and data.shop_item_id:
        item = await ShopCRUD.get_item(db, data.shop_item_id, lock=True)
    payload = {"user_id": user_id, **data.model_dump(mode="json")}
    await lock_users(db, user_id, admin.id)
    done = await replayed_response(db, admin.id, "gift", idempotency_key, payload)
    if done is not None:
        request.state.audit_done = True  # nothing changed, so no audit row
        return ApiResponse(**done)

    gift_desc = ""
    gift_details: dict[str, str | int] = {}

    # One commit at the end: the gift, its audit row, notification and receipt all
    # land or none does, so an error always means nothing was given.
    record_admin_action(
        db, admin, "gift", "user", user_id,
        {
            "gift_type": data.gift_type.value,
            "amount": data.amount,
            "course_id": data.course_id,
            "shop_item_id": data.shop_item_id,
            "reason": data.reason,
        },
        request,
    )

    # 2. Process based on gift type
    if data.gift_type == GiftType.gems:
        if not data.amount:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Amount is required for gems gift"
            )
        await reserve_gems(db, admin, user_id, "gift", data.amount, data.reason)

        await WalletCRUD.add_gems(
            db,
            user_id=user_id,
            amount=data.amount,
            source="admin_gift",
            description=f"Quà từ LexiLingo: {data.reason}",
            commit=False
        )
        gift_desc = f"{data.amount} Gems"
        gift_details = {"amount": data.amount}

    elif data.gift_type == GiftType.course:
        if not data.course_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Course ID is required for course gift"
            )
        
        from app.crud.course import CourseCRUD
        course = await CourseCRUD.get_course(db, data.course_id)
        if not course:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Course not found"
            )
        
        # Check if already enrolled
        is_enrolled = await CourseCRUD.is_user_enrolled(db, user_id, data.course_id)
        if is_enrolled:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="User is already enrolled in this course"
            )
        
        # Enroll user
        progress = UserCourseProgress(
            user_id=user_id,
            course_id=data.course_id,
            progress_percentage=0.0
        )
        db.add(progress)
        gift_desc = f"Khóa học: {course.title}"
        gift_details = {"name": course.title}

    elif data.gift_type in (GiftType.avatar, GiftType.shop_item):
        if not data.shop_item_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Shop Item ID is required"
            )
        
        if not item:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Shop item not found"
            )
        
        # Validate gift type vs item type
        if data.gift_type == GiftType.avatar and item.item_type != "avatar":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Selected item is not an avatar"
            )
        if data.gift_type == GiftType.shop_item and item.item_type == "avatar":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Please use avatar gift type for avatar items"
            )

        qty = data.amount or 1
        item_cap = (await get_gem_limits(db))["gems.item_gift_max_qty"]
        if qty > item_cap:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"A single item gift is limited to {item_cap} units"
            )

        # Avatars can only be owned once
        from app.models.gamification import UserInventory
        if item.item_type == "avatar":
            owned_result = await db.execute(
                select(UserInventory).where(
                    and_(
                        UserInventory.user_id == user_id,
                        UserInventory.shop_item_id == data.shop_item_id,
                    )
                )
            )
            if owned_result.scalar_one_or_none():
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="User already owns this avatar"
                )
            qty = 1

        # Add to inventory (or update quantity)
        inventory_result = await db.execute(
            select(UserInventory).where(
                and_(
                    UserInventory.user_id == user_id,
                    UserInventory.shop_item_id == data.shop_item_id
                )
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        inventory = inventory_result.scalar_one_or_none()
        
        if inventory:
            inventory.quantity += qty
        else:
            inventory = UserInventory(
                user_id=user_id,
                shop_item_id=data.shop_item_id,
                quantity=qty
            )
            db.add(inventory)

        gift_desc = f"{qty}x {item.name}"
        gift_details = {"name": item.name, "quantity": qty}

    # 3. Create user in-app notification
    from app.models.notification import Notification
    notification = Notification(
        user_id=user_id,
        title="Quà tặng từ LexiLingo",
        body=f"Bạn nhận được {gift_desc}. Lời nhắn: {data.reason}",
        type="system",
        data={
            "gift_type": data.gift_type,
            "gift_desc": gift_desc,
            "reason": data.reason,
            **gift_details,
        },
    )
    db.add(notification)
    answer = {
        "success": True,
        "message": f"Gift successfully sent: {gift_desc}",
        "data": {"gift_description": gift_desc},
    }
    queue_receipt(db, admin.id, "gift", idempotency_key, payload, answer)
    await db.commit()
    if data.gift_type == GiftType.course:
        try:
            await bump_learner_views(user_id)
        except Exception:
            logging.getLogger(__name__).warning("Learner view invalidation failed", exc_info=True)

    return ApiResponse(**answer)

