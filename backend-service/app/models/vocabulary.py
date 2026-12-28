"""
Vocabulary and Spaced Repetition System (SRS) Models
Phase 3: Intelligent Vocabulary Learning with SM-2 Algorithm
"""

import enum
import re
import unicodedata
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy import Enum as SQLEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates

from app.core.database import Base
from app.core.db_types import GUID, PortableJSON, TZDateTime


class VocabularyStatus(str, enum.Enum):
    """Status of vocabulary in user's collection"""
    LEARNING = "learning"      # Just added, < 3 reviews
    REVIEWING = "reviewing"    # 3+ reviews, not mastered
    MASTERED = "mastered"      # mastery >= 0.85 and stability >= 21 days (crud/vocabulary.py)
    ARCHIVED = "archived"      # User archived


class PartOfSpeech(str, enum.Enum):
    """Part of speech categories"""
    NOUN = "noun"
    VERB = "verb"
    ADJECTIVE = "adjective"
    ADVERB = "adverb"
    PRONOUN = "pronoun"
    PREPOSITION = "preposition"
    CONJUNCTION = "conjunction"
    INTERJECTION = "interjection"
    PHRASE = "phrase"


class DifficultyLevel(str, enum.Enum):
    """CEFR difficulty levels"""
    A1 = "A1"
    A2 = "A2"
    B1 = "B1"
    B2 = "B2"
    C1 = "C1"
    C2 = "C2"


def normalized_vocabulary_word(word: str) -> str:
    """Identity used to suppress the same word across spelling case and POS."""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", word).strip().lower())


# These single function words add little to discovery. Phrases such as
# "do research" remain eligible, and explicitly saved words remain reviewable.
BASIC_DISCOVERY_WORDS = frozenset(
    "a an the i me my mine myself we us our ours ourselves you your yours yourself "
    "yourselves he him his himself she her hers herself it its itself they them "
    "their theirs themselves this that these those who whom whose what which "
    "where when why how am is are was were be been being do does did done "
    "have has had having can could may might must shall should will would "
    "and or but if so nor yet as at by for from in into of on onto to up "
    "with without not no yes there here than then too very some any all each "
    "every both either neither other another much many more most such "
    "about after before between down off out over under through because while "
    "since until".split()
)


def discovery_columns(word: str) -> dict:
    normalized = normalized_vocabulary_word(word)
    return {"normalized_word": normalized, "is_basic": normalized in BASIC_DISCOVERY_WORDS}


# A multi-row insert().values([...]) has to pass discovery_columns() itself:
# get_current_parameters() raises KeyError there on SQLAlchemy 2.1.
def _normalized_from_insert(context) -> str:
    return normalized_vocabulary_word(context.get_current_parameters()["word"])


def _basic_from_insert(context) -> bool:
    return _normalized_from_insert(context) in BASIC_DISCOVERY_WORDS


# Stand-in definitions (crud USER_SAVED_PLACEHOLDER, the news crawler's prefix, an empty
# one) are not a sense, so two parts of speech may share them.
SENSE_INDEX_WHERE = (
    "btrim(definition) <> '' "
    "AND definition NOT LIKE 'A user-saved word:%' "
    "AND definition NOT LIKE 'Seeded from crawled lesson context%'"
)


class VocabularyItem(Base):
    """
    Master vocabulary database - contains all available vocabulary words.
    Shared across all users, tied to specific courses/lessons.
    """
    
    __tablename__ = "vocabulary_items"
    
    id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        primary_key=True,
        default=uuid.uuid4
    )
    
    # Core vocabulary data
    word: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    normalized_word: Mapped[str] = mapped_column(String(255), nullable=False, default=_normalized_from_insert, server_default="")
    cefr_source: Mapped[str] = mapped_column(String(30), nullable=False, default="unverified", server_default="unverified")
    content_status: Mapped[str] = mapped_column(String(20), nullable=False, default="unverified", server_default="unverified")
    is_basic: Mapped[bool] = mapped_column(Boolean, nullable=False, default=_basic_from_insert, server_default="false")
    definition: Mapped[str] = mapped_column(Text, nullable=False)
    
    # Multilingual support
    translation: Mapped[dict] = mapped_column(PortableJSON, nullable=True)
    # Example: {"vi": "xin chào", "examples": ["Hello, how are you?", "Hello world!"]}
    
    # Pronunciation
    pronunciation: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)  # IPA: /həˈloʊ/
    audio_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    
    # Classification
    part_of_speech: Mapped[str] = mapped_column(
        SQLEnum(PartOfSpeech, name="part_of_speech_enum"),
        nullable=False,
        index=True
    )
    difficulty_level: Mapped[str] = mapped_column(
        SQLEnum(DifficultyLevel, name="difficulty_level_enum"),
        nullable=False,
        index=True
    )
    
    # Related content
    course_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(),
        ForeignKey("courses.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )
    lesson_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(),
        ForeignKey("lessons.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )
    
    # Additional metadata
    usage_frequency: Mapped[int] = mapped_column(Integer, default=0)  # How often word appears
    tags: Mapped[Optional[dict]] = mapped_column(PortableJSON, nullable=True)  # ["business", "travel", "casual"]
    
    created_at: Mapped[datetime] = mapped_column(TZDateTime, default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(
        TZDateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc)
    )
    
    # Indexes for performance
    __table_args__ = (
        Index("ix_vocab_discovery", "content_status", "is_basic", "difficulty_level", text("usage_frequency DESC"), "normalized_word", "id"),
        Index("ix_vocab_normalized_word", "normalized_word", "id"),
        Index("ix_vocabulary_items_lower_word", text("lower(word)")),
        Index("ix_vocabulary_items_course_difficulty", "course_id", "difficulty_level"),
        # Keyset cursor of the enrichment sweep (find_incomplete_ids).
        Index("ix_vocabulary_items_updated_at_id", "updated_at", "id"),
        UniqueConstraint("word", "part_of_speech", name="uq_vocab_word_pos"),
        # "Apple" and "apple" are one headword.
        Index("uq_vocab_lower_word_pos", text("lower(word)"), "part_of_speech", unique=True),
        # One sense, one card: the same definition under a second part of speech was a
        # mislabelled duplicate (2,906 of them on 2026-12-22). Placeholders are not senses.
        Index(
            "uq_vocab_word_sense",
            text("lower(word)"),
            text("md5(lower(btrim(definition)))"),
            unique=True,
            postgresql_where=text(SENSE_INDEX_WHERE),
        ).ddl_if(dialect="postgresql"),  # SQLite has no md5()
    )

    @validates("word")
    def normalize_word(self, key: str, value: str) -> str:
        self.normalized_word = normalized_vocabulary_word(value)
        self.is_basic = self.normalized_word in BASIC_DISCOVERY_WORDS
        return value


class VocabularyFeedback(Base):
    """Explicit learner feedback, separate from review/scheduling evidence."""

    __tablename__ = "vocabulary_feedback"
    user_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    vocabulary_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("vocabulary_items.id", ondelete="CASCADE"), primary_key=True)
    action: Mapped[str] = mapped_column(String(10), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(TZDateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    __table_args__ = (CheckConstraint("action IN ('known', 'skip')", name="ck_vocabulary_feedback_action"),)


class VocabularyDailyWord(Base):
    """One durable daily discovery assignment per learner and learner day (`utc_date` is its old name)."""

    __tablename__ = "vocabulary_daily_words"
    user_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    utc_date: Mapped[date] = mapped_column(Date, primary_key=True)
    vocabulary_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("vocabulary_items.id", ondelete="CASCADE"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(TZDateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    push_claimed_at: Mapped[Optional[datetime]] = mapped_column(TZDateTime, nullable=True)


class UserVocabulary(Base):
    """
    User's personal vocabulary collection with SRS (Spaced Repetition System) data.
    Implements SuperMemo SM-2 algorithm for optimal review scheduling.
    """
    
    __tablename__ = "user_vocabulary"
    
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
    
    vocabulary_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("vocabulary_items.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    
    status: Mapped[str] = mapped_column(
        SQLEnum(VocabularyStatus, name="vocabulary_status_enum", values_callable=lambda obj: [e.value for e in obj]),
        nullable=False,
        default=VocabularyStatus.LEARNING,
        index=True
    )
    
    # Where the word was saved from (chat, youtube, topic_study...); null on old rows.
    source_type: Mapped[str | None] = mapped_column(String(30), nullable=True)

    # ===== SuperMemo SM-2 Algorithm Fields =====
    ease_factor: Mapped[float] = mapped_column(Float, default=2.5)
    # Range: 1.3 - 3.0 (typically)
    # Higher = easier to remember, longer intervals
    
    interval: Mapped[int] = mapped_column(Integer, default=1)
    # Days until next review (1, 6, then multiplied by ease_factor)
    
    repetitions: Mapped[int] = mapped_column(Integer, default=0)
    # Number of consecutive correct reviews
    
    next_review_date: Mapped[datetime] = mapped_column(
        TZDateTime,
        default=lambda: datetime.now(timezone.utc) + timedelta(days=1),
        index=True
    )
    
    last_reviewed_at: Mapped[Optional[datetime]] = mapped_column(TZDateTime, nullable=True)

    # ===== FSRS Algorithm Fields =====
    fsrs_stability: Mapped[Optional[float]] = mapped_column(Float, default=0.0, nullable=True)
    fsrs_difficulty: Mapped[Optional[float]] = mapped_column(Float, default=0.0, nullable=True)
    fsrs_elapsed_days: Mapped[Optional[int]] = mapped_column(Integer, default=0, nullable=True)
    fsrs_scheduled_days: Mapped[Optional[int]] = mapped_column(Integer, default=0, nullable=True)
    fsrs_reps: Mapped[Optional[int]] = mapped_column(Integer, default=0, nullable=True)
    fsrs_lapses: Mapped[Optional[int]] = mapped_column(Integer, default=0, nullable=True)
    fsrs_state: Mapped[Optional[int]] = mapped_column(Integer, default=0, nullable=True)
    fsrs_last_review: Mapped[Optional[datetime]] = mapped_column(TZDateTime, nullable=True)
    
    # ===== Statistics =====
    total_reviews: Mapped[int] = mapped_column(Integer, default=0)
    correct_reviews: Mapped[int] = mapped_column(Integer, default=0)
    streak: Mapped[int] = mapped_column(Integer, default=0)  # Consecutive correct answers
    longest_streak: Mapped[int] = mapped_column(Integer, default=0)
    
    # Gamification
    total_xp_earned: Mapped[int] = mapped_column(Integer, default=0)
    
    # User notes
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    
    added_at: Mapped[datetime] = mapped_column(TZDateTime, default=lambda: datetime.now(timezone.utc))

    resave_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    last_resaved_at: Mapped[Optional[datetime]] = mapped_column(TZDateTime, nullable=True)
    
    # Relationships
    vocabulary: Mapped["VocabularyItem"] = relationship("VocabularyItem")
    
    # Indexes for efficient queries
    __table_args__ = (
        Index("ix_user_vocabulary_user_status", "user_id", "status"),
        Index("ix_user_vocabulary_next_review", "user_id", "next_review_date"),
        Index("ix_user_vocabulary_unique", "user_id", "vocabulary_id", unique=True),
    )
    
    @property
    def is_due(self) -> bool:
        """Check if vocabulary is due for review"""
        return datetime.now(timezone.utc) >= self.next_review_date
    
    @property
    def accuracy(self) -> float:
        """Calculate accuracy percentage"""
        if self.total_reviews == 0:
            return 0.0
        return (self.correct_reviews / self.total_reviews) * 100


class VocabularyReview(Base):
    """
    Individual review records for analytics and progress tracking.
    Stores each review attempt with quality rating.
    """
    
    __tablename__ = "vocabulary_reviews"
    
    id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        primary_key=True,
        default=uuid.uuid4
    )
    
    user_vocabulary_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("user_vocabulary.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    
    # SM-2 Quality rating (0-5)
    quality: Mapped[int] = mapped_column(Integer, nullable=False)
    """
    Quality scale (SuperMemo SM-2):
    5 - Perfect: Instant recall
    4 - Correct: After hesitation
    3 - Correct: With difficulty
    2 - Incorrect: But word remembered
    1 - Incorrect: Barely remembered
    0 - Complete blackout
    """
    
    # Performance metrics
    time_spent_ms: Mapped[int] = mapped_column(Integer, default=0)  # Milliseconds
    
    # SRS state after this review
    ease_factor_after: Mapped[float] = mapped_column(Float, nullable=True)
    interval_after: Mapped[int] = mapped_column(Integer, nullable=True)
    
    reviewed_at: Mapped[datetime] = mapped_column(TZDateTime, default=lambda: datetime.now(timezone.utc), index=True)
    
    # Indexes
    __table_args__ = (
        Index("ix_vocabulary_reviews_user_vocab_date", "user_vocabulary_id", "reviewed_at"),
    )


class VocabularyDeck(Base):
    """
    User-created custom vocabulary decks/collections.
    Phase 3: Allow users to organize vocabulary into themed groups.
    """
    
    __tablename__ = "vocabulary_decks"
    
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
    
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    
    # Deck settings
    is_public: Mapped[bool] = mapped_column(Boolean, default=False)  # Future: Share decks
    color: Mapped[str] = mapped_column(String(7), default="#2196F3")  # Hex color
    
    created_at: Mapped[datetime] = mapped_column(TZDateTime, default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(
        TZDateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc)
    )
    
    __table_args__ = (
        Index("ix_vocabulary_decks_user", "user_id"),
    )


class VocabularyDeckItem(Base):
    """
    Junction table: Links vocabulary items to custom decks.
    Many-to-many relationship between UserVocabulary and VocabularyDeck.
    """
    
    __tablename__ = "vocabulary_deck_items"
    
    id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        primary_key=True,
        default=uuid.uuid4
    )
    
    deck_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("vocabulary_decks.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    
    user_vocabulary_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("user_vocabulary.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    
    order: Mapped[int] = mapped_column(Integer, default=0)  # Custom ordering in deck
    
    added_at: Mapped[datetime] = mapped_column(TZDateTime, default=lambda: datetime.now(timezone.utc))
    
    __table_args__ = (
        Index("ix_vocabulary_deck_items_unique", "deck_id", "user_vocabulary_id", unique=True),
    )
