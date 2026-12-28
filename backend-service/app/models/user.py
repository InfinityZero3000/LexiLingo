"""
User Model
Extended for Phase 1: Authentication & Secure User Foundation
"""

import uuid
from datetime import datetime, timezone
from sqlalchemy import String, Boolean, Integer, Float, ForeignKey, Index, CheckConstraint, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.db_types import GUID, TZDateTime, PortableJSON


class User(Base):
    """User model for authentication and profile."""
    
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "lexi_reply_language IN ('app', 'native')",
            name="ck_users_lexi_reply_language",
        ),
        CheckConstraint(
            "profile_visibility IN ('public', 'private')",
            name="ck_users_profile_visibility",
        ),
    )
    
    # Primary key
    id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        primary_key=True,
        default=uuid.uuid4,
        index=True
    )
    
    # Authentication
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    username: Mapped[str] = mapped_column(String(100), unique=True, nullable=False, index=True)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    
    # Profile
    display_name: Mapped[str] = mapped_column(String(100), nullable=True)
    avatar_url: Mapped[str] = mapped_column(String(500), nullable=True)
    
    # Whether other learners can find this account; read it through core/public_profile.py.
    profile_visibility: Mapped[str] = mapped_column(
        String(10), default="public", server_default="public", nullable=False
    )

    # Learning preferences
    native_language: Mapped[str] = mapped_column(String(10), default="vi")
    target_language: Mapped[str] = mapped_column(String(10), default="en")
    # Which language Lexi explains in: "app" follows the UI language the client
    # sends, "native" uses native_language above. The client resolves it.
    lexi_reply_language: Mapped[str] = mapped_column(
        String(10), default="app", server_default="app", nullable=False
    )
    level: Mapped[str] = mapped_column(String(20), default="A1")  # A1, A2, B1, B2, C1, C2
    # Highest level a test has confirmed. `level` is the working level the
    # learner studies at and may set themselves; rank and badges read this one.
    certified_level: Mapped[str | None] = mapped_column(String(5), nullable=True)
    # Onboarding preferences — used to personalize chat/course content. Free-form
    # short slugs from the onboarding UI (e.g. "career", "daily-life"), not enums,
    # since the option set is expected to evolve independently of this schema.
    goal: Mapped[str] = mapped_column(String(30), nullable=True)
    interest: Mapped[str] = mapped_column(String(30), nullable=True)
    # Onboarding answers with no column of their own (extra interests, daily
    # minutes, priority skills, experience); shape: schemas/onboarding_profile.py.
    onboarding_profile: Mapped[dict | None] = mapped_column(PortableJSON, nullable=True)
    total_xp: Mapped[int] = mapped_column(Integer, default=0, nullable=False)  # Total XP earned
    numeric_level: Mapped[int] = mapped_column(Integer, default=1, nullable=False)  # Gamification level (1, 2, 3...)
    rank: Mapped[str] = mapped_column(String(20), default="bronze", nullable=False)  # bronze, silver, gold, platinum, sapphire, ruby, amethyst, master
    rank_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    rank_level_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    rank_proficiency_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    is_onboarding_completed: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
    )
    has_seeded_basic_words: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
    )
    
    # RBAC
    role_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("roles.id", ondelete="SET NULL"),
        nullable=True,  # null = default 'user' role (backward compatible)
        index=True,
    )
    
    # Status & Verification (Phase 1 requirements)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    # Linked auth providers — list of strings, e.g. ["local"], ["google"], ["local", "google"]
    # Guarded rules:
    #   - Registration only creates ["local"]
    #   - Google OAuth *adds* "google" to this list (never self-registerable as "google")
    #   - Admin dashboard requires "google" in this list (real Google account ownership)
    provider: Mapped[list] = mapped_column(PortableJSON, default=lambda: ["local"])

    # Convenience helpers — never stored
    @property
    def has_local_auth(self) -> bool:
        return isinstance(self.provider, list) and "local" in self.provider

    @property
    def can_correct_email(self) -> bool:
        return bool(self.is_active and not self.is_verified and set(self.provider or []) == {"local"})

    @property
    def has_google_auth(self) -> bool:
        return isinstance(self.provider, list) and "google" in self.provider

    def add_provider(self, p: str) -> None:
        """Add a provider to the list if not already present."""
        providers = list(self.provider) if isinstance(self.provider, list) else [self.provider]
        if p not in providers:
            providers.append(p)
        self.provider = providers

    @property
    def cefr_level(self) -> str:
        """Explicit CEFR alias for API contracts while preserving legacy `level`."""
        return self.level

    @cefr_level.setter
    def cefr_level(self, value: str) -> None:
        self.level = value
    
    # Relationships
    role = relationship("Role", back_populates="users", lazy="selectin")
    
    @property
    def role_slug(self) -> str:
        """Return role slug for API serialization."""
        if self.role and hasattr(self.role, "slug"):
            return self.role.slug
        return "user"  # default
    
    @property
    def role_level(self) -> int:
        """Return role level for permission checks."""
        if self.role and hasattr(self.role, "level"):
            return self.role.level
        return 0

    @property
    def is_admin(self) -> bool:
        return self.role_level >= 1

    @property
    def is_super_admin(self) -> bool:
        return self.role_level >= 2
    
    # Referral
    referral_code: Mapped[str] = mapped_column(String(12), unique=True, nullable=True, index=True)
    referred_by: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    # The learner's day (streak, quests, daily reward) follows this IANA zone; NULL is the
    # default learner zone. Read it only through app/core/learner_time.py, which also uses
    # the zone before the last change and when that change took effect.
    timezone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    previous_timezone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    timezone_effective_at: Mapped[datetime | None] = mapped_column(TZDateTime, nullable=True)

    # Timestamps
    created_at: Mapped[datetime] = mapped_column(TZDateTime, default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(
        TZDateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc)
    )
    last_login: Mapped[datetime] = mapped_column(TZDateTime, nullable=True)
    last_login_ip: Mapped[str] = mapped_column(String(50), nullable=True)
    
    def __repr__(self) -> str:
        return f"<User {self.username}>"


# Every leaderboard read filters on is_active + rank (league) — without this the
# query is a full table scan over `users`.
Index("idx_users_active_rank", User.is_active, User.rank)

# One account per address, whatever its letter case; also serves the case-insensitive lookup.
Index("uq_users_email_lower", func.lower(User.email), unique=True)


class UserAuthIdentity(Base):
    """A sign-in provider's stable subject id linked to an account (Apple sends the email only once)."""

    __tablename__ = "user_auth_identities"
    __table_args__ = (
        UniqueConstraint("provider", "subject", name="uq_user_auth_identities_provider_subject"),
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    email_at_link: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        TZDateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class UserDevice(Base):
    """User devices for FCM push notifications."""
    
    __tablename__ = "user_devices"
    
    id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        primary_key=True,
        default=uuid.uuid4
    )
    
    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    
    device_id: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    fcm_token: Mapped[str] = mapped_column(String(500), nullable=True)
    device_type: Mapped[str] = mapped_column(String(20), nullable=False)  # ios, android, web
    device_name: Mapped[str] = mapped_column(String(100), nullable=True)
    
    last_active: Mapped[datetime] = mapped_column(TZDateTime, default=lambda: datetime.now(timezone.utc))
    created_at: Mapped[datetime] = mapped_column(TZDateTime, default=lambda: datetime.now(timezone.utc))
    
    def __repr__(self) -> str:
        return f"<UserDevice {self.device_type} - {self.device_id[:8]}>"


class RefreshToken(Base):
    """Refresh tokens for JWT authentication with rotation support."""
    
    __tablename__ = "refresh_tokens"
    
    id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        primary_key=True,
        default=uuid.uuid4
    )
    
    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    
    # Legacy raw value: nullable and no longer written; dropped in a follow-up release.
    token: Mapped[str | None] = mapped_column(String(500), unique=True, nullable=True, index=True)
    token_hash: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True, index=True)
    family_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True, index=True)
    device_id: Mapped[str] = mapped_column(String(255), nullable=True)
    
    is_revoked: Mapped[bool] = mapped_column(Boolean, default=False)
    is_used: Mapped[bool] = mapped_column(Boolean, default=False)
    
    expires_at: Mapped[datetime] = mapped_column(TZDateTime, nullable=False)
    created_at: Mapped[datetime] = mapped_column(TZDateTime, default=lambda: datetime.now(timezone.utc))
    revoked_at: Mapped[datetime] = mapped_column(TZDateTime, nullable=True)
    rotated_at: Mapped[datetime | None] = mapped_column(TZDateTime, nullable=True)
    
    def __repr__(self) -> str:
        return f"<RefreshToken {self.id}>"
