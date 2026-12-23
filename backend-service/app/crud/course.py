"""
Course CRUD Operations

Database operations for Course, Unit, and Lesson management.
Supports filtering, pagination, and user-specific data (enrollment, progress).
"""

from typing import List, Optional
from sqlalchemy import String, case, cast, select, func, and_, delete
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession
import uuid

from app.models.course import Course, Unit, Lesson
from app.models.progress import UserCourseProgress, LessonCompletion
from app.schemas.course import CourseCreate, CourseUpdate, UnitCreate, UnitUpdate, LessonCreate, LessonUpdate


def _seed_first_ordering():
    """Return a portable expression that sorts seeded courses first."""
    return case(
        (cast(Course.tags, String).like('%"seed"%'), 0),
        else_=1,
    )


# =====================
# Course CRUD
# =====================

class CourseCRUD:
    """CRUD operations for Course model."""
    
    @staticmethod
    async def get_course(db: AsyncSession, course_id: uuid.UUID) -> Optional[Course]:
        """Get a single course by ID."""
        result = await db.execute(
            select(Course).where(Course.id == course_id)
        )
        return result.scalar_one_or_none()
    
    @staticmethod
    async def get_course_with_units(db: AsyncSession, course_id: uuid.UUID) -> Optional[Course]:
        """Get a course with all its units and lessons."""
        result = await db.execute(
            select(Course)
            .options(
                selectinload(Course.units).selectinload(Unit.lessons)
            )
            .where(Course.id == course_id)
        )
        return result.scalar_one_or_none()
    
    @staticmethod
    async def get_courses(
        db: AsyncSession,
        skip: int = 0,
        limit: int = 20,
        language: Optional[str] = None,
        level: Optional[str] = None,
        published_only: bool = True
    ) -> tuple[List[Course], int]:
        """
        Get paginated list of courses with optional filters.
        Returns (courses, total_count).
        """
        # Build base query
        query = select(Course)
        count_query = select(func.count(Course.id))
        
        # Apply filters
        filters = []
        if published_only:
            filters.append(Course.is_published == True)
        if language:
            lang_norm = language.strip().lower()
            lang_map = {
                "english": ["en", "English"],
                "en": ["en", "English"],
                "vietnamese": ["vi", "Vietnamese"],
                "vi": ["vi", "Vietnamese"],
                "spanish": ["es", "Spanish"],
                "es": ["es", "Spanish"],
            }
            candidates = lang_map.get(lang_norm, [language.strip()])
            filters.append(Course.language.in_(candidates))
        if level:
            lvl_norm = level.strip().lower().replace("_", "-")
            lvl_map = {
                "a1": ["A1", "Beginner"],
                "beginner": ["A1", "Beginner"],
                "a2": ["A2", "Elementary"],
                "elementary": ["A2", "Elementary"],
                "b1": ["B1", "Pre-Intermediate", "Intermediate"],
                "pre-intermediate": ["B1", "Pre-Intermediate"],
                "intermediate": ["B1", "Intermediate"],
                "b2": ["B2", "Upper-Intermediate"],
                "upper-intermediate": ["B2", "Upper-Intermediate"],
                "c1": ["C1", "Advanced"],
                "c2": ["C2", "Advanced"],
                "advanced": ["C1", "C2", "Advanced"],
            }
            candidates = lvl_map.get(lvl_norm, [level.strip()])
            filters.append(Course.level.in_(candidates))
        
        if filters:
            query = query.where(and_(*filters))
            count_query = count_query.where(and_(*filters))
        
        # Get total count
        total_result = await db.execute(count_query)
        total = total_result.scalar()
        
        # Get paginated results — seed/curated courses first, then crawled
        query = query.order_by(
            _seed_first_ordering(),
            Course.created_at.asc()
        ).offset(skip).limit(limit)
        result = await db.execute(query)
        courses = result.scalars().all()
        
        return list(courses), total
    
    @staticmethod
    async def create_course(db: AsyncSession, course: CourseCreate) -> Course:
        """Create a new course."""
        db_course = Course(**course.model_dump())
        db.add(db_course)
        await db.commit()
        await db.refresh(db_course)
        return db_course
    
    @staticmethod
    async def get_course_for_update(db: AsyncSession, course_id: uuid.UUID) -> Optional[Course]:
        """The course row, locked until the transaction ends (SELECT ... FOR UPDATE; a no-op on SQLite)."""
        result = await db.execute(
            select(Course).where(Course.id == course_id).with_for_update().execution_options(populate_existing=True)
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def update_course(
        db: AsyncSession,
        course_id: uuid.UUID,
        course_update: CourseUpdate
    ) -> Optional[Course]:
        """Update an existing course."""
        db_course = await CourseCRUD.get_course(db, course_id)
        if not db_course:
            return None
        
        update_data = course_update.model_dump(exclude_unset=True)
        for field, value in update_data.items():
            setattr(db_course, field, value)
        
        await db.commit()
        await db.refresh(db_course)
        return db_course
    
    @staticmethod
    async def publish_blockers(
        db: AsyncSession,
        course_id: uuid.UUID,
        *,
        overrides: Optional[dict] = None,
        lexicon: Optional[dict] = None,
    ) -> List[str]:
        """Reasons this course is not safe to publish (empty list = publishable).

        The one gate every publisher shares: playable lessons, a named reviewer's
        approval of each, AI evidence, licences and CEFR level fit (see
        `content_evidence.course_readiness`). `overrides` are `clean_overrides`
        output; only the level-fit check can be overridden.
        """
        from app.services.content_evidence import course_readiness, unmet

        report = await course_readiness(db, course_id, lexicon=lexicon)
        return [item["message"] for item in unmet(report, overrides)]

    @staticmethod
    async def playability_blockers(db: AsyncSession, course_id: uuid.UUID) -> List[str]:
        """Only the "can a learner play every lesson" part of the gate — what the
        audit script may act on without demoting courses for lacking a review."""
        from app.services.content_evidence import course_readiness

        report = await course_readiness(db, course_id, lexicon={})
        return [item["message"] for item in report["blockers"] if item["check"] == "playable"]

    @staticmethod
    async def delete_course(db: AsyncSession, course_id: uuid.UUID) -> bool:
        """Remove the course and, by cascade, its units and lessons."""
        # A core delete: the ORM cascade would lazy-load children, which async sessions refuse.
        result = await db.execute(delete(Course).where(Course.id == course_id))
        await db.commit()
        return result.rowcount > 0
    
    @staticmethod
    async def is_user_enrolled(
        db: AsyncSession,
        user_id: uuid.UUID,
        course_id: uuid.UUID
    ) -> bool:
        """Check if a user is enrolled in a course."""
        result = await db.execute(
            select(UserCourseProgress)
            .where(
                and_(
                    UserCourseProgress.user_id == user_id,
                    UserCourseProgress.course_id == course_id
                )
            )
        )
        return result.scalar_one_or_none() is not None

    @staticmethod
    async def get_progress_by_course(
        db: AsyncSession,
        user_id: uuid.UUID,
        course_ids: List[uuid.UUID],
    ) -> dict[uuid.UUID, float]:
        """Progress per enrolled course; a course that is absent is not enrolled."""
        if not course_ids:
            return {}
        rows = await db.execute(
            select(
                UserCourseProgress.course_id, UserCourseProgress.progress_percentage
            ).where(
                UserCourseProgress.user_id == user_id,
                UserCourseProgress.course_id.in_(course_ids),
            )
        )
        return {course_id: progress or 0.0 for course_id, progress in rows.all()}


# =====================
# Unit CRUD
# =====================

class UnitCRUD:
    """CRUD operations for Unit model."""
    
    @staticmethod
    async def get_unit(db: AsyncSession, unit_id: uuid.UUID) -> Optional[Unit]:
        """Get a single unit by ID."""
        result = await db.execute(
            select(Unit).where(Unit.id == unit_id)
        )
        return result.scalar_one_or_none()
    
    @staticmethod
    async def get_units_by_course(
        db: AsyncSession,
        course_id: uuid.UUID
    ) -> List[Unit]:
        """Get all units for a course, ordered by order_index."""
        result = await db.execute(
            select(Unit)
            .where(Unit.course_id == course_id)
            .order_by(Unit.order_index)
        )
        return list(result.scalars().all())
    
    @staticmethod
    async def create_unit(db: AsyncSession, unit: UnitCreate) -> Unit:
        """Create a new unit."""
        db_unit = Unit(**unit.model_dump())
        db.add(db_unit)
        await db.commit()
        await db.refresh(db_unit)
        return db_unit
    
    @staticmethod
    async def update_unit(
        db: AsyncSession,
        unit_id: uuid.UUID,
        unit_update: UnitUpdate
    ) -> Optional[Unit]:
        """Update an existing unit."""
        db_unit = await UnitCRUD.get_unit(db, unit_id)
        if not db_unit:
            return None
        
        update_data = unit_update.model_dump(exclude_unset=True)
        for field, value in update_data.items():
            setattr(db_unit, field, value)
        
        await db.commit()
        await db.refresh(db_unit)
        return db_unit
    
    @staticmethod
    async def delete_unit(db: AsyncSession, unit_id: uuid.UUID) -> bool:
        """Delete a unit (cascade deletes lessons)."""
        db_unit = await UnitCRUD.get_unit(db, unit_id)
        if not db_unit:
            return False

        course = await CourseCRUD.get_course(db, db_unit.course_id)
        if course is not None:
            xp_result = await db.execute(
                select(func.coalesce(func.sum(Lesson.xp_reward), 0)).where(
                    Lesson.unit_id == unit_id
                )
            )
            unit_xp = xp_result.scalar() or 0
            course.total_lessons = max(
                (course.total_lessons or 0) - (db_unit.total_lessons or 0), 0
            )
            course.total_xp = max((course.total_xp or 0) - unit_xp, 0)

        await db.delete(db_unit)
        await db.commit()
        return True


# =====================
# Lesson CRUD
# =====================

class LessonCRUD:
    """CRUD operations for Lesson model."""
    
    @staticmethod
    async def get_lesson(db: AsyncSession, lesson_id: uuid.UUID) -> Optional[Lesson]:
        """Get a single lesson by ID."""
        result = await db.execute(
            select(Lesson).where(Lesson.id == lesson_id)
        )
        return result.scalar_one_or_none()
    
    @staticmethod
    async def get_lessons_by_unit(
        db: AsyncSession,
        unit_id: uuid.UUID
    ) -> List[Lesson]:
        """Get all lessons for a unit, ordered by order_index."""
        result = await db.execute(
            select(Lesson)
            .where(Lesson.unit_id == unit_id)
            .order_by(Lesson.order_index)
        )
        return list(result.scalars().all())
    
    @staticmethod
    async def create_lesson(db: AsyncSession, lesson: LessonCreate) -> Lesson:
        """Create a new lesson."""
        lesson_dict = lesson.model_dump()
        prerequisites = lesson_dict.pop('prerequisites', [])

        # Lesson model requires course_id (NOT NULL), but LessonCreate only has unit_id
        # So we need to get the course_id from the unit
        unit_id = lesson_dict.get('unit_id')
        unit = None
        if unit_id:
            from sqlalchemy import select
            from app.models.course import Unit as UnitModel
            result = await db.execute(select(UnitModel).where(UnitModel.id == unit_id))
            unit = result.scalar_one_or_none()
            if unit:
                lesson_dict['course_id'] = unit.course_id

        db_lesson = Lesson(**lesson_dict)
        if prerequisites:
            db_lesson.prerequisites = prerequisites

        db.add(db_lesson)

        # Keep Unit.total_lessons / Course.total_lessons+total_xp in sync —
        # the admin wizard (unlike seed/content-agent) never touched these,
        # so lists kept showing "0 lessons" for lessons that saved fine.
        if unit is not None:
            unit.total_lessons = (unit.total_lessons or 0) + 1
            course = await CourseCRUD.get_course(db, unit.course_id)
            if course is not None:
                course.total_lessons = (course.total_lessons or 0) + 1
                course.total_xp = (course.total_xp or 0) + (db_lesson.xp_reward or 0)

        await db.commit()
        await db.refresh(db_lesson)
        return db_lesson
    
    @staticmethod
    async def update_lesson(
        db: AsyncSession,
        lesson_id: uuid.UUID,
        lesson_update: LessonUpdate
    ) -> Optional[Lesson]:
        """Update an existing lesson."""
        db_lesson = await LessonCRUD.get_lesson(db, lesson_id)
        if not db_lesson:
            return None

        update_data = lesson_update.model_dump(exclude_unset=True)
        xp_delta = 0
        if "xp_reward" in update_data:
            xp_delta = (update_data["xp_reward"] or 0) - (db_lesson.xp_reward or 0)
        for field, value in update_data.items():
            setattr(db_lesson, field, value)

        if xp_delta:
            course = await CourseCRUD.get_course(db, db_lesson.course_id)
            if course is not None:
                course.total_xp = (course.total_xp or 0) + xp_delta

        # Read back before the commit releases the locks, or the caller could be
        # handed the next writer's content as its own.
        await db.flush()
        await db.refresh(db_lesson)
        await db.commit()
        return db_lesson

    @staticmethod
    async def delete_lesson(db: AsyncSession, lesson_id: uuid.UUID) -> bool:
        """Delete a lesson."""
        db_lesson = await LessonCRUD.get_lesson(db, lesson_id)
        if not db_lesson:
            return False

        unit = await UnitCRUD.get_unit(db, db_lesson.unit_id)
        if unit is not None:
            unit.total_lessons = max((unit.total_lessons or 0) - 1, 0)
        course = await CourseCRUD.get_course(db, db_lesson.course_id)
        if course is not None:
            course.total_lessons = max((course.total_lessons or 0) - 1, 0)
            course.total_xp = max((course.total_xp or 0) - (db_lesson.xp_reward or 0), 0)

        await db.delete(db_lesson)
        await db.commit()
        return True
    
    @staticmethod
    async def is_lesson_completed(
        db: AsyncSession,
        user_id: uuid.UUID,
        lesson_id: uuid.UUID
    ) -> bool:
        """Check if a user has completed a lesson."""
        result = await db.execute(
            select(LessonCompletion)
            .where(
                and_(
                    LessonCompletion.user_id == user_id,
                    LessonCompletion.lesson_id == lesson_id,
                    LessonCompletion.is_passed == True
                )
            )
        )
        return result.scalar_one_or_none() is not None

    @staticmethod
    async def get_completed_lesson_ids(
        db: AsyncSession,
        user_id: uuid.UUID,
        lesson_ids: List[uuid.UUID]
    ) -> set[uuid.UUID]:
        """Batch check completion — returns set of passed lesson IDs."""
        if not lesson_ids:
            return set()
        result = await db.execute(
            select(LessonCompletion.lesson_id)
            .where(
                and_(
                    LessonCompletion.user_id == user_id,
                    LessonCompletion.lesson_id.in_(lesson_ids),
                    LessonCompletion.is_passed == True
                )
            )
        )
        return set(result.scalars().all())
