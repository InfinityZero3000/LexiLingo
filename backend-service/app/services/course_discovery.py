"""Shared course discovery for the API, learning path and Lexi's learner card."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.crud.course import LessonCRUD
from app.models.course import Course, Lesson, Unit
from app.models.progress import UserCourseProgress
from app.services import rec_policy
from app.services.cefr_level_service import level_index
from app.services.lesson_unlock import playable_condition
from app.services.vocabulary_catalog_policy import normalize_all_tags


async def discover_courses(
    db: AsyncSession, user_id: UUID, profile: dict, limit: int = 40
) -> list[dict]:
    # Fetch the first playable lesson, not every JSON exercise blob in the catalog.
    enrolled = (
        select(UserCourseProgress.course_id)
        .where(UserCourseProgress.user_id == user_id, UserCourseProgress.course_id == Course.id)
        .exists()
    )
    first = (
        select(Lesson.id)
        .join(Unit, Unit.id == Lesson.unit_id)
        .where(
            Lesson.course_id == Course.id, Unit.course_id == Course.id, playable_condition(db)
        )
        .order_by(Unit.order_index, Unit.id, Lesson.order_index, Lesson.id)
        .limit(1)
        .correlate(Course)
        .scalar_subquery()
    )
    rows = (
        await db.execute(
            select(Course, Lesson.prerequisites)
            .join(Lesson, Lesson.id == first)
            .where(
                Course.is_published.is_(True),
                ~enrolled,
                Course.language == profile["language"],
                Course.level.in_(rec_policy.allowed_levels(profile)),
            )
            .order_by(Course.id)
        )
    ).all()
    required = {pid for _, ids in rows for pid in ids or []}
    passed = await LessonCRUD.get_completed_lesson_ids(db, user_id, list(required))
    learner = level_index(profile["level"])
    result = []
    for course, ids in rows:
        if not set(ids or []).issubset(passed):
            continue
        tags = normalize_all_tags(course.tags)
        signals = rec_policy.signals(profile, tags, course.skill)
        delta = level_index(course.level) - learner
        if delta < 0 and not signals.get("skill_fit"):
            continue
        result.append(
            {
                "item_type": "course",
                "item_id": str(course.id),
                "title": course.title,
                "description": course.description or "",
                "level": course.level,
                "skill": course.skill,
                "tags": tags,
                "topic": next(iter(tags), None),
                "concept_ids": [],
                "payload": {
                    "thumbnail_url": course.thumbnail_url,
                    "total_lessons": course.total_lessons,
                    "estimated_duration": course.estimated_duration,
                    "content_version": course.content_version,
                    **signals,
                },
            }
        )

    def priority(item):
        data = item["payload"]
        delta = level_index(item["level"]) - learner
        return (
            {0: 0, 1: 1, -1: 2}[delta],
            -data.get("goal_fit", 0),
            -data.get("skill_fit", 0),
            -len(set(item["tags"]).intersection(profile["interests"])),
            "ielts" in item["tags"] and not data.get("goal_fit"),
            item["title"],
        )

    return sorted(result, key=priority)[:limit]
