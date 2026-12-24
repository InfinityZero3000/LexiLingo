"""Blind human labels for the shadow writing grader.

An item is a snapshot of one graded writing answer, taken at its first rating, so a label
still means something after the attempt's grade is pruned. `answer_text` is the only
learner-written field and is cleared 180 days after the learner wrote it (`answered_at`); scores and the grade snapshot stay.
"""
import uuid
from datetime import UTC, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    false,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.db_types import GUID, PortableJSON, TZDateTime

LABEL_SPLITS = ("calibration", "holdout")
LABEL_CRITERIA = ("task_fulfilment", "coherence", "grammar", "vocabulary")


def _now() -> datetime:
    return datetime.now(UTC)


class ProductiveLabelItem(Base):
    __tablename__ = "productive_label_items"
    __table_args__ = (
        CheckConstraint("split IN ('calibration', 'holdout')", name="ck_productive_label_items_split"),
        Index("ix_productive_label_items_user_id", "user_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=uuid.uuid4)
    question_attempt_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("question_attempts.id", ondelete="SET NULL"), nullable=True, unique=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    split: Mapped[str] = mapped_column(String(12), nullable=False)
    cefr: Mapped[str] = mapped_column(String(2), nullable=False)
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    answer_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    answered_at: Mapped[datetime] = mapped_column(TZDateTime, nullable=False)
    grade: Mapped[dict] = mapped_column(PortableJSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(TZDateTime, default=_now, nullable=False)


class ProductiveLabel(Base):
    __tablename__ = "productive_labels"
    __table_args__ = (
        UniqueConstraint("item_id", "rater_id", name="uq_productive_labels_item_rater"),
        *(
            CheckConstraint(f"{c} IS NULL OR {c} BETWEEN 0 AND 3", name=f"ck_productive_labels_{c}_range")
            for c in LABEL_CRITERIA
        ),
        CheckConstraint(
            "unratable OR (task_fulfilment IS NOT NULL AND coherence IS NOT NULL "
            "AND grammar IS NOT NULL AND vocabulary IS NOT NULL)",
            name="ck_productive_labels_complete",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=uuid.uuid4)
    item_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("productive_label_items.id", ondelete="CASCADE"), nullable=False, index=True
    )
    rater_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    task_fulfilment: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    coherence: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    grammar: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    vocabulary: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    unratable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(TZDateTime, default=_now, nullable=False)
