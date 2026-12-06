"""Seeding logic for the dev-only /admin/seed endpoint, split by data type."""

import copy
import logging
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.sample_data_catalog import (
    SAMPLE_ACHIEVEMENTS,
    SAMPLE_COURSE_CATEGORIES,
    SAMPLE_COURSES,
)
from app.core.shop_catalog import SHOP_CATALOG
from app.models.course import Course, Lesson, Unit
from app.models.course_category import CourseCategory
from app.models.gamification import Achievement, ShopItem
from app.services import content_evidence

logger = logging.getLogger(__name__)


async def seed_achievements(db: AsyncSession) -> int:
    created = 0
    for ach_data in SAMPLE_ACHIEVEMENTS:
        result = await db.execute(
            select(Achievement).where(Achievement.name == ach_data["name"])
        )
        if not result.scalar_one_or_none():
            db.add(Achievement(**ach_data))
            created += 1
    return created


async def seed_shop_items(db: AsyncSession) -> int:
    created = 0
    for item_data in SHOP_CATALOG:
        result = await db.execute(
            select(ShopItem).where(ShopItem.name == item_data["name"])
        )
        existing_item = result.scalar_one_or_none()
        if not existing_item:
            db.add(ShopItem(**item_data))
            created += 1
        else:
            for field, value in item_data.items():
                setattr(existing_item, field, value)
    return created


async def seed_course_categories(db: AsyncSession) -> tuple[int, dict[str, UUID]]:
    created = 0
    category_ids: dict[str, UUID] = {}
    for category_data in SAMPLE_COURSE_CATEGORIES:
        result = await db.execute(
            select(CourseCategory).where(CourseCategory.slug == category_data["slug"])
        )
        category = result.scalar_one_or_none()
        if not category:
            category = CourseCategory(**category_data)
            db.add(category)
            await db.flush()
            created += 1
        category_ids[category_data["slug"]] = category.id
    return created, category_ids


async def seed_courses(
    db: AsyncSession, category_ids: dict[str, UUID], *, publish: bool = False
) -> tuple[int, int, int]:
    """Returns (courses_created, units_created, lessons_created).

    Courses land as drafts and go live only through the publish gate. `publish=True` is
    the development path: playable courses are published through a publish record that
    carries the `seed` override. It raises in production.
    """
    courses_created = 0
    units_created = 0
    lessons_created = 0

    # SAMPLE_COURSES is a module-level constant mutated in place below
    # (.pop on units/exercises) — deep-copy so repeated calls stay idempotent.
    for course_data in copy.deepcopy(SAMPLE_COURSES):
        result = await db.execute(
            select(Course).where(Course.title == course_data["title"])
        )
        existing_course = result.scalar_one_or_none()
        if existing_course:
            # Replacing it would cascade-delete every enrolment and completion on it.
            continue

        unit_seed = course_data.pop("units")
        category_slug = course_data.pop("category_slug")

        # Lands as a draft; the publish gate below decides whether it goes live.
        course = Course(
            **course_data,
            category_id=category_ids.get(category_slug),
            total_lessons=sum(len(unit["lessons"]) for unit in unit_seed),
            is_published=False,
        )
        db.add(course)
        await db.flush()
        courses_created += 1

        for unit_data in unit_seed:
            lesson_seed = unit_data.pop("lessons")
            unit = Unit(
                **unit_data,
                course_id=course.id,
                total_lessons=len(lesson_seed),
            )
            db.add(unit)
            await db.flush()
            units_created += 1

            for lesson_data in lesson_seed:
                exercises = lesson_data.pop("exercises", [])
                lesson = Lesson(
                    **lesson_data,
                    course_id=course.id,
                    unit_id=unit.id,
                    content={
                        "exercises": exercises,
                        "version": 1,
                        "provenance": content_evidence.build_provenance("seed"),
                    },
                    pass_threshold=70,
                    lesson_type="lesson",
                )
                db.add(lesson)
                lessons_created += 1

        # Seeding must not create what admin publishing rejects: playable lessons,
        # reviewed by a named admin. A blocked course stays a draft.
        await db.flush()
        blockers = (
            await content_evidence.publish_seeded(db, course.id)
            if publish
            else await content_evidence.publish_if_ready(db, course.id)
        )
        if blockers:
            logger.warning(
                "Seeded course %r left unpublished: %s%s",
                course.title,
                "; ".join(blockers[:3]),
                " ..." if len(blockers) > 3 else "",
            )

    seeded_category_ids = list(category_ids.values())
    if seeded_category_ids:
        result = await db.execute(
            select(Course.category_id, func.count(Course.id))
            .where(
                Course.category_id.in_(seeded_category_ids),
                Course.is_published.is_(True),
            )
            .group_by(Course.category_id)
        )
        published_counts = dict(result.all())
        result = await db.execute(
            select(CourseCategory).where(CourseCategory.id.in_(seeded_category_ids))
        )
        for category in result.scalars():
            category.course_count = published_counts.get(category.id, 0)

    return courses_created, units_created, lessons_created
