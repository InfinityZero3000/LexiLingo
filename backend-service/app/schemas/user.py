"""
User Schemas
"""

from typing import Literal, Optional
from uuid import UUID
from datetime import datetime
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.schemas.onboarding_profile import SLUG_PATTERN, OnboardingProfile


LexiReplyLanguage = Literal["app", "native"]
ProfileVisibility = Literal["public", "private"]


def lexi_reply_language_of(value: object) -> LexiReplyLanguage:
    return "native" if value == "native" else "app"


class UserBase(BaseModel):
    """Base user schema."""
    email: EmailStr
    username: str = Field(..., min_length=3, max_length=50)
    display_name: Optional[str] = Field(default=None, max_length=100)
    native_language: str = "vi"
    target_language: str = "en"
    level: str = "A1"


class UserCreate(UserBase):
    """Schema for user registration."""
    password: str = Field(..., min_length=8, max_length=100)


class UserUpdate(BaseModel):
    """Schema for user profile update."""
    display_name: Optional[str] = Field(default=None, max_length=100)
    avatar_url: Optional[str] = None
    native_language: Optional[str] = Field(default=None, max_length=10)
    target_language: Optional[str] = Field(default=None, max_length=10)
    lexi_reply_language: Optional[LexiReplyLanguage] = None
    level: Optional[str] = None
    cefr_level: Optional[str] = None
    goal: Optional[str] = Field(default=None, pattern=SLUG_PATTERN)
    interest: Optional[str] = Field(default=None, pattern=SLUG_PATTERN)
    onboarding_profile: Optional[OnboardingProfile] = None
    is_onboarding_completed: Optional[bool] = None
    profile_visibility: Optional[ProfileVisibility] = None
    # The device's IANA zone; the learner's day follows it (app/core/learner_time.py).
    timezone: Optional[str] = Field(default=None, min_length=1, max_length=64)

    @field_validator("timezone")
    @classmethod
    def _valid_timezone(cls, value: Optional[str]) -> Optional[str]:
        from app.core.learner_time import validate_zone

        return None if value is None else validate_zone(value)


class UserResponse(UserBase):
    """Schema for user response (public info)."""
    email: str
    id: UUID
    avatar_url: Optional[str] = None
    is_active: bool
    is_verified: bool
    can_correct_email: bool = False
    is_onboarding_completed: bool = False
    lexi_reply_language: LexiReplyLanguage = "app"
    profile_visibility: ProfileVisibility = "public"
    created_at: datetime
    last_login: Optional[datetime] = None
    
    # Level & Rank fields
    cefr_level: str = "A1"
    # What a test confirmed; rank reads it. cefr_level is the working level the
    # learner may pick, and is unverified while it sits above this one.
    certified_level: str = "A1"
    level_verified: bool = True
    goal: Optional[str] = None
    interest: Optional[str] = None
    onboarding_profile: Optional[dict] = None
    total_xp: int = 0
    lessons_completed: int = 0
    numeric_level: int = 1
    rank: str = "bronze"
    rank_score: float = 0.0
    rank_level_score: float = 0.0
    rank_proficiency_score: float = 0.0

    # The learner's day: the zone in use (or about to be), whether it is still pending, from
    # when, and when another change would be accepted (null when it would be now).
    timezone: Optional[str] = None
    timezone_pending: bool = False
    timezone_effective_at: Optional[datetime] = None
    timezone_change_available_at: Optional[datetime] = None

    # RBAC (admin console)
    role_slug: str = "user"
    role_level: int = 0
    is_admin: bool = False
    is_super_admin: bool = False
    # An admin role and a Google sign-in: what admin features require.
    admin_access: bool = False
    
    # RBAC
    role_id: Optional[UUID] = None
    role_slug: Optional[str] = None  # Populated from role relationship
    
    model_config = ConfigDict(from_attributes=True)


class UserInDB(UserResponse):
    """Schema for user in database (includes sensitive data)."""
    hashed_password: str
    updated_at: datetime


class AdminUserUpdate(BaseModel):
    """Admin update for user (role/status)."""
    role_slug: Optional[str] = None
    is_active: Optional[bool] = None
    display_name: Optional[str] = None


class AdminUserListItem(BaseModel):
    """Admin view of user list."""
    id: UUID
    email: str
    username: str
    display_name: Optional[str] = None
    is_active: bool
    is_verified: bool
    role_slug: str = "user"
    role_level: int = 0
    created_at: datetime
    last_login: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)
