"""Learners' reports about an AI answer in chat."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.db_types import GUID, TZDateTime

REPORT_SOURCES = ("lexi_chat", "topic_chat")
REPORT_REASONS = ("wrong", "confusing", "inappropriate", "other")
REPORT_STATUSES = ("open", "resolved", "dismissed")


class AiAnswerReport(Base):
    """One learner's report of one message. The text is what the learner's app showed, kept because chat
    history lives in another database and can be deleted."""

    __tablename__ = "ai_answer_reports"

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    source: Mapped[str] = mapped_column(String(20), nullable=False)
    message_id: Mapped[str] = mapped_column(String(128), nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    answer: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(String(20), nullable=False)
    note: Mapped[str] = mapped_column(String(500), nullable=False, default="", server_default="")
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="open", server_default="open")
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(TZDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(TZDateTime, default=lambda: datetime.now(UTC), nullable=False)

    __table_args__ = (
        UniqueConstraint("user_id", "source", "message_id", name="uq_ai_answer_reports_message"),
        CheckConstraint("status IN ('open', 'resolved', 'dismissed')", name="ck_ai_answer_reports_status"),
        Index("ix_ai_answer_reports_status_created", "status", "created_at"),
    )
