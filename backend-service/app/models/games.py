"""
Games Models — English Games + XP System
Phase 3: English Games with XP accumulation

Models:
- GameWord: Word library per CEFR level for games
- GameSession: Track each game played
- XPTransaction: Audit trail for all XP awards
"""

import uuid
from datetime import date, datetime, timezone
from sqlalchemy import (
    String,
    Integer,
    Boolean,
    Date,
    ForeignKey,
    Text,
    Float,
    Index,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.db_types import GUID, TZDateTime, PortableJSON


class GameWord(Base):
    """
    Word library for games (Word Scramble, Hangman, Spelling Bee, Matching).
    Pre-seeded per CEFR level and category.
    """

    __tablename__ = "game_words"

    id: Mapped[uuid.UUID] = mapped_column(
        GUID(), primary_key=True, default=uuid.uuid4
    )

    word: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    definition: Mapped[str] = mapped_column(Text, nullable=False)
    hint: Mapped[str] = mapped_column(Text, nullable=True)  # Brief hint without giving away
    example_sentence: Mapped[str] = mapped_column(Text, nullable=True)
    ipa_pronunciation: Mapped[str] = mapped_column(String(200), nullable=True)

    cefr_level: Mapped[str] = mapped_column(String(2), nullable=False, index=True)  # A1–C2
    category: Mapped[str] = mapped_column(String(50), nullable=False, index=True)   # food, animals, etc.

    # Synonyms/Vietnamese for matching game variations
    synonyms: Mapped[list] = mapped_column(PortableJSON, nullable=True)         # ["large", "vast"]
    vietnamese_translation: Mapped[str] = mapped_column(String(200), nullable=True)

    # Word difficulty metadata
    letter_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    xp_value: Mapped[int] = mapped_column(Integer, default=10)  # Base XP for this word

    created_at: Mapped[datetime] = mapped_column(TZDateTime, default=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        Index("idx_game_words_level_category", "cefr_level", "category"),
    )

    def __repr__(self) -> str:
        return f"<GameWord {self.word} [{self.cefr_level}]>"


class GameSession(Base):
    """
    Record of each game played by a user.
    Used for anti-cheat validation, leaderboards, and progress tracking.
    """

    __tablename__ = "game_sessions"

    id: Mapped[uuid.UUID] = mapped_column(
        GUID(), primary_key=True, default=uuid.uuid4
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    game_type: Mapped[str] = mapped_column(
        String(50), nullable=False, index=True
    )  # word_scramble | fill_blank | matching | spelling_bee | grammar_quiz | hangman

    # Score details
    score: Mapped[int] = mapped_column(Integer, default=0)            # Raw score (e.g. correct answers)
    total_questions: Mapped[int] = mapped_column(Integer, default=0)  # Total possible
    correct_answers: Mapped[int] = mapped_column(Integer, default=0)
    xp_earned: Mapped[int] = mapped_column(Integer, default=0)

    # Session metadata
    cefr_level: Mapped[str] = mapped_column(String(2), nullable=True)  # Level played at
    category: Mapped[str] = mapped_column(String(50), nullable=True)   # Category chosen
    duration_seconds: Mapped[int] = mapped_column(Integer, nullable=True)  # Actual play time

    # Anti-cheat fields
    started_at: Mapped[datetime] = mapped_column(TZDateTime, nullable=True)
    completed_at: Mapped[datetime] = mapped_column(TZDateTime, nullable=True)
    xp_awarded: Mapped[bool] = mapped_column(Boolean, default=False)

    # Extra data (hints used, streak at time of game, etc.)
    session_data: Mapped[dict] = mapped_column(PortableJSON, nullable=True)

    created_at: Mapped[datetime] = mapped_column(TZDateTime, default=lambda: datetime.now(timezone.utc))

    __table_args__ = (
        Index("idx_game_sessions_user_type", "user_id", "game_type"),
        Index("idx_game_sessions_created", "created_at"),
    )

    def __repr__(self) -> str:
        return f"<GameSession {self.game_type} user={self.user_id} xp={self.xp_earned}>"


class XPTransaction(Base):
    """
    Immutable audit log of all XP awards across all sources.
    Used for leaderboards, history view, and anti-cheat.
    """

    __tablename__ = "xp_transactions"

    id: Mapped[uuid.UUID] = mapped_column(
        GUID(), primary_key=True, default=uuid.uuid4
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Trusted accounting policy; never taken from a public award request.
    counts_toward_daily_cap: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    amount: Mapped[int] = mapped_column(Integer, nullable=False)  # XP awarded (after multipliers)
    base_amount: Mapped[int] = mapped_column(Integer, nullable=False)  # Raw XP before multipliers
    multiplier: Mapped[float] = mapped_column(Float, default=1.0)     # Streak multiplier applied

    # Source tracking
    source: Mapped[str] = mapped_column(
        String(50), nullable=False, index=True
    )  # game | news | youtube | podcast | book | lesson | daily_challenge
    source_id: Mapped[str] = mapped_column(String(100), nullable=True)  # e.g. game session UUID
    source_detail: Mapped[str] = mapped_column(String(100), nullable=True)  # e.g. "word_scramble"

    # How long the activity took, as the client reported it. Null for sources
    # that have no duration (a quiz answer, a claimed reward). This is what
    # minute-based quests count — "watch 20 minutes of video" needs the minutes
    # somewhere durable, and this row is already written once per activity and
    # deduped on (user_id, source, source_id).
    #
    # Unverified for content sources, so treat it as a claim, not a measurement:
    # a single award contributes at most MAX_STUDY_MINUTES_PER_AWARD to any
    # total derived from it.
    duration_seconds: Mapped[int] = mapped_column(Integer, nullable=True)

    # The learner's own day the award counted toward (DailyActivity.activity_date). NULL on
    # rows written before it existed: read those by their UTC date.
    learner_day: Mapped[date | None] = mapped_column(Date, nullable=True)

    # Level snapshot at time of award
    level_before: Mapped[int] = mapped_column(Integer, nullable=True)
    level_after: Mapped[int] = mapped_column(Integer, nullable=True)
    leveled_up: Mapped[bool] = mapped_column(Boolean, default=False)

    created_at: Mapped[datetime] = mapped_column(TZDateTime, default=lambda: datetime.now(timezone.utc), index=True)

    __table_args__ = (
        Index("idx_xp_transactions_user_created", "user_id", "created_at"),
        Index("idx_xp_transactions_source", "source"),
        Index(
            "uq_xp_transactions_user_source_ref",
            "user_id",
            "source",
            "source_id",
            unique=True,
            postgresql_where=text("source_id IS NOT NULL"),
            sqlite_where=text("source_id IS NOT NULL"),
        ),
    )

    def __repr__(self) -> str:
        return f"<XPTransaction {self.source} +{self.amount} user={self.user_id}>"
