"""Sequential lesson unlock: a lesson opens once the one before it in the course is passed."""
from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.crud.course import LessonCRUD
from app.models.course import Lesson, Unit

LOCKED_DETAIL = "Lesson is locked: complete the previous lesson first"


def playable_in_order(units: Iterable[Unit]) -> list[Lesson]:
    """Playable lessons of a course, unit by unit, in learning order."""
    ordered: list[Lesson] = []
    for unit in sorted(units, key=lambda u: u.order_index):
        ordered.extend(
            sorted(
                (row for row in unit.lessons if row.exercise_count > 0),
                key=lambda row: row.order_index,
            )
        )
    return ordered


def completion_ids(lessons: Iterable[Lesson]) -> list[uuid.UUID]:
    """Include explicit prerequisites, even when they belong to another unit/course."""
    return list({key for lesson in lessons for key in (lesson.id, *(lesson.prerequisites or []))})


def sequence_locked_ids(
    ordered: Sequence[Lesson], passed_ids: set[uuid.UUID]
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
    rows = await db.execute(
        select(Unit)
        .options(selectinload(Unit.lessons))
        .where(Unit.course_id == unit.course_id)
    )
    ordered = playable_in_order(rows.scalars().all())
    if lesson.id not in {row.id for row in ordered}:
        ordered = [lesson]
    passed = await LessonCRUD.get_completed_lesson_ids(db, user_id, completion_ids(ordered))
    return lesson.id in sequence_locked_ids(ordered, passed)


async def next_playable_lesson_id(
    db: AsyncSession, lesson: Lesson, user_id: uuid.UUID | None = None
) -> uuid.UUID | None:
    """The playable lesson after this one, across units."""
    unit = await db.get(Unit, lesson.unit_id)
    if unit is None:
        return None
    rows = await db.execute(
        select(Unit)
        .options(selectinload(Unit.lessons))
        .where(Unit.course_id == unit.course_id)
    )
    ordered = playable_in_order(rows.scalars().all())
    ids = [row.id for row in ordered]
    if lesson.id not in ids:
        return None
    position = ids.index(lesson.id) + 1
    if position >= len(ids):
        return None
    if user_id is not None:
        passed = await LessonCRUD.get_completed_lesson_ids(db, user_id, completion_ids(ordered))
        if ids[position] in sequence_locked_ids(ordered, passed):
            return None
    return ids[position]
