"""Admin routes: open courses, practice files and bulk course import."""

import csv
import logging
from typing import List, Optional

import anyio
from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    UploadFile,
)
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.learner_view_cache import bump_learner_views
from app.models.course import (
    Course,
    Lesson,
    Unit,
)
from app.models.user import User
from app.routes.admin_courses import (
    _assert_exercises_playable,
    invalidate_course_caches,
    require_courses,
)
from app.schemas.response import ApiResponse
from app.services import (
    open_courses,
)
from app.services.open_courses import adapters, quality

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin", tags=["Admin"])

@router.get("/courses/open/catalog", response_model=ApiResponse[list[dict]])
async def open_course_catalog(
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_courses),
):
    items = await anyio.to_thread.run_sync(open_courses.catalog)
    ids = [open_courses.course_id(item["key"]) for item in items]
    existing = set(await db.scalars(select(Course.id).where(Course.id.in_(ids))))
    for item, cid in zip(items, ids):
        item["imported_id"] = str(cid) if cid in existing else None
    return ApiResponse(success=True, data=items)


@router.post("/courses/open/{key}/import", response_model=ApiResponse[dict])
async def import_open_course(
    key: str,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_courses),
):
    items = await anyio.to_thread.run_sync(open_courses.catalog)
    item = next((entry for entry in items if entry["key"] == key), None)
    if item is None:
        raise HTTPException(404, "Không tìm thấy khóa học trong thư viện.")
    return await _save_practice(db, item)


@router.post("/courses/practice/parse", response_model=ApiResponse[list[dict]])
async def parse_practice_file(
    file: UploadFile = File(...),
    admin_user: User = Depends(require_courses),
):
    data = await file.read(5 * 1024 * 1024 + 1)
    if len(data) > 5 * 1024 * 1024:
        raise HTTPException(413, "Tệp vượt quá 5 MB.")
    try:
        rows = await anyio.to_thread.run_sync(adapters.parse_file, file.filename or "", data)
    except (UnicodeError, RecursionError, csv.Error):
        raise HTTPException(422, "Sai mã hóa UTF-8, CSV hoặc dữ liệu lồng quá sâu.") from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    return ApiResponse(data=rows)


@router.post("/courses/practice/check", response_model=ApiResponse[dict])
async def check_practice(
    payload: quality.Submission,
    admin_user: User = Depends(require_courses),
):
    try:
        return ApiResponse(data=await anyio.to_thread.run_sync(quality.inspect_course, payload))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.post("/courses/practice/import", response_model=ApiResponse[dict])
async def import_practice(
    payload: quality.Reviewed,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_courses),
):
    try:
        item = await anyio.to_thread.run_sync(quality.checked_item, payload)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    item["checked_by"] = str(admin_user.id)
    return await _save_practice(db, item)


async def _save_practice(db: AsyncSession, item: dict):
    draft = open_courses.build_draft(item)
    cid = draft.id
    for unit in draft.units:
        for lesson in unit.lessons:
            _assert_exercises_playable(lesson.content)

    # The stable primary key also arbitrates simultaneous imports by two admins.
    try:
        db.add(draft)
        await db.commit()
    except IntegrityError:
        await db.rollback()
        if await db.get(Course, cid) is None:
            raise
        raise HTTPException(409, "Khóa học đã được nhập. Hãy mở khóa hiện có.") from None
    await invalidate_course_caches()
    return ApiResponse(success=True, data={"id": str(cid)})


class _LessonBulkImportItem(BaseModel, extra="forbid"):
    title: str
    description: Optional[str] = None
    lesson_type: str = "lesson"
    skill: Optional[str] = None
    xp_reward: int = Field(default=10, ge=0)
    pass_threshold: int = Field(default=80, ge=0, le=100)


class _UnitBulkImportItem(BaseModel):
    title: str
    description: Optional[str] = None
    background_color: Optional[str] = None
    icon_url: Optional[str] = None
    lessons: List[_LessonBulkImportItem] = Field(default_factory=list)


class _CourseBulkImportItem(BaseModel):
    title: str
    description: Optional[str] = None
    language: str = "en"
    level: str = "A1"
    skill: Optional[str] = None
    tags: List[str] = Field(default_factory=list)
    thumbnail_url: Optional[str] = None
    is_published: bool = False
    units: List[_UnitBulkImportItem] = Field(default_factory=list)


class CourseBulkImportRequest(BaseModel):
    courses: List[_CourseBulkImportItem]


@router.post("/courses/bulk-import", response_model=ApiResponse[dict])
async def bulk_import_courses(
    payload: CourseBulkImportRequest,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_courses)
) -> ApiResponse[dict]:
    """
    Bulk import courses with nested units/lessons — one DB round trip per
    course instead of the old N+1 client-side loop (createCourse then
    createUnit then createLesson per item). Each course is wrapped in its
    own savepoint so one bad course doesn't roll back the others already
    imported in the same request.
    """
    created_courses = 0
    created_units = 0
    created_lessons = 0
    errors: list[str] = []

    for course_data in payload.courses:
        try:
            async with db.begin_nested():
                course = Course(
                    title=course_data.title,
                    description=course_data.description,
                    language=course_data.language,
                    level=course_data.level,
                    skill=course_data.skill,
                    tags=course_data.tags,
                    thumbnail_url=course_data.thumbnail_url,
                    # Imported lessons carry no exercises yet, so the course
                    # lands as a draft; publish it after authoring them.
                    is_published=False,
                )
                db.add(course)
                await db.flush()

                course_total_xp = 0
                course_total_lessons = 0

                for unit_index, unit_data in enumerate(course_data.units):
                    unit = Unit(
                        course_id=course.id,
                        title=unit_data.title,
                        description=unit_data.description,
                        order_index=unit_index,
                        background_color=unit_data.background_color,
                        icon_url=unit_data.icon_url,
                        total_lessons=len(unit_data.lessons),
                    )
                    db.add(unit)
                    await db.flush()

                    for lesson_index, lesson_data in enumerate(unit_data.lessons):
                        db.add(Lesson(
                            course_id=course.id,
                            unit_id=unit.id,
                            title=lesson_data.title,
                            description=lesson_data.description,
                            order_index=lesson_index,
                            lesson_type=lesson_data.lesson_type,
                            skill=lesson_data.skill,
                            xp_reward=lesson_data.xp_reward,
                            pass_threshold=lesson_data.pass_threshold,
                        ))
                        course_total_xp += lesson_data.xp_reward
                        course_total_lessons += 1

                    created_units += 1
                    created_lessons += len(unit_data.lessons)

                course.total_lessons = course_total_lessons
                course.total_xp = course_total_xp
            created_courses += 1
            if course_data.is_published:
                errors.append(
                    f'Course "{course_data.title}" was imported as a draft: '
                    "add exercises to its lessons, then publish it."
                )
        except Exception as e:
            errors.append(f'Course "{course_data.title}": {str(e)}')

    await db.commit()
    try:
        await bump_learner_views()
    except Exception:
        logging.getLogger(__name__).warning("Learner view invalidation failed", exc_info=True)

    return ApiResponse(
        success=True,
        message=f"Imported {created_courses} courses, {created_units} units, {created_lessons} lessons",
        data={
            "courses": created_courses,
            "units": created_units,
            "lessons": created_lessons,
            "errors": errors[:10],
        }
    )
