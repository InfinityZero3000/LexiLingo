"""Sequential lesson unlock: a lesson opens once the one before it in the course is passed."""
from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence

from sqlalchemy import Row, Select, String, case, func, literal, select
from sqlalchemy.sql.selectable import ScalarSelect
from sqlalchemy.ext.asyncio import AsyncSession

from app.crud.course import LessonCRUD
from app.models.course import Lesson, Unit

LOCKED_DETAIL = "Lesson is locked: complete the previous lesson first"


def playable_condition(db: AsyncSession):
    """Match count_exercises without transferring lesson content to the caller."""
    if db.get_bind().dialect.name == "postgresql":
        exercises = Lesson.content.op("->")(literal("exercises", type_=String()))
        return case(
            (func.jsonb_typeof(exercises) == "array", func.jsonb_array_length(exercises) > 0),
            else_=False,
        )
    return func.json_array_length(Lesson.content, "$.exercises") > 0


def _playable_in_learning_order(db: AsyncSession, *entities: object) -> Select:
    return (
        select(*entities)
        .join(Unit, Unit.id == Lesson.unit_id)
        .where(playable_condition(db))
        .order_by(Unit.order_index, Unit.id, Lesson.order_index, Lesson.id)
    )


async def playable_lessons(
    db: AsyncSession, course_ids: Sequence[uuid.UUID]
) -> list[Row]:
    """Playable lessons in learning order: every column but `content`, plus `.Unit`."""
    # Rows, not entities: reading `content` fails instead of lazy loading.
    columns = [
        getattr(Lesson, attr.key) for attr in Lesson.__mapper__.column_attrs if attr.key != "content"
    ]
    statement = _playable_in_learning_order(db, *columns, Unit).where(Unit.course_id.in_(course_ids))
    return list((await db.execute(statement)).all())


async def playable_lesson_ids(
    db: AsyncSession, course_id: uuid.UUID | str | ScalarSelect[uuid.UUID]
) -> list[uuid.UUID]:
    """Project playable lesson IDs in course learning order."""
    statement = _playable_in_learning_order(db, Lesson.id).where(Unit.course_id == course_id)
    return list((await db.execute(statement)).scalars().all())


async def playable_outline(db: AsyncSession, course_id: uuid.UUID) -> list[Row]:
    """Playable lessons of one course in learning order: `id` and `prerequisites` only."""
    statement = _playable_in_learning_order(db, Lesson.id, Lesson.prerequisites).where(
        Unit.course_id == course_id
    )
    return list((await db.execute(statement)).all())


def first_open_lesson_id(
    ordered: Sequence[Lesson | Row], passed_ids: set[uuid.UUID], *, allow_replay: bool = False
) -> uuid.UUID | None:
    """The first lesson not yet passed that the learner may open; with `allow_replay`, a
    finished course gives its first openable lesson."""
    locked = sequence_locked_ids(ordered, passed_ids)
    openable = [lesson.id for lesson in ordered if lesson.id not in locked]
    fresh = next((lesson_id for lesson_id in openable if lesson_id not in passed_ids), None)
    if fresh is not None or not allow_replay:
        return fresh
    return openable[0] if openable else None


def completion_ids(lessons: Iterable[Lesson | Row]) -> list[uuid.UUID]:
    """Include explicit prerequisites, even when they belong to another unit/course."""
    return list({key for lesson in lessons for key in (lesson.id, *(lesson.prerequisites or []))})


def sequence_locked_ids(
    ordered: Sequence[Lesson | Row], passed_ids: set[uuid.UUID]
) -> set[uuid.UUID]:
    """Require explicit prerequisites as well as the previous playable lesson."""
    locked: set[uuid.UUID] = set()
    for index, lesson in enumerate(ordered):
        missing = set(getattr(lesson, "prerequisites", None) or ()) - passed_ids
        if missing or (index and lesson.id not in passed_ids and ordered[index - 1].id not in passed_ids):
            locked.add(lesson.id)
    return locked


async def is_lesson_locked(
    db: AsyncSession, user_id: uuid.UUID, lesson: Lesson
) -> bool:
    """Whether the learner may not open this lesson yet."""
    unit = await db.get(Unit, lesson.unit_id)
    if unit is None:
        required = lesson.prerequisites or []
        passed = await LessonCRUD.get_completed_lesson_ids(db, user_id, required)
        return not set(required).issubset(passed)
    ordered: list[Lesson | Row] = await playable_lessons(db, [unit.course_id])
    if lesson.id not in {row.id for row in ordered}:
        ordered = [lesson]
    passed = await LessonCRUD.get_completed_lesson_ids(db, user_id, completion_ids(ordered))
    return lesson.id in sequence_locked_ids(ordered, passed)


async def next_playable_lesson_id(
    db: AsyncSession,
    lesson: Lesson,
    user_id: uuid.UUID | None = None,
    ids: list[uuid.UUID] | None = None,
) -> uuid.UUID | None:
    """The playable lesson after this one, across units; `ids` reuses its course's read."""
    if ids is None or lesson.id not in ids:
        course_id = select(Unit.course_id).where(Unit.id == lesson.unit_id).scalar_subquery()
        ids = await playable_lesson_ids(db, course_id)
    if lesson.id not in ids:
        return None
    position = ids.index(lesson.id) + 1
    if position >= len(ids):
        return None
    if user_id is not None:
        required = await db.scalar(select(Lesson.prerequisites).where(Lesson.id == ids[position]))
        if required:
            passed = await LessonCRUD.get_completed_lesson_ids(db, user_id, required)
            if not set(required).issubset(passed):
                return None
    return ids[position]
