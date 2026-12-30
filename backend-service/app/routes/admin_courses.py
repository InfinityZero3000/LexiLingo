"""Admin routes: courses, units and lessons."""
import logging
from datetime import date, datetime, time, timedelta, timezone
from typing import List, Optional
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    status,
)
from pydantic import BaseModel
from sqlalchemy import delete, desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.exc import StaleDataError

from app.core.cache import invalidate_cache
from app.core.content_hash import exercises_of
from app.core.database import get_db
from app.core.dependencies import require_permission, require_resource
from app.core.learner_view_cache import bump_learner_views
from app.core.refusal import refusal
from app.crud.course import CourseCRUD, LessonCRUD, UnitCRUD
from app.crud.course_category import CourseCategoryCRUD
from app.models.course import (
    Course,
    CoursePublishRecord,
    Lesson,
    LessonGenerationDraft,
    Unit,
    count_exercises,
    exercise_shape_problems,
)
from app.models.course_category import CourseCategory
from app.models.user import User
from app.schemas.course import (
    CourseCreate,
    CoursePublishUpdate,
    CourseResponse,
    CourseUpdate,
    LessonCreate,
    LessonDetailResponse,
    LessonResponse,
    LessonSave,
    LessonUpdate,
    UnitCreate,
    UnitResponse,
    UnitUpdate,
)
from app.schemas.response import ApiResponse
from app.services import (
    content_deletion,
    content_evidence,
    exercise_generation,
)

router = APIRouter(prefix="/admin", tags=["Admin"])

DRAFT_TTL_HOURS = 24

require_courses = require_resource("courses")


async def invalidate_course_caches() -> None:
    """The public course list is cached for 60 s next to the category list; clear both."""
    try:
        await bump_learner_views()
    except Exception:
        logging.getLogger(__name__).warning("Learner view invalidation failed", exc_info=True)
    await invalidate_cache("categories")
    await invalidate_cache("courses")
require_content = require_resource("content")
require_badge_upload = require_permission("achievements:create", "achievements:update")


async def _assert_publishable(
    db: AsyncSession, course_id: UUID, overrides: Optional[dict] = None
) -> tuple[dict, dict[str, str]]:
    """Guard every path that flips a course to published. Returns the readiness
    report and the overrides it actually needed; refuses with the full list of
    what is missing in `error.details`."""
    valid, problems = content_evidence.clean_overrides(overrides)
    if problems:
        raise refusal(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Invalid override: " + "; ".join(problems),
            {"reason": "invalid_override", "problems": problems},
        )
    report = await content_evidence.course_readiness(db, course_id)
    remaining = content_evidence.unmet(report, valid)
    if remaining:
        messages = [item["message"] for item in remaining]
        raise refusal(
            status.HTTP_409_CONFLICT,
            "Cannot publish this course: "
            + "; ".join(messages[:10])
            + (f" (and {len(messages) - 10} more)" if len(messages) > 10 else ""),
            {
                "reason": "publish_blocked",
                "blockers": [item for item in remaining if item["check"] not in content_evidence.OVERRIDABLE_CHECKS],
                "overridable": [item for item in remaining if item["check"] in content_evidence.OVERRIDABLE_CHECKS],
                "checks": report["checks"],
            },
        )
    needed = {item["check"] for item in report["overridable"]}
    return report, {check: reason for check, reason in valid.items() if check in needed}


def _assert_exercises_playable(content) -> None:
    """Refuse an exercise the app could not render or grade — otherwise the
    first person to find out is a learner stuck on an unanswerable question."""
    exercises = content.get("exercises") if isinstance(content, dict) else None
    problems = [
        f"exercise {index + 1} ({exercise.get('ui_type') if isinstance(exercise, dict) else '?'}): {problem}"
        for index, exercise in enumerate(exercises if isinstance(exercises, list) else [])
        for problem in exercise_shape_problems(exercise)
    ]
    if problems:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Invalid exercises: " + "; ".join(problems[:10])
            + (f" (and {len(problems) - 10} more)" if len(problems) > 10 else ""),
        )


def _lesson_update_of(body: "LessonSave") -> LessonUpdate:
    return LessonUpdate(**body.model_dump(exclude={"draft_id", "expected_content_hash"}, exclude_unset=True))


async def _lesson_drafts(
    db: AsyncSession, lesson_id: UUID, draft_id: Optional[UUID]
) -> list[LessonGenerationDraft]:
    """The lesson's unexpired AI drafts, latest first, locked.

    A named `draft_id` that is gone, expired, consumed or another lesson's is refused:
    the usual cause is a second save of a draft that was already used.
    """
    now = datetime.now(timezone.utc)
    if draft_id is not None:
        named = await db.get(LessonGenerationDraft, draft_id, with_for_update=True)
        if named is None or named.lesson_id != lesson_id or named.expires_at <= now:
            raise refusal(
                status.HTTP_409_CONFLICT,
                "This AI draft was already saved or has expired — generate it again.",
                {"reason": "draft_unavailable"},
            )
    rows = await db.execute(
        select(LessonGenerationDraft)
        .where(LessonGenerationDraft.lesson_id == lesson_id, LessonGenerationDraft.expires_at > now)
        .order_by(desc(LessonGenerationDraft.created_at))
        .with_for_update()
    )
    return list(rows.scalars().all())


async def _apply_lesson_update(
    db: AsyncSession,
    lesson_id: UUID,
    lesson_update: LessonUpdate,
    draft_id: Optional[UUID] = None,
    *,
    expected_content_hash: Optional[str] = None,
    keep_other_content: bool = False,
) -> Lesson:
    """The one write path for lesson edits — both PUT /lessons/{id} and
    PUT /lessons/{id}/content go through here so guards can't be bypassed
    by picking the other endpoint.

    Evidence is the server's: provenance keys in the client's content are replaced
    by the stored ones (or by an AI draft's, when `draft_id` names the draft these
    exact exercises came from), and a change to the exercises withdraws any approval.

    `expected_content_hash` refuses a save based on content someone else has since changed.
    `keep_other_content` keeps stored content keys the client did not send.
    """
    lesson = await LessonCRUD.get_lesson(db, lesson_id)
    if not lesson:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Lesson not found"
        )

    fields = lesson_update.model_dump(exclude_unset=True)
    if "content" in fields:
        _assert_exercises_playable(fields["content"])
        # Lock the course row: a save and a publish of the same course must not interleave.
        course = await CourseCRUD.get_course_for_update(db, lesson.course_id)
        await db.refresh(lesson)  # a save that held the lock may have changed it
        if expected_content_hash and expected_content_hash != content_evidence.content_hash(lesson.content):
            raise refusal(
                status.HTTP_409_CONFLICT,
                "This lesson was changed by someone else since you opened it. Reload it before saving.",
                {"reason": "lesson_changed"},
            )
        if keep_other_content and isinstance(lesson.content, dict) and isinstance(fields["content"], dict):
            fields["content"] = {**lesson.content, **fields["content"]}
        published = bool(course and course.is_published)
        if not count_exercises(fields["content"]) and published:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "Cannot remove all exercises from a lesson in a published "
                    "course — unpublish the course first."
                ),
            )
        candidates = await _lesson_drafts(db, lesson_id, draft_id)
        stored, matched = content_evidence.merge_evidence(
            lesson.content,
            fields["content"],
            [(d.provenance, d.exercise_hashes) for d in candidates],
        )
        if matched:
            if published:
                raise refusal(
                    status.HTTP_409_CONFLICT,
                    "AI-generated exercises cannot be saved into a published course — unpublish it first.",
                    {"reason": "ai_content_in_published_course"},
                )
            present = {content_evidence.exercise_hash(e) for e in exercises_of(stored)}
            try:
                for draft in candidates:
                    if present & set(draft.exercise_hashes):
                        await db.delete(draft)
                await db.flush()
            except StaleDataError:
                await db.rollback()
                raise refusal(
                    status.HTTP_409_CONFLICT,
                    "This AI draft was already saved — generate it again.",
                    {"reason": "draft_unavailable"},
                )
        lesson_update.content = stored
        if content_evidence.content_hash(lesson.content) != content_evidence.content_hash(stored):
            lesson.review_status = content_evidence.NEEDS_REVIEW
            lesson.reviewed_by = None
            lesson.reviewed_at = None
            lesson.reviewed_content_hash = None

    updated = await LessonCRUD.update_lesson(db, lesson_id, lesson_update)
    if not updated:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Lesson not found"
        )
    if updated.review_status == content_evidence.APPROVED and updated.reviewed_content_hash != content_evidence.lesson_hash(updated):
        updated.review_status = content_evidence.NEEDS_REVIEW
        updated.reviewed_by = None
        updated.reviewed_at = None
        updated.reviewed_content_hash = None
    try:
        await bump_learner_views()
    except Exception:
        logging.getLogger(__name__).warning("Learner view invalidation failed", exc_info=True)
    return updated


async def _require_category(db: AsyncSession, category_id: Optional[UUID]) -> None:
    """A course may be uncategorised (None) but never point at a category that does not exist."""
    if category_id is None:
        return
    if await CourseCategoryCRUD.get_category_by_id(db, category_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Category not found")


@router.get("/courses", response_model=ApiResponse[dict])
async def list_courses_admin(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    search: Optional[str] = Query(None),
    level: Optional[str] = Query(None),
    is_published: Optional[bool] = Query(None),
    category_id: Optional[UUID] = Query(None, description="Only courses in this category"),
    date_from: Optional[date] = Query(None, description="Created on or after this date"),
    date_to: Optional[date] = Query(None, description="Created on or before this date"),
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_courses)
):
    """List all courses (including unpublished) for admin management."""
    query = select(Course)
    filters = []
    if search:
        pattern = f"%{search}%"
        filters.append(or_(Course.title.ilike(pattern), Course.description.ilike(pattern)))
    if level:
        filters.append(Course.level == level)
    if is_published is not None:
        filters.append(Course.is_published == is_published)
    if category_id:
        filters.append(Course.category_id == category_id)
    if date_from is not None:
        filters.append(Course.created_at >= datetime.combine(date_from, time.min, tzinfo=timezone.utc))
    if date_to is not None:
        filters.append(
            Course.created_at < datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=timezone.utc)
        )
    if filters:
        from sqlalchemy import and_
        query = query.where(and_(*filters))
    
    count_q = select(func.count()).select_from(query.subquery())
    total = await db.scalar(count_q) or 0
    
    query = query.order_by(desc(Course.updated_at))
    offset = (page - 1) * page_size
    result = await db.execute(query.offset(offset).limit(page_size))
    courses = result.scalars().all()

    category_ids = {c.category_id for c in courses if c.category_id}
    category_names = {}
    if category_ids:
        rows = await db.execute(
            select(CourseCategory.id, CourseCategory.name).where(CourseCategory.id.in_(category_ids))
        )
        category_names = {cid: name for cid, name in rows.all()}
    
    return ApiResponse(
        success=True,
        message=f"Retrieved {len(courses)} courses",
        data={
            "courses": [
                {**CourseResponse.model_validate(c).model_dump(), "category_name": category_names.get(c.category_id)}
                for c in courses
            ],
            "total": total,
            "page": page,
            "page_size": page_size,
            "total_pages": (total + page_size - 1) // page_size,
        }
    )


@router.get("/units", response_model=ApiResponse[List[dict]])
async def list_units_admin(
    course_id: Optional[UUID] = Query(None, description="Filter units by course"),
    search: Optional[str] = Query(None, description="Search units by title or description"),
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_courses)
):
    """List all units, optionally filtered by course or searched by title/description."""
    query = select(Unit)
    if course_id:
        query = query.where(Unit.course_id == course_id)
    if search:
        query = query.where(
            or_(
                Unit.title.ilike(f"%{search}%"),
                Unit.description.ilike(f"%{search}%")
            )
        )
    query = query.order_by(Unit.order_index)
    result = await db.execute(query)
    units = result.scalars().all()
    return ApiResponse(
        success=True,
        message=f"Retrieved {len(units)} units",
        data=[UnitResponse.model_validate(u).model_dump() for u in units]
    )


@router.get("/lessons", response_model=ApiResponse[List[dict]])
async def list_lessons_admin(
    unit_id: Optional[UUID] = Query(None, description="Filter by unit"),
    course_id: Optional[UUID] = Query(None, description="Filter by course"),
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_courses)
):
    """List lessons filtered by unit or course."""
    query = select(Lesson)
    if unit_id:
        query = query.where(Lesson.unit_id == unit_id)
    elif course_id:
        query = query.where(Lesson.course_id == course_id)
    query = query.order_by(Lesson.order_index)
    result = await db.execute(query)
    lessons = result.scalars().all()
    return ApiResponse(
        success=True,
        message=f"Retrieved {len(lessons)} lessons",
        data=[LessonResponse.model_validate(l).model_dump() for l in lessons]
    )


@router.post("/courses", response_model=ApiResponse[CourseResponse])
async def create_course(
    course: CourseCreate,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_courses)
):
    """
    Create a new course.

    Admin only endpoint.
    """
    # A brand-new course has no lessons, so it can never satisfy the publish
    # gate — land it as a draft rather than rejecting the request, same as
    # bulk import. Publish it once its lessons have exercises.
    course = course.model_copy(update={"is_published": False})
    await _require_category(db, course.category_id)

    new_course = await CourseCRUD.create_course(db, course)
    await invalidate_course_caches()
    
    return ApiResponse(
        success=True,
        message="Course created successfully",
        data=CourseResponse.model_validate(new_course)
    )


@router.put("/courses/{course_id}", response_model=ApiResponse[CourseResponse])
async def update_course(
    course_id: UUID,
    body: CoursePublishUpdate,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_courses)
):
    """
    Update an existing course.

    Admin only endpoint. Publishing (draft -> published) runs the readiness gate;
    `overrides` carries a written reason for each overridable check it reports.
    """
    course_update = CourseUpdate(**body.model_dump(exclude={"overrides"}, exclude_unset=True))
    # Gate the draft → published transition only. The dashboard resubmits the
    # whole form (is_published included) on every edit, so gating "payload says
    # published" would block routine edits to an already-live course.
    if course_update.is_published:
        existing = await CourseCRUD.get_course_for_update(db, course_id)
        if existing is not None and not existing.is_published:
            report, applied = await _assert_publishable(db, course_id, body.overrides)
            # Same transaction as the status change: no published course without its record.
            db.add(content_evidence.publish_record(course_id, admin_user.id, report, applied))
    if "category_id" in course_update.model_fields_set:
        await _require_category(db, course_update.category_id)

    updated_course = await CourseCRUD.update_course(db, course_id, course_update)
    await invalidate_course_caches()
    
    if not updated_course:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Course not found"
        )
    
    return ApiResponse(
        success=True,
        message="Course updated successfully",
        data=CourseResponse.model_validate(updated_course)
    )


@router.get("/courses/{course_id}/publish-readiness", response_model=ApiResponse[dict])
async def course_publish_readiness(
    course_id: UUID,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_courses),
):
    """What stands between this course and publication, and its past publications."""
    if await CourseCRUD.get_course(db, course_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")
    report = await content_evidence.course_readiness(db, course_id)
    records = await db.execute(
        select(CoursePublishRecord)
        .where(CoursePublishRecord.course_id == course_id)
        .order_by(desc(CoursePublishRecord.published_at))
        .limit(20)
    )
    report["publish_history"] = [
        {
            "id": str(record.id),
            "published_at": record.published_at.isoformat(),
            "published_by": str(record.published_by) if record.published_by else None,
            "overrides": record.overrides,
        }
        for record in records.scalars().all()
    ]
    return ApiResponse(success=True, message="Publish readiness", data=report)


@router.delete("/courses/{course_id}", response_model=ApiResponse[dict])
async def delete_course(
    course_id: UUID,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_courses)
):
    """
    Permanently delete an unpublished course nobody has studied.

    To take a course away from learners, unpublish it (PUT is_published=false).
    """
    await content_deletion.ensure_course_deletable(db, course_id)
    success = await CourseCRUD.delete_course(db, course_id)
    
    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Course not found"
        )
    await invalidate_course_caches()
    
    return ApiResponse(
        success=True,
        message="Course deleted successfully",
        data={"deleted": True, "course_id": str(course_id)}
    )


class LessonBulkReviewRequest(BaseModel):
    # Default: every lesson of the course still waiting for review.
    lesson_ids: list[UUID] | None = None


@router.post("/courses/{course_id}/lessons/review-bulk", response_model=ApiResponse[dict])
async def review_course_lessons(
    course_id: UUID,
    body: LessonBulkReviewRequest,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_courses),
):
    """Approve every waiting lesson that has nothing to confirm.

    A lesson with generator warnings is skipped, never acknowledged for the reviewer:
    those are confirmed one by one in the lesson editor.
    """
    if await CourseCRUD.get_course(db, course_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")
    query = select(Lesson).where(
        Lesson.course_id == course_id, Lesson.review_status == content_evidence.NEEDS_REVIEW
    )
    if body.lesson_ids is not None:
        query = query.where(Lesson.id.in_(body.lesson_ids))
    lessons = (await db.execute(query.order_by(Lesson.order_index))).scalars().all()
    approved: list[str] = []
    skipped: list[dict] = []
    for lesson in lessons:
        try:
            _approve_lesson(lesson, [], admin_user)
        except HTTPException as exc:
            details = getattr(exc, "details", None) or {}
            skipped.append(
                {
                    "lesson_id": str(lesson.id),
                    "title": lesson.title,
                    "reason": details.get("reason", "refused"),
                    "exercise_ids": details.get("exercise_ids", []),
                }
            )
        else:
            approved.append(str(lesson.id))
    await db.commit()
    return ApiResponse(
        success=True,
        message=f"{len(approved)} approved, {len(skipped)} skipped",
        data={"approved": approved, "skipped": skipped},
    )


# ============================================================================
# Unit Admin CRUD
# ============================================================================

@router.post("/units", response_model=ApiResponse[UnitResponse])
async def create_unit(
    unit: UnitCreate,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_courses)
):
    """
    Create a new unit within a course.
    
    Admin only endpoint.
    """
    # Verify course exists
    course = await CourseCRUD.get_course(db, unit.course_id)
    if not course:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Course not found"
        )
    
    new_unit = await UnitCRUD.create_unit(db, unit)
    
    return ApiResponse(
        success=True,
        message="Unit created successfully",
        data=UnitResponse.model_validate(new_unit)
    )


@router.put("/units/{unit_id}", response_model=ApiResponse[UnitResponse])
async def update_unit(
    unit_id: UUID,
    unit_update: UnitUpdate,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_courses)
):
    """
    Update an existing unit.
    
    Admin only endpoint.
    """
    updated_unit = await UnitCRUD.update_unit(db, unit_id, unit_update)
    
    if not updated_unit:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Unit not found"
        )
    
    return ApiResponse(
        success=True,
        message="Unit updated successfully",
        data=UnitResponse.model_validate(updated_unit)
    )


@router.delete("/units/{unit_id}", response_model=ApiResponse[dict])
async def delete_unit(
    unit_id: UUID,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_courses)
):
    """
    Delete a unit (cascade deletes lessons).
    
    Admin only endpoint.
    """
    await content_deletion.ensure_unit_deletable(db, unit_id)
    success = await UnitCRUD.delete_unit(db, unit_id)
    try:
        await bump_learner_views()
    except Exception:
        logging.getLogger(__name__).warning("Learner view invalidation failed", exc_info=True)
    
    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Unit not found"
        )
    
    return ApiResponse(
        success=True,
        message="Unit deleted successfully",
        data={"deleted": True, "unit_id": str(unit_id)}
    )


# ============================================================================
# Lesson Admin CRUD
# ============================================================================

@router.post("/lessons", response_model=ApiResponse[LessonResponse])
async def create_lesson(
    lesson: LessonCreate,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_courses)
):
    """
    Create a new lesson within a unit.
    
    Admin only endpoint.
    """
    # Verify unit exists
    unit = await UnitCRUD.get_unit(db, lesson.unit_id)
    if not unit:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Unit not found"
        )
    
    new_lesson = await LessonCRUD.create_lesson(db, lesson)
    try:
        await bump_learner_views()
    except Exception:
        logging.getLogger(__name__).warning("Learner view invalidation failed", exc_info=True)
    
    return ApiResponse(
        success=True,
        message="Lesson created successfully",
        data=LessonResponse.model_validate(new_lesson)
    )


@router.put("/lessons/{lesson_id}", response_model=ApiResponse[LessonResponse])
async def update_lesson(
    lesson_id: UUID,
    body: LessonSave,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_courses)
):
    """
    Update an existing lesson.

    Admin only endpoint.
    """
    updated_lesson = await _apply_lesson_update(
        db, lesson_id, _lesson_update_of(body), body.draft_id,
        expected_content_hash=body.expected_content_hash,
    )

    return ApiResponse(
        success=True,
        message="Lesson updated successfully",
        data=LessonResponse.model_validate(updated_lesson)
    )


@router.delete("/lessons/{lesson_id}", response_model=ApiResponse[dict])
async def delete_lesson(
    lesson_id: UUID,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_courses)
):
    """
    Delete a lesson.
    
    Admin only endpoint.
    """
    await content_deletion.ensure_lesson_deletable(db, lesson_id)
    success = await LessonCRUD.delete_lesson(db, lesson_id)
    try:
        await bump_learner_views()
    except Exception:
        logging.getLogger(__name__).warning("Learner view invalidation failed", exc_info=True)
    
    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Lesson not found"
        )
    
    return ApiResponse(
        success=True,
        message="Lesson deleted successfully",
        data={"deleted": True, "lesson_id": str(lesson_id)}
    )


@router.get("/lessons/{lesson_id}", response_model=ApiResponse[dict])
async def get_lesson_detail(
    lesson_id: UUID,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_courses)
):
    """Get a single lesson with full content/exercises (admin only)."""
    lesson = await LessonCRUD.get_lesson(db, lesson_id)
    if not lesson:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lesson not found")

    data = LessonDetailResponse.model_validate(lesson).model_dump()
    return ApiResponse(success=True, message="Lesson retrieved", data=data)


@router.put("/lessons/{lesson_id}/content", response_model=ApiResponse[dict])
async def update_lesson_content(
    lesson_id: UUID,
    payload: LessonSave,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_courses)
):
    """Update lesson exercises and estimated_minutes (admin only).

    Same write path as ``PUT /lessons/{id}``; kept as a separate route only
    because the admin dashboard's exercise editor calls this URL. It returns
    the full content so the editor can re-render from the saved state.
    """
    lesson = await _apply_lesson_update(
        db, lesson_id, _lesson_update_of(payload), payload.draft_id,
        expected_content_hash=payload.expected_content_hash,
        keep_other_content=True,
    )
    data = LessonDetailResponse.model_validate(lesson).model_dump()
    return ApiResponse(success=True, message="Lesson content updated", data=data)


class LessonReviewRequest(BaseModel):
    approve: bool = True
    # Exercises with a generator warning, each confirmed by the reviewer.
    acknowledged_exercise_ids: list[str] = []


def _approve_lesson(lesson: Lesson, acknowledged: list[str], admin_user: User) -> None:
    """Approve the lesson as it stands; refuses (409) before changing anything."""
    exercises = exercises_of(lesson.content)
    if not exercises:
        raise refusal(
            status.HTTP_409_CONFLICT, "A lesson without exercises cannot be approved", {"reason": "no_exercises"}
        )
    problems = [
        f"exercise {index + 1}: {problem}"
        for index, exercise in enumerate(exercises)
        for problem in exercise_shape_problems(exercise)
    ]
    if problems:
        raise refusal(
            status.HTTP_409_CONFLICT,
            "Cannot approve a lesson with invalid exercises: " + "; ".join(problems[:10]),
            {"reason": "invalid_exercises", "problems": problems},
        )
    pending = content_evidence.unacknowledged_flags(lesson.content, acknowledged)
    if pending:
        raise refusal(
            status.HTTP_409_CONFLICT,
            f"{len(pending)} exercises carry warnings that must be confirmed one by one",
            {"reason": "unacknowledged_flags", "exercise_ids": pending},
        )
    lesson.review_status = content_evidence.APPROVED
    lesson.reviewed_by = admin_user.id
    lesson.reviewed_at = datetime.now(timezone.utc)
    lesson.reviewed_content_hash = content_evidence.lesson_hash(lesson)


@router.post("/lessons/{lesson_id}/review", response_model=ApiResponse[dict])
async def review_lesson(
    lesson_id: UUID,
    body: LessonReviewRequest,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_courses),
):
    """Approve the lesson's exercises as they are now (bound to their hash), or withdraw approval."""
    lesson = await LessonCRUD.get_lesson(db, lesson_id)
    if not lesson:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lesson not found")

    if body.approve:
        _approve_lesson(lesson, body.acknowledged_exercise_ids, admin_user)
    else:
        lesson.review_status = content_evidence.NEEDS_REVIEW
        lesson.reviewed_by = None
        lesson.reviewed_at = None
        lesson.reviewed_content_hash = None
    await db.commit()
    return ApiResponse(
        success=True,
        message="Lesson approved" if body.approve else "Approval withdrawn",
        data={
            "lesson_id": str(lesson.id),
            "review_status": lesson.review_status,
            "reviewed_by": str(lesson.reviewed_by) if lesson.reviewed_by else None,
            "reviewed_at": lesson.reviewed_at.isoformat() if lesson.reviewed_at else None,
            "reviewed_content_hash": lesson.reviewed_content_hash,
        },
    )


def _unique_exercise_ids(exercises: list[dict], taken: set[str], lesson_id: UUID) -> dict[str, str]:
    """Give every generated exercise an id that collides with nothing already in the lesson
    (or in its unsaved drafts). Returns old -> new for the ids that changed."""
    seen = set(taken)
    renamed: dict[str, str] = {}
    counter = 1
    for exercise in exercises:
        if not exercise.get("id") or str(exercise["id"]) in seen:
            while f"ex_{lesson_id}_{counter}" in seen:
                counter += 1
            if exercise.get("id"):
                renamed[str(exercise["id"])] = f"ex_{lesson_id}_{counter}"
            exercise["id"] = f"ex_{lesson_id}_{counter}"
        seen.add(str(exercise["id"]))
    return renamed


def _rekey_verification(verification: Optional[dict], renamed: dict[str, str]) -> Optional[dict]:
    """Follow renamed exercise ids in a verification result (its per-exercise maps and dropped list)."""
    if not verification or not renamed:
        return verification
    rekeyed = dict(verification)
    rekeyed["exercises"] = {renamed.get(k, k): v for k, v in (verification.get("exercises") or {}).items()}
    if flags := verification.get("flags"):
        rekeyed["flags"] = {renamed.get(k, k): v for k, v in flags.items()}
    rekeyed["dropped"] = [renamed.get(str(d), d) for d in verification.get("dropped") or []]
    return rekeyed


@router.post("/lessons/{lesson_id}/generate-exercises", response_model=ApiResponse[dict])
async def generate_lesson_exercises_draft(
    lesson_id: UUID,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin_user: User = Depends(require_courses),
):
    """AI-draft 5 exercises for a lesson. Returns them without saving; the editor saves via PUT,
    sending back `draft_id` so the server attaches the evidence it holds for this draft."""
    lesson = await LessonCRUD.get_lesson(db, lesson_id)
    if not lesson:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lesson not found")
    course = await CourseCRUD.get_course(db, lesson.course_id)
    if course is not None and course.is_published:
        raise refusal(
            status.HTTP_409_CONFLICT,
            "AI-generated exercises cannot go into a published course — unpublish it first.",
            {"reason": "ai_content_in_published_course"},
        )
    unit = await UnitCRUD.get_unit(db, lesson.unit_id) if lesson.unit_id else None

    course_title = course.title if course else ""
    level = course.level if course else ""
    unit_title = unit.title if unit else ""
    lesson_title = lesson.title
    lesson_uuid = lesson.id
    admin_id = admin_user.id
    existing = (lesson.content or {}).get("exercises") if isinstance(lesson.content, dict) else None
    taken = {str(e["id"]) for e in existing or [] if isinstance(e, dict) and e.get("id")}
    unsaved = await db.execute(
        select(LessonGenerationDraft.provenance).where(
            LessonGenerationDraft.lesson_id == lesson_uuid,
            LessonGenerationDraft.expires_at > datetime.now(timezone.utc),
        )
    )
    for provenance in unsaved.scalars().all():
        taken |= set(((provenance or {}).get("verification") or {}).get("exercises") or {})
    # Nothing was written; release the pooled connection before the ~90s AI call.
    # ORM objects are expired after this, so only the locals above may be used.
    await db.rollback()

    try:
        exercises = await exercise_generation.generate_lesson_exercises(
            course_title=course_title,
            level=level,
            unit_title=unit_title,
            lesson_title=lesson_title,
            lesson_id=str(lesson_uuid),
        )
    except exercise_generation.ExerciseGenerationUnavailable:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI generation is not configured or the provider rejected the request",
        )
    except exercise_generation.ExerciseGenerationFailed:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="AI could not produce a valid lesson, try again",
        )

    renamed = _unique_exercise_ids(exercises, taken, lesson_uuid)
    exercises = exercise_generation.VerifiedExercises(
        exercises, _rekey_verification(getattr(exercises, "verification", None), renamed)
    )
    draft = LessonGenerationDraft(
        lesson_id=lesson_uuid,
        created_by=admin_id,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=DRAFT_TTL_HOURS),
        exercises_hash=content_evidence.draft_hash(list(exercises)),
        exercise_hashes=[content_evidence.exercise_hash(e) for e in exercises],
        provenance=exercise_generation.ai_provenance(exercises, origin="ai_admin_draft"),
    )
    db.add(draft)
    await db.execute(
        delete(LessonGenerationDraft).where(LessonGenerationDraft.expires_at <= datetime.now(timezone.utc))
    )
    await db.commit()
    return ApiResponse(
        success=True,
        message="Draft generated",
        data={
            "exercises": exercises,
            "verification": getattr(exercises, "verification", None),
            "draft_id": str(draft.id),
        },
    )
