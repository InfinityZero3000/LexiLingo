"""
Course, Unit, and Lesson Models
Extended for Phase 2: Advanced Content Management System
"""

import copy
import re
import uuid
from datetime import datetime, timezone
from sqlalchemy import String, Integer, Boolean, Text, ForeignKey, Index
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates
from typing import TYPE_CHECKING, Any, List

from app.core.blank_contract import blank_problems
from app.core.content_hash import content_hash, exercises_of
from app.core.database import Base
from app.core.db_types import GUID, GUIDArray, TZDateTime, PortableJSON
from app.core.free_form_writing import shape_problems as free_form_shape_problems

if TYPE_CHECKING:
    from app.models.course_category import CourseCategory


def count_exercises(content) -> int:
    exercises = content.get("exercises") if isinstance(content, dict) else None
    return len(exercises) if isinstance(exercises, list) else 0


# Mirrors contracts/content-agent/exercise-types-v1.json. The contract file is
# not in the backend image, and tests/test_content_contract_parity.py asserts
# this stays identical to it.
UI_TYPE_TO_BASE_TYPE: dict[str, str] = {
    "multiple_choice": "multiple_choice",
    "true_or_false": "true_false",
    "fill_in_the_blank": "fill_blank",
    "arrange_the_sentence": "reorder",
    "translation_choice": "translate",
    "dialogue_completion": "fill_blank",
    "collocation_choice": "multiple_choice",
    "dictation": "fill_blank",
    "grammar_correction": "fill_blank",
    "image_based_choice": "multiple_choice",
    "listen_and_choose": "multiple_choice",
    "match_word_to_meaning": "matching",
    "vocabulary_flashcard": "multiple_choice",
    "pronunciation_practice": "translate",
    "reading_comprehension": "multiple_choice",
    "short_writing_answer": "fill_blank",
    "speaking_repeat": "translate",
    "categorization": "matching",
    "cognitive_fluidity": "matching",
}


def base_type_for(ui_type) -> str | None:
    """The `type` an exercise must carry for its `ui_type`.

    A generator that copies ui_type into type ("short_writing_answer") produces
    content the learner endpoint rejects with a 500, so type is derived, never
    trusted.
    """
    return UI_TYPE_TO_BASE_TYPE.get(str(ui_type or ""))


def sync_exercise_types(content: Any) -> Any:
    """Set each exercise's `type` from its `ui_type` in place; writers bypassing `Lesson.content` must call it."""
    # The grader keys off `type`, so a type that disagrees with ui_type is graded by the wrong rule.
    exercises = content.get("exercises") if isinstance(content, dict) else None
    for exercise in exercises if isinstance(exercises, list) else []:
        base_type = base_type_for(exercise.get("ui_type")) if isinstance(exercise, dict) else None
        if base_type:
            exercise["type"] = base_type
    return content


def option_text(option) -> str:
    return option.get("text", "") if isinstance(option, dict) else str(option)


_TILE_PUNCTUATION = ".,?!;:"


def arrange_tiles(sentence) -> list[str]:
    """Word-bank tiles for a reorder sentence — punctuation is not a tile."""
    tiles = (word.strip(_TILE_PUNCTUATION) for word in str(sentence).split())
    return [tile for tile in tiles if tile]


def arrange_bank_matches(options, correct_answer) -> bool:
    """True when `options` is the shuffled word bank of `correct_answer`.

    An arrange exercise never has its answer among the options, so the generic
    "answer must be one of the options" check cannot be used on it.
    """
    bank = [
        tile
        for tile in (
            option_text(option).strip(_TILE_PUNCTUATION) for option in options or []
        )
        if tile
    ]
    if not bank:
        return False
    return sorted(t.lower() for t in bank) == sorted(
        t.lower() for t in arrange_tiles(correct_answer)
    )


# The learner taps exactly one option, so the answer has to be one of them.
_SINGLE_CHOICE_UI_TYPES = {
    "multiple_choice",
    "collocation_choice",
    "translation_choice",
    "listen_and_choose",
    "reading_comprehension",
    "image_based_choice",
    "vocabulary_flashcard",
}
_PAIR_UI_TYPES = {"match_word_to_meaning", "categorization", "cognitive_fluidity"}
_OPTION_PICK_UI_TYPES = _SINGLE_CHOICE_UI_TYPES | {
    "fill_in_the_blank",
    "dialogue_completion",
    "grammar_correction",
}


# Nothing attaches an image to generated content, so such a question cannot be answered.
_PICTURE_REFERENCE = re.compile(
    r"\b(?:look at|see|in|from|describe|shown in) the (?:picture|image|photo)\b", re.I
)


def _same_choice(text: str) -> str:
    # A learner cannot tell "Cat" from "cat." apart, and the grader would accept either.
    return " ".join(text.lower().split()).rstrip(".,!?;:")


def _duplicate_options(options: list[str]) -> list[str]:
    seen: set[str] = set()
    repeated: list[str] = []
    for option in options:
        key = _same_choice(option)
        if not key:
            continue
        if key in seen and option not in repeated:
            repeated.append(option)
        seen.add(key)
    return repeated


def retype_misused_writing(exercise: dict) -> str | None:
    """Move a short_writing_answer that is really another type; None if it is not.

    The writing widget shows a text box only, so a True/False question accepted
    "ok" and a "Which of the following..." question hid its options. Mechanical
    only: a gap or a choice question whose options were lost needs a human.
    """
    if exercise.get("ui_type") != "short_writing_answer":
        return None
    answer = str(exercise.get("correct_answer") or "")
    question = str(exercise.get("question") or "")
    texts = [option_text(o) for o in exercise.get("options") or []]
    if answer.strip().lower() in ("true", "false"):
        exercise.update(ui_type="true_or_false", options=["True", "False"],
                        correct_answer=answer.strip().capitalize())
        reason = "short_writing -> true_or_false"
    elif len([t for t in texts if t]) >= 2 and answer in texts:
        if re.match(r"\s*(?:write|translate)\b", question, re.I):
            # A production task, which every lesson needs: keep it written. The
            # options were hidden anyway and gave the answer away.
            exercise["options"] = []
            return "short_writing options dropped (writing task)"
        ui_type = "fill_in_the_blank" if "{blank}" in question else "multiple_choice"
        exercise["ui_type"] = ui_type
        reason = f"short_writing with options -> {ui_type}"
    else:
        return None
    exercise["type"] = base_type_for(exercise["ui_type"])
    return reason


def exercise_shape_problems(exercise) -> list[str]:
    """Why the app could not render or grade this exercise; [] when it can.

    Every rule here is a shape a learner has already met as an unanswerable
    question — nothing else checks an exercise before someone tries to play it.
    """
    if not isinstance(exercise, dict):
        return ["not an object"]
    ui_type = str(exercise.get("ui_type") or "")
    if base_type_for(ui_type) is None:
        return [f"unknown ui_type {ui_type!r}"]

    problems = []
    question = str(exercise.get("question") or "").strip()
    answer = str(exercise.get("correct_answer") or "").strip()
    options = [option_text(o).strip() for o in exercise.get("options") or []]
    if not question:
        problems.append("question is empty")
    if "{blank}" in answer:
        problems.append("correct_answer holds the {blank}: question and answer are swapped")
    else:
        problems.extend(blank_problems(ui_type, question, answer, options))
    if _PICTURE_REFERENCE.search(question) and not exercise.get("image_url"):
        problems.append("refers to a picture the exercise does not have")
    if ui_type == "short_writing_answer":
        # A translation prompt has one meaning to grade against; without an
        # English model answer anything typed would pass.
        problems.extend(free_form_shape_problems(question, answer))
        if len([o for o in options if o]) >= 2 and answer in options:
            # The writing widget shows a text box and hides the options.
            problems.append("has options to choose from: use multiple_choice")
    if ui_type in {"speaking_repeat", "pronunciation_practice"} and len(
        [o for o in options if o]
    ) >= 2 and answer in options:
        # The speaking widget shows only the sentence to say, so the question and
        # the other options are never on screen.
        problems.append("has options to choose from: use multiple_choice")
    if not answer and ui_type != "short_writing_answer":
        problems.append("correct_answer is empty")
        return problems

    if ui_type in _SINGLE_CHOICE_UI_TYPES:
        if len([o for o in options if o]) < 2:
            problems.append("needs at least 2 options")
        elif answer not in options:
            problems.append("correct_answer is not one of the options")
        if ui_type == "image_based_choice" and not exercise.get("image_url"):
            problems.append("image_based_choice needs image_url")
    elif ui_type == "true_or_false":
        if answer.lower() not in ("true", "false"):
            problems.append("correct_answer must be True or False")
    elif ui_type in _PAIR_UI_TYPES:
        half = len(options) // 2
        pairs = [p.split(":", 1) for p in answer.split(",")]
        if len(options) < 4 or len(options) % 2:
            problems.append("options must be every key then every value (2+ pairs)")
        elif len(pairs) != half or any(len(p) != 2 for p in pairs):
            problems.append(
                f'correct_answer must be {half} "key:value" pairs joined by ", "'
            )
        else:
            left, right = set(options[:half]), set(options[half:])
            if {k.strip() for k, _ in pairs} != left or any(
                v.strip() not in right for _, v in pairs
            ):
                problems.append("correct_answer pairs do not match the options")
    elif ui_type == "arrange_the_sentence":
        if not arrange_bank_matches(exercise.get("options"), answer):
            problems.append("options must be exactly the words of correct_answer")
    elif ui_type == "dialogue_completion" and "{blank}" not in question and not options:
        problems.append("needs a {blank} in the dialogue or options to choose from")
    elif options and ui_type in {"fill_in_the_blank", "dialogue_completion", "grammar_correction"}:
        if answer not in options:
            problems.append("correct_answer is not one of the options")
    if ui_type in _OPTION_PICK_UI_TYPES:
        repeated = _duplicate_options(options)
        if repeated:
            problems.append(
                "options repeat after ignoring case and punctuation, so the "
                f"answer is ambiguous: {', '.join(repr(o) for o in repeated)}"
            )
    return problems


def repaired_shape_problems(exercise) -> list[str]:
    """`exercise_shape_problems` after the repair every writer applies first."""
    if not isinstance(exercise, dict):
        return exercise_shape_problems(exercise)
    candidate = copy.deepcopy(exercise)
    retype_misused_writing(candidate)
    return exercise_shape_problems(candidate)


class Course(Base):
    """
    Course model with hierarchical content structure.
    Phase 2: Added tags, total_xp, estimated_duration, content_version.
    """
    
    __tablename__ = "courses"
    
    id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        primary_key=True,
        default=uuid.uuid4
    )
    
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=True)
    language: Mapped[str] = mapped_column(String(10), nullable=False)  # en, vi
    level: Mapped[str] = mapped_column(String(20), nullable=False, index=True)  # A1, A2, B1, B2, C1, C2
    
    # Category relationship
    category_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("course_categories.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )
    
    # Which of the six CEFR skills this course mainly exercises, used to
    # credit the right UserSkillScore on completion. NULL means "not
    # labelled yet" and falls back to guessing from tags — see
    # ProficiencyService.resolve_lesson_skill.
    skill: Mapped[str] = mapped_column(String(20), nullable=True)

    # Phase 2: Enhanced metadata
    tags: Mapped[dict] = mapped_column(PortableJSON, nullable=True)  # ["grammar", "vocabulary", "business"]
    total_xp: Mapped[int] = mapped_column(Integer, default=0)
    estimated_duration: Mapped[int] = mapped_column(Integer, default=0)  # minutes
    content_version: Mapped[int] = mapped_column(Integer, default=1)  # For cache invalidation
    
    total_lessons: Mapped[int] = mapped_column(Integer, default=0)
    thumbnail_url: Mapped[str] = mapped_column(String(500), nullable=True)
    
    is_published: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    
    created_at: Mapped[datetime] = mapped_column(TZDateTime, default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(
        TZDateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc)
    )
    
    # Relationships
    category: Mapped["CourseCategory"] = relationship("CourseCategory", foreign_keys=[category_id])
    units: Mapped[List["Unit"]] = relationship("Unit", back_populates="course", cascade="all, delete-orphan")
    
    def __repr__(self) -> str:
        return f"<Course {self.title}>"


class Unit(Base):
    """
    Unit model - Groups of lessons within a course.
    Phase 2: New hierarchical layer between Course and Lesson.
    """
    
    __tablename__ = "units"
    
    id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        primary_key=True,
        default=uuid.uuid4
    )
    
    course_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("courses.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=True)
    order_index: Mapped[int] = mapped_column(Integer, nullable=False)
    
    # UI customization
    background_color: Mapped[str] = mapped_column(String(20), nullable=True)  # Hex color
    icon_url: Mapped[str] = mapped_column(String(500), nullable=True)
    
    total_lessons: Mapped[int] = mapped_column(Integer, default=0)
    
    created_at: Mapped[datetime] = mapped_column(TZDateTime, default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(
        TZDateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc)
    )
    
    # Relationships
    course: Mapped["Course"] = relationship("Course", back_populates="units")
    lessons: Mapped[List["Lesson"]] = relationship("Lesson", back_populates="unit", cascade="all, delete-orphan")
    
    def __repr__(self) -> str:
        return f"<Unit {self.title}>"


class Lesson(Base):
    """
    Lesson model - smallest learning unit.
    Phase 2: Added content_data (JSONB), unlock_threshold, prerequisites, total_exercises.
    """
    
    __tablename__ = "lessons"
    
    id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        primary_key=True,
        default=uuid.uuid4
    )
    
    course_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("courses.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    
    unit_id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        ForeignKey("units.id", ondelete="CASCADE"),
        nullable=True,
        index=True
    )
    
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=True)
    order_index: Mapped[int] = mapped_column(Integer, nullable=False)

    # Can-do statement (CEFR action-oriented / TBLT mission outcome), e.g.
    # "You can order food at a restaurant over the phone."
    outcome: Mapped[str] = mapped_column(Text, nullable=True)

    # Phase 2: Prerequisites and pass requirements
    prerequisites: Mapped[list] = mapped_column(GUIDArray(), nullable=True, default=[])
    pass_threshold: Mapped[int] = mapped_column(Integer, default=80)  # Minimum score to pass (%)
    
    # Lesson content stored as JSON
    content: Mapped[dict] = mapped_column(PortableJSON, nullable=True)
    content_version: Mapped[int] = mapped_column(Integer, default=1)  # For cache/offline invalidation
    
    estimated_minutes: Mapped[int] = mapped_column(Integer, default=10)
    xp_reward: Mapped[int] = mapped_column(Integer, default=10)
    total_exercises: Mapped[int] = mapped_column(Integer, default=0)
    
    lesson_type: Mapped[str] = mapped_column(String(50), default="lesson")  # lesson, practice, review, test

    # Overrides Course.skill for a single lesson (a listening lesson inside a
    # grammar course). NULL = inherit from the course.
    skill: Mapped[str] = mapped_column(String(20), nullable=True)

    # needs_review | approved | legacy. Approval is bound to `reviewed_content_hash`
    # (sha256 of the exercises), so any later change to them stops it counting.
    review_status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="needs_review", server_default="needs_review"
    )
    reviewed_by: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[datetime] = mapped_column(TZDateTime, nullable=True)
    reviewed_content_hash: Mapped[str] = mapped_column(String(64), nullable=True)

    created_at: Mapped[datetime] = mapped_column(TZDateTime, default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(
        TZDateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc)
    )
    
    # Relationships
    unit: Mapped["Unit"] = relationship("Unit", back_populates="lessons")

    @property
    def exercise_count(self) -> int:
        """Playable exercises in content — the single source of truth for
        "is this lesson learnable?"."""
        return count_exercises(self.content)

    @validates("content")
    def _sync_total_exercises(self, _key: str, content):
        """Keep the denormalized counter true no matter who writes content
        (admin routes, CRUD, content agent, seeds, scripts) — it used to be
        set by hand in some paths and left at 0 in others."""
        self.total_exercises = count_exercises(content)
        content = sync_exercise_types(content)
        # Whoever writes the exercises, an approval (or the legacy mark) no longer
        # describes what learners will get; a first write has nothing to reset.
        previous = self.__dict__.get("content")
        if (
            exercises_of(previous)
            and self.__dict__.get("review_status") in ("approved", "legacy")
            and content_hash(previous) != content_hash(content)
        ):
            self.review_status = "needs_review"
            self.reviewed_by = None
            self.reviewed_at = None
            self.reviewed_content_hash = None
        return content

    def __repr__(self) -> str:
        return f"<Lesson {self.title}>"


class CoursePublishRecord(Base):
    """Append-only evidence of one draft -> published transition."""

    __tablename__ = "course_publish_records"

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=uuid.uuid4)
    course_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("courses.id", ondelete="CASCADE"), nullable=False, index=True
    )
    published_by: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    published_at: Mapped[datetime] = mapped_column(
        TZDateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )
    gate_report: Mapped[dict] = mapped_column(PortableJSON, nullable=False)
    overrides: Mapped[list] = mapped_column(PortableJSON, nullable=False, default=list)
    lesson_hashes: Mapped[dict] = mapped_column(PortableJSON, nullable=False, default=dict)


class LessonGenerationDraft(Base):
    """Server-held evidence for an AI draft the admin has not saved yet.

    The draft route returns only `draft_id`; saving the same exercises with that id
    is the one way a client gets AI provenance onto a lesson.
    """

    __tablename__ = "lesson_generation_drafts"

    id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True, default=uuid.uuid4)
    lesson_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("lessons.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_by: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        TZDateTime, default=lambda: datetime.now(timezone.utc), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(TZDateTime, nullable=False, index=True)
    exercises_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    exercise_hashes: Mapped[list] = mapped_column(PortableJSON, nullable=False, default=list)
    provenance: Mapped[dict] = mapped_column(PortableJSON, nullable=False)


class MediaResource(Base):
    """
    Centralized media resource management.
    Phase 2: Avoid duplicate URLs across tables.
    """
    
    __tablename__ = "media_resources"
    
    id: Mapped[uuid.UUID] = mapped_column(
        GUID(),
        primary_key=True,
        default=uuid.uuid4
    )
    
    resource_type: Mapped[str] = mapped_column(String(20), nullable=False)  # image, audio, video
    url: Mapped[str] = mapped_column(String(500), nullable=False, unique=True, index=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    
    # Optional metadata
    duration: Mapped[int] = mapped_column(Integer, nullable=True)  # seconds (for audio/video)
    size: Mapped[int] = mapped_column(Integer, nullable=True)  # bytes
    mime_type: Mapped[str] = mapped_column(String(100), nullable=True)
    
    # Usage tracking
    reference_count: Mapped[int] = mapped_column(Integer, default=0)
    
    created_at: Mapped[datetime] = mapped_column(TZDateTime, default=lambda: datetime.now(timezone.utc))
    
    def __repr__(self) -> str:
        return f"<MediaResource {self.filename}>"


# Create composite indexes for efficient queries
Index('idx_course_level_published', Course.level, Course.is_published)
Index('idx_course_published_lang_level', Course.is_published, Course.language, Course.level)
Index('idx_course_published_created_at', Course.is_published, Course.created_at)
Index('idx_unit_course_order', Unit.course_id, Unit.order_index)
Index('idx_lesson_unit_order', Lesson.unit_id, Lesson.order_index)
Index('idx_lesson_course_order', Lesson.course_id, Lesson.order_index)
