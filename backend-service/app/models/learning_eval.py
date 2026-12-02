"""Learning-effectiveness study: consent, concept assignment, and Pre/Post sittings.

Within each learner, concepts are randomised into a *practice* arm (spaced
retrieval scheduled by delta-fsrs-v3) and a *control* arm (no practice in this
module), and each learner's own Pre→Post change is compared across arms. The
assignment and the Pre-test submission time are written once and never
updated: an analysis is only valid if neither could move after the fact.
"""

import uuid
from datetime import UTC, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)

from app.core.db_types import GUID, PortableJSON, TZDateTime
from app.models.user import Base


def _now() -> datetime:
    return datetime.now(UTC)


class LearningEvalEnrollment(Base):
    __tablename__ = "learning_eval_enrollments"

    id = Column(GUID(), primary_key=True, default=uuid.uuid4)
    user_id = Column(GUID(), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    consent_version = Column(String(20), nullable=False)
    consented_at = Column(TZDateTime, nullable=False, default=_now)
    withdrawn_at = Column(TZDateTime, nullable=True)
    # "stop": keep what was collected (intention-to-treat); "delete": purge it
    withdrawal_scope = Column(String(10), nullable=True)
    withdrawn_phase = Column(String(20), nullable=True)
    # concept_id -> "practice" | "control"; null until the Pre-test is submitted
    assignment = Column(PortableJSON, nullable=True)
    assignment_seed = Column(Integer, nullable=True)
    assignment_procedure = Column(String(64), nullable=True)
    # concept -> {skill, pre_score}: what the assignment was drawn from, so the
    # randomisation test replays it without re-reading editable question rows
    assignment_inputs = Column(PortableJSON, nullable=True)
    assigned_at = Column(TZDateTime, nullable=True)
    item_bank_version = Column(String(20), nullable=False)
    status = Column(String(20), nullable=False, default="consented")

    __table_args__ = (
        UniqueConstraint("user_id", name="uq_learning_eval_enrollments_user"),
        CheckConstraint(
            "status IN ('consented', 'pre_done', 'post_done', 'withdrawn', 'void')",
            name="ck_learning_eval_enrollments_status",
        ),
        CheckConstraint(
            "withdrawal_scope IS NULL OR withdrawal_scope IN ('stop', 'delete')",
            name="ck_learning_eval_enrollments_withdrawal_scope",
        ),
    )


class LearningEvalAttempt(Base):
    """One Pre- or Post-test sitting; at most one of each per learner."""

    __tablename__ = "learning_eval_attempts"

    id = Column(GUID(), primary_key=True, default=uuid.uuid4)
    user_id = Column(GUID(), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    form = Column(String(4), nullable=False)
    question_ids = Column(PortableJSON, nullable=False)
    form_hash = Column(String(64), nullable=False)
    # each item as sat, answer included; grading and analysis read this, never the live row
    items_snapshot = Column(PortableJSON, nullable=False)
    answers = Column(PortableJSON, nullable=True)
    # question_id -> 1.0 | 0.0, written at submission
    item_scores = Column(PortableJSON, nullable=True)
    score_pct = Column(Float, nullable=True)
    status = Column(String(20), nullable=False, default="in_progress")
    started_at = Column(TZDateTime, nullable=False, default=_now)
    expires_at = Column(TZDateTime, nullable=False)
    submitted_at = Column(TZDateTime, nullable=True)
    days_since_pre = Column(Float, nullable=True)
    late = Column(Boolean, nullable=False, default=False)

    __table_args__ = (
        UniqueConstraint("user_id", "form", name="uq_learning_eval_attempts_user_form"),
        CheckConstraint("form IN ('pre', 'post')", name="ck_learning_eval_attempts_form"),
        CheckConstraint(
            "status IN ('in_progress', 'submitted', 'expired')",
            name="ck_learning_eval_attempts_status",
        ),
        Index("ix_learning_eval_attempts_submitted", "form", "submitted_at"),
    )
