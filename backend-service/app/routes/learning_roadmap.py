"""The learner's roadmap through a course."""

import logging
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    status,
)
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.core.learner_time import learner_clock
from app.crud.course import LessonCRUD
from app.models.course import (
    Course,
    Unit,
)
from app.models.progress import (
    Streak,
    UserCourseProgress,
    UserProgress,
)
from app.models.user import User
from app.schemas.progress import (
    CourseRoadmapResponse,
    LessonProgressItem,
    UnitProgressRoadmap,
)
from app.schemas.response import ApiResponse
from app.services import unit_milestones
from app.services.answer_matching import stars_for_score
from app.services.lesson_unlock import (
    completion_ids,
    playable_lessons,
    sequence_locked_ids,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/learning", tags=["Learning Sessions"])

@router.get("/courses/{course_id}/roadmap", response_model=ApiResponse[CourseRoadmapResponse])
async def get_course_roadmap(
    course_id: UUID,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user)
) -> ApiResponse[CourseRoadmapResponse]:
    """Get course roadmap for UI visualization"""
    
    # Get course with units and lessons
    result = await db.execute(
        select(Course, Streak.current_streak, UserCourseProgress.total_xp_earned, Streak.last_activity_date)
        .select_from(Course)
        .outerjoin(Streak, Streak.user_id == current_user.id)
        .outerjoin(
            UserCourseProgress,
            and_(
                UserCourseProgress.user_id == current_user.id,
                UserCourseProgress.course_id == Course.id,
            ),
        )
        .where(Course.id == course_id, Course.is_published.is_(True))
    )
    row = result.one_or_none()
    course = row[0] if row else None
    
    if not course:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Course not found")
    
    # Lessons whose content has no exercises are not playable (start/content
    # both reject them) — hide them so they can't dead-end the unlock chain.
    ordered = await playable_lessons(db, [course.id])
    units_by_id: dict[UUID, Unit] = {}
    lessons_by_unit: dict[UUID, list] = {}
    for lesson in ordered:
        units_by_id[lesson.unit_id] = lesson.Unit
        lessons_by_unit.setdefault(lesson.unit_id, []).append(lesson)

    # Get progress for all lessons
    lesson_ids = [lesson.id for lesson in ordered]
    result = await db.execute(
        select(UserProgress).where(
            and_(
                UserProgress.user_id == current_user.id,
                UserProgress.lesson_id.in_(lesson_ids)
            )
        )
    )
    progress_map = {p.lesson_id: p for p in result.scalars().all()}
    # LessonCompletion is the one record of "passed": course detail, unlock
    # prerequisites and course progress read it, so the roadmap must too.
    passed_ids = await LessonCRUD.get_completed_lesson_ids(
        db, current_user.id, completion_ids(ordered)
    )
    
    current_streak = learner_clock(current_user).streak_days(row[1], row[3])
    total_xp_earned = row[2] if row[2] is not None else 0

    # Build roadmap
    units_roadmap = []
    completed_units = 0
    completed_lessons_count = 0

    sorted_units = list(units_by_id.values())
    locked_ids = sequence_locked_ids(ordered, passed_ids)
    rewards = await unit_milestones.roadmap_rewards(
        db, current_user.id, (unit.id for unit in sorted_units)
    )
    for unit_number, unit in enumerate(sorted_units, start=1):
        lessons_items = []
        unit_completed = 0

        sorted_lessons = lessons_by_unit[unit.id]
        for lesson_index, lesson in enumerate(sorted_lessons):
            progress = progress_map.get(lesson.id)

            is_locked = lesson.id in locked_ids

            is_completed = lesson.id in passed_ids
            if is_completed:
                unit_completed += 1
                completed_lessons_count += 1

            is_current = not is_locked and not is_completed

            lesson_item = LessonProgressItem(
                lesson_id=lesson.id,
                lesson_number=lesson_index + 1,
                title=lesson.title,
                description=lesson.description,
                is_locked=is_locked,
                is_current=is_current,
                is_completed=is_completed,
                best_score=progress.score if progress else None,
                stars_earned=stars_for_score(progress.score) if progress and progress.score else 0,
                attempts_count=progress.attempts if progress else 0,
                completion_percentage=100.0 if is_completed else 0.0,
                icon_url=None,  # Lesson model doesn't have icon_url
                background_color="#4CAF50" if is_completed else "#9E9E9E" if is_locked else "#2196F3"
            )
            lessons_items.append(lesson_item)

        unit_comp = (
            unit_completed / len(sorted_lessons) * 100
            if sorted_lessons
            else 0
        )
        is_unit_current = any(l.is_current for l in lessons_items)

        if unit_comp >= 100:
            completed_units += 1

        unit_roadmap = UnitProgressRoadmap(
            unit_id=unit.id,
            unit_number=unit_number,
            **rewards[unit.id],
            title=unit.title,
            description=unit.description,
            total_lessons=len(sorted_lessons),
            completed_lessons=unit_completed,
            completion_percentage=unit_comp,
            is_current=is_unit_current,
            lessons=lessons_items,
            icon_url=unit.icon_url,
            background_color=unit.background_color or "#2196F3"
        )
        units_roadmap.append(unit_roadmap)
    
    total_lessons = len(lesson_ids)
    overall_comp = (completed_lessons_count / total_lessons * 100) if total_lessons > 0 else 0
    
    return ApiResponse(
        success=True,
        message="Roadmap retrieved",
        data=CourseRoadmapResponse(
            course_id=course.id,
            course_title=course.title,
            level=course.level,
            total_units=len(sorted_units),
            completed_units=completed_units,
            total_lessons=total_lessons,
            completed_lessons=completed_lessons_count,
            completion_percentage=overall_comp,
            total_xp_earned=total_xp_earned,
            current_streak=current_streak,
            units=units_roadmap
        )
    )
