"""
Progress Schemas
Pydantic schemas for progress tracking endpoints
Enhanced for roadmap/learning path UI
"""
from datetime import datetime
from typing import Optional, List, Dict, Any, Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, field_validator
from enum import Enum

from app.core.client_time import MAX_ANSWER_MS, clamp_duration


class QuestionType(str, Enum):
    """Question types in lessons"""
    MULTIPLE_CHOICE = "multiple_choice"
    TRUE_FALSE = "true_false"
    FILL_BLANK = "fill_blank"
    MATCHING = "matching"
    REORDER = "reorder"
    LISTENING = "listening"
    SPEAKING = "speaking"
    TRANSLATION = "translation"
    TRANSLATE = "translate"


class MasteryLevel(str, Enum):
    """Vocabulary mastery levels for SRS"""
    LEARNING = "learning"
    REVIEWING = "reviewing"
    MASTERED = "mastered"


class UserProgressSummary(BaseModel):
    """User's overall progress summary"""
    total_xp: int
    courses_enrolled: int
    courses_completed: int
    lessons_completed: int
    current_streak: int
    longest_streak: int
    achievements_unlocked: int
    
    model_config = ConfigDict(from_attributes=True)


class CourseProgressDetail(BaseModel):
    """Detailed progress for a specific course"""
    course_id: str
    course_title: str
    progress_percentage: float
    lessons_completed: int
    total_lessons: int
    total_xp_earned: int
    started_at: datetime
    last_activity_at: datetime
    estimated_completion_days: Optional[int] = None
    
    model_config = ConfigDict(from_attributes=True)


class CourseProgressResponse(BaseModel):
    """Response with course progress details"""
    course: CourseProgressDetail
    units_progress: list[dict]  # List of unit progress details
    
    model_config = ConfigDict(from_attributes=True)


class UserActivityLog(BaseModel):
    """User activity log entry"""
    date: datetime
    lessons_completed: int
    xp_earned: int
    time_spent_minutes: int
    
    model_config = ConfigDict(from_attributes=True)


class ProgressStatsResponse(BaseModel):
    """Comprehensive progress statistics"""
    summary: UserProgressSummary
    recent_activity: list[UserActivityLog]
    course_progress: list[CourseProgressDetail]
    
    model_config = ConfigDict(from_attributes=True)


# ============================================================================
# NEW: Lesson Attempt Schemas for Learning Sessions
# ============================================================================

class LessonStartRequest(BaseModel):
    """Request to start a lesson"""
    lesson_id: UUID


class LessonStartResponse(BaseModel):
    """Response when starting a lesson"""
    attempt_id: UUID
    lesson_id: UUID
    started_at: datetime
    total_questions: int
    lives_remaining: int = 3
    # Premium: a wrong answer takes no heart.
    unlimited_hearts: bool = False
    hints_available: int = 3
    # On resume: the questions this attempt already graded. A client that starts
    # again at question 1 would be told the old verdict for whatever it picked.
    answered_question_ids: List[str] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)


class AnswerSubmitRequest(BaseModel):
    """Submit an answer for a question"""
    question_id: str
    question_type: QuestionType
    user_answer: str | Dict[str, Any]
    # Diagnostic only; the server measures answer time itself.
    time_spent_ms: int = Field(..., ge=0, le=MAX_ANSWER_MS)
    hint_used: bool = False
    confidence_score: Optional[float] = Field(None, ge=0.0, le=1.0)

    @field_validator("time_spent_ms", mode="before")
    @classmethod
    def _clamp_time(cls, v):
        return clamp_duration(v, MAX_ANSWER_MS)


QUESTION_ID_MAX_LENGTH = 255  # QuestionAttempt.question_id storage limit


class LessonHintRequest(BaseModel):
    question_id: str = Field(..., min_length=1, max_length=QUESTION_ID_MAX_LENGTH)


class LessonHintResponse(BaseModel):
    """What the hint reveals; ``eliminated`` are option texts to strike out."""
    kind: str
    eliminated: List[str] = []
    text: Optional[str] = None
    hints_remaining: int


class AnswerSubmitResponse(BaseModel):
    """Response after submitting an answer"""
    question_attempt_id: UUID
    is_correct: bool
    correct_answer: Optional[str | Dict[str, Any]] = None
    explanation: Optional[str] = None
    xp_earned: int = 0
    lives_remaining: int
    hints_remaining: int
    current_score: float
    
    model_config = ConfigDict(from_attributes=True)


class LessonCompleteRequest(BaseModel):
    """Request to complete a lesson"""
    attempt_id: UUID


class LessonCompleteResponse(BaseModel):
    """Response when completing a lesson"""
    attempt_id: UUID
    passed: bool
    final_score: float
    pass_threshold: int = Field(..., ge=0, le=100)
    total_xp_earned: int
    unit_gems_awarded: int = 0
    course_progress: Optional[float] = None  # 0-100, the course after this attempt
    time_spent_seconds: int
    accuracy: float = Field(..., ge=0.0, le=100.0)
    stars_earned: int = Field(..., ge=0, le=3)
    next_lesson_unlocked: Optional[UUID] = None
    achievements_unlocked: List[UUID] = Field(default_factory=list)
    
    # Stats
    total_questions: int
    correct_answers: int
    wrong_answers: int
    hints_used: int
    
    model_config = ConfigDict(from_attributes=True)


class FeedbackCriterion(BaseModel):
    criterion: Literal["task_fulfilment", "coherence", "grammar", "vocabulary"]
    band: Literal["strong", "partly", "focus"]
    quote: str


class ProductiveFeedbackItem(BaseModel):
    """Formative notes on one writing or read-aloud answer. No score, pass flag or reference answer by design."""
    question_id: str
    kind: Literal["writing", "read_aloud"]
    status: Literal["ready", "pending", "own_words", "unavailable"]
    criteria: list[FeedbackCriterion] | None = None
    heard: str | None = None
    band: Literal["strong", "partly", "focus"] | None = None


class ProductiveFeedbackResponse(BaseModel):
    items: list[ProductiveFeedbackItem]


# ============================================================================
# Roadmap UI Schemas
# ============================================================================

class LessonProgressItem(BaseModel):
    """Individual lesson progress for roadmap UI"""
    lesson_id: UUID
    lesson_number: int
    title: str
    description: Optional[str] = None
    
    # Status
    is_locked: bool
    is_current: bool  # Currently active lesson
    is_completed: bool
    
    # Progress metrics
    best_score: Optional[float] = None
    stars_earned: int = Field(0, ge=0, le=3)
    attempts_count: int = 0
    completion_percentage: float = 0.0
    
    # UI display
    icon_url: Optional[str] = None
    background_color: Optional[str] = "#4CAF50"
    
    model_config = ConfigDict(from_attributes=True)


class UnitProgressRoadmap(BaseModel):
    """Unit progress for roadmap display"""
    unit_id: UUID
    unit_number: int
    reward_gems: int
    reward_claimed: bool
    bonus_gems: int
    bonus_claimed: bool
    title: str
    description: Optional[str] = None
    
    # Progress
    total_lessons: int
    completed_lessons: int
    completion_percentage: float
    is_current: bool  # Currently active unit
    
    # Lessons in this unit
    lessons: List[LessonProgressItem]
    
    # UI
    icon_url: Optional[str] = None
    background_color: Optional[str] = "#2196F3"
    
    model_config = ConfigDict(from_attributes=True)


class CourseRoadmapResponse(BaseModel):
    """Complete course roadmap for UI"""
    course_id: UUID
    course_title: str
    level: str
    
    # Overall progress
    total_units: int
    completed_units: int
    total_lessons: int
    completed_lessons: int
    completion_percentage: float
    
    # User stats
    total_xp_earned: int
    current_streak: int
    
    # Roadmap data
    units: List[UnitProgressRoadmap]
    
    model_config = ConfigDict(from_attributes=True)
