"""
Course Schemas

Request and response schemas for Course-related endpoints.
Follows the envelope pattern defined in APP_DEVELOPMENT_PLAN.md.
"""

from typing import Any, Dict, List, Literal, Optional
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator
import uuid

from app.core.content_hash import content_hash
from app.schemas.proficiency import SkillType
from app.schemas.validators import HEX_COLOR_PATTERN, not_null


def _validate_skill(v):
    """Shared validator body: accept any SkillType value, or None."""
    if v is None:
        return v
    allowed = [skill.value for skill in SkillType]
    if v not in allowed:
        raise ValueError(f'Skill must be one of {allowed}')
    return v


# =====================
# Course Schemas
# =====================

class CourseBase(BaseModel):
    """Base course schema with common fields."""
    title: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = None
    language: str = Field(..., min_length=2, max_length=10)
    level: str = Field(..., description="CEFR level: A1, A2, B1, B2, C1, C2")
    skill: Optional[str] = Field(
        None,
        description="Primary CEFR skill this course exercises; null falls back to guessing from tags",
    )
    tags: Optional[List[str]] = Field(default_factory=list)
    thumbnail_url: Optional[str] = Field(None, max_length=500)
    category_id: Optional[uuid.UUID] = Field(None, description="Course category; null leaves it uncategorised")

    @field_validator("level")
    @classmethod
    def validate_level(cls, v):
        allowed_levels = ['A1', 'A2', 'B1', 'B2', 'C1', 'C2']
        if v not in allowed_levels:
            raise ValueError(f'Level must be one of {allowed_levels}')
        return v

    @field_validator("skill")
    @classmethod
    def validate_skill(cls, v):
        return _validate_skill(v)


class CourseCreate(CourseBase):
    """Schema for creating a new course (admin only)."""
    is_published: bool = False


class CourseUpdate(BaseModel):
    _required = not_null("title", "language", "level", "is_published")

    """Schema for updating a course (admin only)."""
    title: Optional[str] = Field(None, min_length=1, max_length=255)
    description: Optional[str] = None
    language: Optional[str] = Field(None, min_length=2, max_length=10)
    level: Optional[str] = None
    skill: Optional[str] = None
    tags: Optional[List[str]] = None
    thumbnail_url: Optional[str] = Field(None, max_length=500)
    category_id: Optional[uuid.UUID] = None
    is_published: Optional[bool] = None

    @field_validator("level")
    @classmethod
    def validate_level(cls, v):
        if v is not None:
            allowed_levels = ['A1', 'A2', 'B1', 'B2', 'C1', 'C2']
            if v not in allowed_levels:
                raise ValueError(f'Level must be one of {allowed_levels}')
        return v

    @field_validator("skill")
    @classmethod
    def validate_skill(cls, v):
        return _validate_skill(v)



class CoursePublishUpdate(CourseUpdate):
    """PUT body of /admin/courses/{id}: the update, plus reasons for overridable gate checks."""

    overrides: Optional[Dict[str, str]] = None

class CourseResponse(CourseBase):
    """Schema for course response."""
    id: uuid.UUID
    total_xp: int = 0
    estimated_duration: int = 0  # minutes
    total_lessons: int = 0
    is_published: bool
    created_at: datetime
    updated_at: datetime
    
    # Additional fields for enrolled users
    is_enrolled: Optional[bool] = None
    user_progress: Optional[float] = None  # 0-100%
    
    @field_validator("tags", mode="before")
    @classmethod
    def parse_tags(cls, v):
        """Handle tags as dict with 'categories' key or as list."""
        if v is None:
            return []
        if isinstance(v, dict):
            if 'categories' in v:
                return v['categories'] if isinstance(v['categories'], list) else []
            result = []
            for val in v.values():
                if isinstance(val, list):
                    result.extend(val)
            return result
        if isinstance(v, list):
            return v
        return []
    
    model_config = ConfigDict(from_attributes=True)


class CourseListItem(BaseModel):
    """Lightweight course schema for list views."""
    id: uuid.UUID
    title: str
    description: Optional[str] = None
    language: str
    level: str
    category_id: Optional[uuid.UUID] = None
    tags: Optional[List[str]] = Field(default_factory=list)
    thumbnail_url: Optional[str] = None
    total_lessons: int = 0
    total_xp: int = 0
    estimated_duration: int = 0
    is_enrolled: Optional[bool] = None
    user_progress: Optional[float] = None  # 0-100%
    
    @field_validator("tags", mode="before")
    @classmethod
    def parse_tags(cls, v):
        """Handle tags as dict with 'categories' key or as list."""
        if v is None:
            return []
        if isinstance(v, dict):
            # Extract 'categories' or combine all values
            if 'categories' in v:
                return v['categories'] if isinstance(v['categories'], list) else []
            # Flatten all list values from the dict
            result = []
            for val in v.values():
                if isinstance(val, list):
                    result.extend(val)
            return result
        if isinstance(v, list):
            return v
        return []
    
    model_config = ConfigDict(from_attributes=True)


# =====================
# Unit Schemas
# =====================

class UnitBase(BaseModel):
    """Base unit schema."""
    title: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = None
    order_index: int = Field(..., ge=0)
    background_color: Optional[str] = Field(None, max_length=20, pattern=HEX_COLOR_PATTERN)
    icon_url: Optional[str] = Field(None, max_length=500)


class UnitCreate(UnitBase):
    """Schema for creating a new unit (admin only)."""
    course_id: uuid.UUID


class UnitUpdate(BaseModel):
    _required = not_null("title", "order_index")

    """Schema for updating a unit (admin only)."""
    title: Optional[str] = Field(None, min_length=1, max_length=255)
    description: Optional[str] = None
    order_index: Optional[int] = Field(None, ge=0)
    background_color: Optional[str] = Field(None, max_length=20, pattern=HEX_COLOR_PATTERN)
    icon_url: Optional[str] = Field(None, max_length=500)


class UnitResponse(UnitBase):
    """Schema for unit response."""
    # Stored rows must still load, whatever an older writer saved.
    background_color: Optional[str] = None
    id: uuid.UUID
    course_id: uuid.UUID
    total_lessons: int = 0
    created_at: datetime
    updated_at: datetime
    
    model_config = ConfigDict(from_attributes=True)


# =====================
# Lesson Schemas
# =====================

class LessonBase(BaseModel):
    """Base lesson schema."""
    title: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = None
    outcome: Optional[str] = Field(
        None, description="Can-do statement: what the learner will be able to do after this lesson/mission"
    )
    order_index: int = Field(..., ge=0)
    lesson_type: str = Field(..., description="lesson, practice, review, test, vocabulary, grammar")
    skill: Optional[str] = Field(
        None,
        description="Overrides the course's skill for this lesson; null inherits it",
    )
    xp_reward: int = Field(default=10, ge=0)
    pass_threshold: int = Field(default=80, ge=0, le=100)
    estimated_minutes: int = Field(default=10, ge=0)

    @field_validator("lesson_type")
    @classmethod
    def validate_lesson_type(cls, v):
        allowed_types = ['lesson', 'practice', 'review', 'test', 'vocabulary', 'grammar']
        if v not in allowed_types:
            raise ValueError(f'Lesson type must be one of {allowed_types}')
        return v

    @field_validator("skill")
    @classmethod
    def validate_skill(cls, v):
        return _validate_skill(v)


class LessonCreate(LessonBase):
    """Schema for creating a new lesson (admin only)."""
    unit_id: uuid.UUID
    prerequisites: Optional[List[uuid.UUID]] = Field(default_factory=list)


class LessonUpdate(BaseModel):
    _required = not_null("title", "order_index", "lesson_type", "xp_reward", "pass_threshold")

    """Schema for updating a lesson (admin only)."""
    title: Optional[str] = Field(None, min_length=1, max_length=255)
    description: Optional[str] = None
    outcome: Optional[str] = None
    order_index: Optional[int] = Field(None, ge=0)
    lesson_type: Optional[str] = None
    skill: Optional[str] = None
    xp_reward: Optional[int] = Field(None, ge=0)
    pass_threshold: Optional[int] = Field(None, ge=0, le=100)
    prerequisites: Optional[List[uuid.UUID]] = None
    estimated_minutes: Optional[int] = Field(None, ge=0)
    content: Optional[dict[str, Any]] = None

    @field_validator("content")
    @classmethod
    def validate_content(cls, v):
        if v is not None and "exercises" in v and not isinstance(v["exercises"], list):
            raise ValueError("content.exercises must be a list")
        return v

    @field_validator("lesson_type")
    @classmethod
    def validate_lesson_type(cls, v):
        if v is not None:
            allowed_types = ['lesson', 'practice', 'review', 'test', 'vocabulary', 'grammar']
            if v not in allowed_types:
                raise ValueError(f'Lesson type must be one of {allowed_types}')
        return v

    @field_validator("skill")
    @classmethod
    def validate_skill(cls, v):
        return _validate_skill(v)


class LessonSave(LessonUpdate):
    """PUT body of the admin lesson editor: the update, plus the id of the AI draft it saves."""

    draft_id: Optional[uuid.UUID] = None
    # `content_hash` of the content the editor started from; omitted by older clients.
    expected_content_hash: Optional[str] = Field(None, max_length=64)


class LessonResponse(LessonBase):
    """Schema for lesson response."""
    id: uuid.UUID
    unit_id: uuid.UUID
    prerequisites: List[uuid.UUID] = Field(default_factory=list)
    total_exercises: int = 0
    exercise_count: int = 0  # authored exercises in content (source of truth)
    is_locked: Optional[bool] = None
    is_completed: Optional[bool] = None
    best_score: Optional[int] = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class LessonDetailResponse(LessonResponse):
    """Lesson response including full content/exercises (admin only)."""
    estimated_minutes: int = 10
    content: Optional[Any] = None
    review_status: str = "needs_review"
    reviewed_by: Optional[uuid.UUID] = None
    reviewed_at: Optional[datetime] = None
    reviewed_content_hash: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)

    @computed_field
    @property
    def content_hash(self) -> str:
        """Send back as `expected_content_hash`; covers only what a learner can see."""
        return content_hash(self.content)


# =====================
# Course Detail with Units/Lessons
# =====================

class LessonInUnit(BaseModel):
    """Lesson info within a unit."""
    id: uuid.UUID
    title: str
    order_index: int
    lesson_type: str
    xp_reward: int
    is_locked: Optional[bool] = None
    is_completed: Optional[bool] = None
    
    model_config = ConfigDict(from_attributes=True)


class UnitWithLessons(BaseModel):
    """Unit with its lessons."""
    id: uuid.UUID
    title: str
    description: Optional[str] = None
    order_index: int
    background_color: Optional[str] = None
    icon_url: Optional[str] = None
    lessons: List[LessonInUnit] = Field(default_factory=list)
    
    model_config = ConfigDict(from_attributes=True)


class CourseDetailResponse(CourseResponse):
    """Detailed course response with units and lessons."""
    units: List[UnitWithLessons] = Field(default_factory=list)


# =====================
# Enrollment Schemas
# =====================

class EnrollmentResponse(BaseModel):
    """Schema for enrollment confirmation."""
    course_id: uuid.UUID
    user_id: uuid.UUID
    enrolled_at: datetime
    message: str = "Successfully enrolled in course"
    
    model_config = ConfigDict(from_attributes=True)


class CourseWithLessons(CourseResponse):
    """Schema for course with lessons."""
    lessons: List[LessonResponse] = Field(default_factory=list)


# =====================
# Lesson Content Schemas (for learning session)
# =====================

class ExerciseOption(BaseModel):
    """Option for multiple choice exercises."""
    id: str
    text: str


class Exercise(BaseModel):
    """Exercise within a lesson."""
    id: str
    type: str = Field(..., description="multiple_choice, true_false, fill_blank, translate, matching, reorder")
    ui_type: Optional[str] = None
    phase: Optional[Literal["pre_task", "task_cycle", "language_focus"]] = None
    question: str
    options: Optional[List[ExerciseOption]] = None
    # Empty in what a learner is sent before answering; see _public_exercise.
    correct_answer: str = ""
    explanation: Optional[str] = None
    hint: Optional[str] = None
    # "eliminate" | "text" | None: whether the hint button is offered here.
    hint_kind: Optional[str] = None
    audio_url: Optional[str] = None
    image_url: Optional[str] = None
    difficulty: int = Field(default=1, ge=1, le=5)
    points: int = Field(default=10, ge=0)
    
    @field_validator("type")
    @classmethod
    def validate_type(cls, v):
        allowed = ['multiple_choice', 'true_false', 'fill_blank', 'translate', 'matching', 'reorder']
        if v not in allowed:
            raise ValueError(f'Exercise type must be one of {allowed}')
        return v


class LessonContentResponse(BaseModel):
    """Lesson content with exercises for learning session."""
    id: uuid.UUID
    title: str
    description: Optional[str] = None
    outcome: Optional[str] = None
    lesson_type: str
    order_index: int
    xp_reward: int
    pass_threshold: int
    estimated_minutes: int
    total_exercises: int
    exercises: List[Exercise] = Field(default_factory=list)
    
    model_config = ConfigDict(from_attributes=True)
