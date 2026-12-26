"""Server-verified user entitlement state (source of truth for premium gating)."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.db_types import GUID, TZDateTime


class UserEntitlement(Base):
    """One row per (user, entitlement id), refreshed from RevenueCat on sync."""

    __tablename__ = "user_entitlements"

    id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        primary_key=True,
        default=uuid.uuid4,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    entitlement_id: Mapped[str] = mapped_column(String(100), nullable=False)
    product_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(
        TZDateTime,
        nullable=True,
    )
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="revenuecat")
    # When the store event that last wrote this row happened: an older event delivered
    # late (RevenueCat retries out of order) must not undo a newer one.
    last_event_at: Mapped[datetime | None] = mapped_column(TZDateTime, nullable=True)
    synced_at: Mapped[datetime] = mapped_column(
        TZDateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "entitlement_id",
            name="uq_user_entitlement_user_entitlement",
        ),
    )


class RevenueCatWebhookEvent(Base):
    """One row per RevenueCat webhook event id we answered, so a retry is a no-op.
    Pruned after `WEBHOOK_EVENT_RETENTION_DAYS` (RevenueCat stops retrying within hours)."""

    __tablename__ = "revenuecat_webhook_events"

    event_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    app_user_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    environment: Mapped[str | None] = mapped_column(String(16), nullable=True)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    event_at: Mapped[datetime | None] = mapped_column(TZDateTime, nullable=True)
    received_at: Mapped[datetime] = mapped_column(
        TZDateTime,
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
        index=True,
    )
