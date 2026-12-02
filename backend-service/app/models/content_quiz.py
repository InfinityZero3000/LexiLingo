"""A learner's sitting of a News or Book quiz, graded on the server."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import Column, ForeignKey, Integer, String, UniqueConstraint

from app.core.db_types import GUID, PortableJSON, TZDateTime
from app.models.user import Base


class ContentQuizAttempt(Base):
    __tablename__ = "content_quiz_attempts"
    __table_args__ = (UniqueConstraint("user_id", "quiz_key", name="uq_content_quiz_attempt"),)

    id = Column(GUID(), primary_key=True, default=uuid.uuid4)
    user_id = Column(GUID(), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    # The api_cache_entries key the quiz (and its answer key) is stored under.
    quiz_key = Column(String(200), nullable=False)
    # {question_id: selected_index}; the first answer to a question is the one graded.
    answers = Column(PortableJSON, nullable=False, default=dict)
    completed_at = Column(TZDateTime, nullable=True)
    xp_awarded = Column(Integer, nullable=False, default=0)
    created_at = Column(TZDateTime, nullable=False, default=lambda: datetime.now(UTC))
