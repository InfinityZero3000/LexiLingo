"""
Proficiency Assessment Models

Database models for tracking user proficiency across multiple language skills.
This system provides a more accurate CEFR level assessment than simple XP accumulation.
"""

from sqlalchemy import CheckConstraint, Column, Date, String, Integer, Float, ForeignKey, Index, Text, Boolean, Enum as SQLEnum
from sqlalchemy.orm import relationship
from app.core.db_types import TZDateTime, PortableJSON, GUID
from datetime import datetime, timezone
import uuid
import enum

from app.models.user import Base


class SkillType(str, enum.Enum):
    """Core language skill types aligned with CEFR."""
    VOCABULARY = "vocabulary"
    GRAMMAR = "grammar"
    READING = "reading"
    LISTENING = "listening"
    SPEAKING = "speaking"
    WRITING = "writing"


class UserProficiencyProfile(Base):
    """
    User's overall proficiency profile.
    
    Tracks the multi-dimensional assessment of user's language abilities.
    `assessed_level` is the learner's working CEFR level (equal to `users.level`):
    a test sets it and the learner may change it. The level a test certified is
    `users.certified_level`. Both are separate from the gamification XP system.
    """
    __tablename__ = "user_proficiency_profiles"
    
    id = Column(GUID(), primary_key=True, default=uuid.uuid4)
    user_id = Column(GUID(), ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False, index=True)
    
    # Working CEFR level (== users.level); the certified one is users.certified_level
    assessed_level = Column(String(5), default="A1", nullable=False)
    overall_score = Column(Float, default=0.0)

    # What the first placement sitting scored, a record only: nothing reads it
    # to certify, and the level exam no longer writes it (rows from before
    # 2026-12-25 may hold an exam result).
    placement_level = Column(String(5), nullable=True)
    placement_at = Column(TZDateTime, nullable=True)
    
    # XP is separate from proficiency (for gamification)
    total_xp = Column(Integer, default=0)
    
    # Assessment statistics
    total_exercises_completed = Column(Integer, default=0)
    total_correct_exercises = Column(Integer, default=0)
    total_lessons_completed = Column(Integer, default=0)
    
    # Timestamps
    last_assessment_at = Column(TZDateTime, nullable=True)
    last_level_change_at = Column(TZDateTime, nullable=True)
    created_at = Column(TZDateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(TZDateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
    
    # Relationships
    skill_scores = relationship("UserSkillScore", back_populates="profile", cascade="all, delete-orphan")
    level_history = relationship("UserLevelHistory", back_populates="profile", cascade="all, delete-orphan")
    
    @property
    def accuracy(self) -> float:
        """Calculate overall accuracy rate."""
        if self.total_exercises_completed == 0:
            return 0.0
        return self.total_correct_exercises / self.total_exercises_completed


class UserSkillScore(Base):
    """
    Individual skill scores for a user.
    
    Each skill (vocabulary, grammar, etc.) has its own score that
    contributes to the overall level assessment.
    """
    __tablename__ = "user_skill_scores"
    
    id = Column(GUID(), primary_key=True, default=uuid.uuid4)
    profile_id = Column(GUID(), ForeignKey("user_proficiency_profiles.id", ondelete="CASCADE"), nullable=False, index=True)
    
    skill = Column(SQLEnum(SkillType), nullable=False)
    score = Column(Float, default=0.0)  # 0-100 scale
    confidence = Column(Float, default=0.0)  # 0-1 scale
    estimated_level = Column(String(5), default="A1")
    
    # Statistics for this skill
    exercises_completed = Column(Integer, default=0)
    correct_exercises = Column(Integer, default=0)
    
    # Trend tracking
    score_7d_ago = Column(Float, nullable=True)  # Score snapshot from 7 days ago
    score_30d_ago = Column(Float, nullable=True)  # Score snapshot from 30 days ago
    
    last_updated = Column(TZDateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
    
    # Relationships
    profile = relationship("UserProficiencyProfile", back_populates="skill_scores")
    
    @property
    def accuracy(self) -> float:
        """Calculate accuracy for this skill."""
        if self.exercises_completed == 0:
            return 0.0
        return self.correct_exercises / self.exercises_completed
    
    @property
    def trend(self) -> str:
        """Get trend direction based on score changes."""
        if self.score_7d_ago is None:
            return "stable"
        diff = self.score - self.score_7d_ago
        if diff > 5:
            return "improving"
        elif diff < -5:
            return "declining"
        return "stable"


class UserLevelHistory(Base):
    """
    History of level changes for a user.
    
    Tracks when and why the user's level changed, enabling
    analysis of progression patterns.
    """
    __tablename__ = "user_level_history"
    
    id = Column(GUID(), primary_key=True, default=uuid.uuid4)
    profile_id = Column(GUID(), ForeignKey("user_proficiency_profiles.id", ondelete="CASCADE"), nullable=False, index=True)
    
    previous_level = Column(String(5), nullable=False)
    new_level = Column(String(5), nullable=False)
    change_type = Column(String(20), nullable=False)  # 'promotion', 'demotion', 'initial'
    
    # Context at time of change
    overall_score = Column(Float, nullable=True)
    skill_scores_snapshot = Column(PortableJSON, nullable=True)  # Snapshot of all skill scores
    exercises_completed = Column(Integer, nullable=True)
    accuracy = Column(Float, nullable=True)
    
    reason = Column(Text, nullable=True)  # Description of why level changed
    triggered_at = Column(TZDateTime, default=lambda: datetime.now(timezone.utc))
    
    # Relationships
    profile = relationship("UserProficiencyProfile", back_populates="level_history")


class ExerciseAttempt(Base):
    """
    Individual exercise attempt tracking.
    
    Records each exercise the user completes for detailed analysis
    and skill score calculation.
    """
    __tablename__ = "exercise_attempts"
    
    id = Column(GUID(), primary_key=True, default=uuid.uuid4)
    user_id = Column(GUID(), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    
    # Exercise details
    exercise_type = Column(String(50), nullable=False)  # vocab_fill_blank, grammar_choice, etc.
    skill = Column(SQLEnum(SkillType), nullable=False)
    difficulty_level = Column(String(5), nullable=False)  # CEFR level of the exercise
    
    # Result
    is_correct = Column(Boolean, nullable=False)
    score = Column(Float, nullable=False)  # 0-100
    time_spent_seconds = Column(Integer, default=0)
    
    # Context
    lesson_id = Column(GUID(), ForeignKey("lessons.id", ondelete="SET NULL"), nullable=True)
    course_id = Column(GUID(), ForeignKey("courses.id", ondelete="SET NULL"), nullable=True)
    
    # Metadata
    attempted_at = Column(TZDateTime, default=lambda: datetime.now(timezone.utc), index=True)
    
    # Additional data (wrong answer, hints used, etc.)
    attempt_metadata = Column(PortableJSON, nullable=True)


class SkillDailyStat(Base):
    """One row per (user, day, skill): the long-term record of practice.

    ExerciseAttempt keeps every individual answer, which nothing reads back and
    which grows without limit — roughly 400 bytes per answer, so an active
    learner costs megabytes a year and the table only ever gets bigger. This
    rollup carries the same information at the resolution anything actually
    needs it, bounded by days-with-activity rather than by how much someone
    practised in a day, and lets the detail rows be pruned after 90 days.

    Kept as sums rather than averages so a day's numbers can be merged with a
    single UPSERT and still yield an exact mean afterwards.
    """
    __tablename__ = "skill_daily_stats"

    user_id = Column(
        GUID(), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    day = Column(Date, primary_key=True)
    skill = Column(SQLEnum(SkillType), primary_key=True)

    attempts = Column(Integer, nullable=False, default=0)
    correct = Column(Integer, nullable=False, default=0)
    score_sum = Column(Float, nullable=False, default=0.0)
    difficulty_sum = Column(Float, nullable=False, default=0.0)

    @property
    def average_score(self) -> float:
        return (self.score_sum / self.attempts) if self.attempts else 0.0

    @property
    def accuracy(self) -> float:
        return (self.correct / self.attempts) if self.attempts else 0.0


class LevelAssessmentTest(Base):
    """
    Formal level assessment test records.
    
    Tracks formal placement/assessment tests that users take
    for official level determination.
    """
    __tablename__ = "level_assessment_tests"
    
    id = Column(GUID(), primary_key=True, default=uuid.uuid4)
    user_id = Column(GUID(), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    
    test_type = Column(String(20), nullable=False)  # 'initial', 'quick', 'comprehensive'
    
    # Results
    assessed_level = Column(String(5), nullable=False)
    overall_score = Column(Float, nullable=False)
    skill_scores = Column(PortableJSON, nullable=False)  # {skill: score, ...}
    
    # Test metadata
    questions_count = Column(Integer, nullable=False)
    correct_count = Column(Integer, nullable=False)
    time_taken_seconds = Column(Integer, nullable=True)
    
    started_at = Column(TZDateTime, nullable=False)
    completed_at = Column(TZDateTime, default=lambda: datetime.now(timezone.utc))
    
    # Whether this assessment resulted in a level change
    level_changed = Column(Boolean, default=False)
    previous_level = Column(String(5), nullable=True)


LEVEL_EXAM_STATUSES = ("in_progress", "submitted", "expired")


class LevelExamAttempt(Base):
    """One sitting of the promotion exam.

    The paper is fixed at start (`sections`: level -> question ids) so a reload
    resumes the same questions, and graded on the server so answers never
    travel to the client before submission. An expired sitting counts as a
    failed one for the cooldown — otherwise a learner could start, read the
    paper, let it lapse and start again at once. `excused` is a failed or lapsed
    sitting an admin voided: it counts toward no cooldown, its questions stay seen.
    """

    __tablename__ = "level_exam_attempts"

    id = Column(GUID(), primary_key=True, default=uuid.uuid4)
    user_id = Column(GUID(), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    from_level = Column(String(5), nullable=False)
    sections = Column(PortableJSON, nullable=False)
    answers = Column(PortableJSON, nullable=True)
    status = Column(String(20), nullable=False, default="in_progress")
    started_at = Column(TZDateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    expires_at = Column(TZDateTime, nullable=False)
    submitted_at = Column(TZDateTime, nullable=True)
    result_level = Column(String(5), nullable=True)
    section_scores = Column(PortableJSON, nullable=True)
    score = Column(Float, nullable=True)
    # When the learner may sit again, fixed as the sitting closes; NULL if it did not fail.
    retry_at = Column(TZDateTime, nullable=True)

    __table_args__ = (
        Index("ix_level_exam_attempts_user_started", "user_id", "started_at"),
        CheckConstraint(
            "status IN ('in_progress', 'submitted', 'expired', 'excused')",
            name="ck_level_exam_attempts_status",
        ),
    )


class ExamItemExposure(Base):
    """One exam question shown to one learner: how often an item is seen and how hard it proves to be."""

    __tablename__ = "exam_item_exposures"

    attempt_id = Column(GUID(), ForeignKey("level_exam_attempts.id", ondelete="CASCADE"), primary_key=True)
    question_id = Column(GUID(), ForeignKey("question_bank.id", ondelete="CASCADE"), primary_key=True)
    user_id = Column(GUID(), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    content_hash = Column(String(64), nullable=False)
    shown_at = Column(TZDateTime, nullable=False)
    # NULL until the sitting is submitted; `correct` stays NULL when the question changed meanwhile.
    answered = Column(Boolean, nullable=True)
    correct = Column(Boolean, nullable=True)

    __table_args__ = (
        Index("ix_exam_item_exposures_question_shown", "question_id", "shown_at"),
        Index("ix_exam_item_exposures_user", "user_id"),
    )
