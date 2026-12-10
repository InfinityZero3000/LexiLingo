"""Admin-reviewed prerequisite_of edges between KG concepts.

Edges live here, not in the KG files: ai-service merges the approved ones in memory so the
KG content version (and every card key derived from it) does not move.
"""
import uuid
from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.db_types import GUID, TZDateTime

KG_EDGE_STATUSES = ("proposed", "approved", "rejected", "retired")


def _now() -> datetime:
    return datetime.now(timezone.utc)


class KgPrerequisiteEdge(Base):
    __tablename__ = "kg_prerequisite_edges"
    __table_args__ = (
        UniqueConstraint("prerequisite_id", "dependent_id", name="uq_kg_prerequisite_edges_pair"),
        CheckConstraint("prerequisite_id <> dependent_id", name="ck_kg_prerequisite_edges_no_self_loop"),
        CheckConstraint(
            "status IN ('proposed', 'approved', 'rejected', 'retired')",
            name="ck_kg_prerequisite_edges_status",
        ),
        Index("ix_kg_prerequisite_edges_status", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=uuid.uuid4)
    prerequisite_id: Mapped[str] = mapped_column(String(255), nullable=False)
    dependent_id: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="proposed")
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    proposed_by: Mapped[uuid.UUID | None] = mapped_column(GUID(), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(GUID(), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(TZDateTime, nullable=True)
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(TZDateTime, default=_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(TZDateTime, default=_now, onupdate=_now, nullable=False)
