"""
Schemas for Grammar, Question Bank, and Test Exams.
"""

import json
from datetime import datetime
from typing import Any
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.blank_contract import question_bank_problems

from app.schemas.validators import cefr_field, not_null


def _coerce_json_list(value: Any) -> list[Any] | None:
    if value is None:
        return None
    if isinstance(value, list):
        return value
    if isinstance(value, tuple | set):
        return list(value)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            return [text]
        return _coerce_json_list(parsed)
    return [value]


def _coerce_tags(value: Any) -> list[str] | None:
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            return [tag.strip() for tag in text.split(",") if tag.strip()]
        return _coerce_tags(parsed)
    if isinstance(value, dict):
        tags: list[str] = []
        for key, item in value.items():
            if item is None or item is False:
                continue
            if item is True:
                tags.append(str(key))
            elif isinstance(item, list):
                tags.extend(str(tag) for tag in item if tag is not None)
            else:
                tags.append(str(item))
        return tags
    if isinstance(value, list | tuple | set):
        return [str(item) for item in value if item is not None]
    return [str(value)]


# ------------------- Grammar -------------------

class GrammarBase(BaseModel):
    title: str = Field(..., min_length=1, max_length=255)
    level: str = Field(default="A1")
    topic: str | None = None
    summary: str | None = None
    summary_vi: str | None = None
    content: str
    examples: list[Any] | None = None
    tags: list[str] | None = None
    is_active: bool = True
    is_published: bool = False

    @field_validator("examples", mode="before")
    @classmethod
    def coerce_examples(cls, value: Any) -> list[Any] | None:
        return _coerce_json_list(value)

    @field_validator("tags", mode="before")
    @classmethod
    def coerce_tags(cls, value: Any) -> list[str] | None:
        return _coerce_tags(value)


class GrammarCreate(GrammarBase):
    _level = cefr_field("level")


class GrammarUpdate(BaseModel):
    _required = not_null("title", "level", "content", "is_active", "is_published")
    _level = cefr_field("level")

    title: str | None = None
    level: str | None = None
    topic: str | None = None
    summary: str | None = None
    summary_vi: str | None = None
    content: str | None = None
    examples: list[Any] | None = None
    tags: list[str] | None = None
    is_active: bool | None = None
    is_published: bool | None = None


class GrammarResponse(GrammarBase):
    id: UUID
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class GrammarLessonCard(BaseModel):
    """A grammar lesson in the learner's list."""

    id: UUID
    title: str
    level: str
    topic: str | None = None
    summary: str | None = None

    model_config = ConfigDict(from_attributes=True)


class GrammarLesson(GrammarLessonCard):
    summary_vi: str | None = None
    content: str
    examples: list[str] = Field(default_factory=list)

    @field_validator("examples", mode="before")
    @classmethod
    def as_text(cls, value: Any) -> list[str]:
        return [str(example) for example in value or [] if str(example).strip()]


class GrammarLessonList(BaseModel):
    items: list[GrammarLessonCard]
    total: int
    levels: list[str]


# ------------------- Question Bank -------------------

class QuestionBase(BaseModel):
    prompt: str
    question_type: str = "mcq"
    options: list[Any] | None = None
    answer: Any | None = None
    explanation: str | None = None
    difficulty_level: str = "A1"
    tags: list[str] | None = None
    grammar_id: UUID | None = None
    is_active: bool = True

    @field_validator("options", mode="before")
    @classmethod
    def coerce_options(cls, value: Any) -> list[Any] | None:
        return _coerce_json_list(value)

    @field_validator("tags", mode="before")
    @classmethod
    def coerce_tags(cls, value: Any) -> list[str] | None:
        return _coerce_tags(value)


class QuestionCreate(QuestionBase):
    _level = cefr_field("difficulty_level")

    @model_validator(mode="after")
    def answer_fits_prompt(self) -> "QuestionCreate":
        problems = question_bank_problems(
            self.prompt, self.question_type, self.options, self.answer
        )
        if problems:
            raise ValueError("; ".join(problems))
        return self


class QuestionUpdate(BaseModel):
    _required = not_null("prompt", "question_type", "difficulty_level", "is_active")
    _level = cefr_field("difficulty_level")

    prompt: str | None = None
    question_type: str | None = None
    options: list[Any] | None = None
    answer: Any | None = None
    explanation: str | None = None
    difficulty_level: str | None = None
    tags: list[str] | None = None
    grammar_id: UUID | None = None
    is_active: bool | None = None


class QuestionResponse(QuestionBase):
    id: UUID
    # Server-owned: set by the question generator and the review route, never by a client.
    review_state: str | None = None
    provenance: dict[str, Any] | None = None
    created_at: datetime
    updated_at: datetime

    # The hash an approval must name, so a reviewer approves the text they read.
    content_hash: str | None = None

    model_config = ConfigDict(from_attributes=True)

    @model_validator(mode="before")
    @classmethod
    def stamp_content_hash(cls, value: Any) -> Any:
        from app.services.question_review import question_hash

        if isinstance(value, dict):
            return {**value, "content_hash": question_hash(value)}
        return {
            **{key: getattr(value, key, None) for key in cls.model_fields if key != "content_hash"},
            "content_hash": question_hash(value),
        }


# ------------------- Test Exams -------------------

class TestExamBase(BaseModel):
    title: str
    description: str | None = None
    level: str = "A1"
    duration_minutes: int = 20
    passing_score: int = 70
    question_ids: list[UUID] | None = None
    is_published: bool = False

    @field_validator("question_ids", mode="before")
    @classmethod
    def coerce_question_ids(cls, value: Any) -> list[Any] | None:
        return _coerce_json_list(value)


class TestExamCreate(TestExamBase):
    duration_minutes: int = Field(20, ge=1, le=600)
    passing_score: int = Field(70, ge=0, le=100)

    _level = cefr_field("level")


class TestExamUpdate(BaseModel):
    _required = not_null("title", "level", "duration_minutes", "passing_score", "is_published")
    _level = cefr_field("level")

    title: str | None = None
    description: str | None = None
    level: str | None = None
    duration_minutes: int | None = Field(None, ge=1, le=600)
    passing_score: int | None = Field(None, ge=0, le=100)
    question_ids: list[UUID] | None = None
    is_published: bool | None = None


class TestExamResponse(TestExamBase):
    id: UUID
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
