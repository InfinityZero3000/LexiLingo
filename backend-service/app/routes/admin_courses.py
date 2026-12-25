"""Admin routes — courses, units, lessons, vocabulary, grammar, questions, test exams."""
import logging
import csv
from datetime import date, datetime, time, timedelta, timezone
import io
import json
import os
from pathlib import Path
from typing import List, Literal, Optional
from uuid import UUID

import anyio
from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from pydantic import BaseModel, Field
from pypdf import PdfReader
from sqlalchemy import delete, desc, func, insert, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients import ai_service_client
from app.core.learner_view_cache import bump_learner_views
from app.services.image_optimizer import optimize_image
from app.core.cache import invalidate_cache
from app.core.media_paths import MEDIA_DIR as _MEDIA_DIR
from app.core.config import settings
from app.core.database import get_db
from app.core.dependencies import require_permission, require_resource
from app.crud.course import CourseCRUD, LessonCRUD, UnitCRUD
from app.crud.course_category import CourseCategoryCRUD
from app.crud.vocabulary import USER_WORD_STATUS
from app.models.content import GrammarItem, QuestionItem, TestExam
from app.core.blank_contract import question_bank_problems
from app.core.content_hash import exercises_of
from app.core.refusal import refusal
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
from app.models.vocabulary import DifficultyLevel, PartOfSpeech, VocabularyItem, discovery_columns
from app.schemas.content import (
    GrammarCreate,
    GrammarResponse,
    GrammarUpdate,
    QuestionCreate,
    QuestionResponse,
    QuestionUpdate,
    TestExamCreate,
    TestExamResponse,
    TestExamUpdate,
)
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
from app.services.open_courses import adapters, quality
from app.services.vocabulary_provenance import invalidate_edited_provenance
from app.services.vocabulary_catalog import publish_user_card
from app.services.vocabulary_import_gate import import_gaps, translation_of
from app.services.vocabulary_translation import (
    LOCALES as IMPORT_LOCALES,
    missing_parts,
    real_definition,
    schedule_enrichment,
)
from app.services import (
    content_deletion,
    content_evidence,
    exercise_generation,
    level_exam_service,
    open_courses,
    question_bank_builder,
    question_review,
)
from app.services.admin_audit import record_admin_action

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


_MAX_IMPORT_BYTES = 10 * 1024 * 1024
_MAX_PDF_PAGES = 500
_MAX_PDF_TEXT_CHARS = 2_000_000


def _extract_pdf_text(content: bytes) -> str:
    pages = PdfReader(io.BytesIO(content)).pages
    if len(pages) > _MAX_PDF_PAGES:
        raise HTTPException(status_code=413, detail=f"PDF exceeds the {_MAX_PDF_PAGES}-page limit.")
    extracted: list[str] = []
    total_chars = 0
    for page in pages:
        text = page.extract_text() or ""
        total_chars += len(text)
        if total_chars > _MAX_PDF_TEXT_CHARS:
            raise HTTPException(status_code=413, detail="Extracted PDF text is too large.")
        extracted.append(text)
    return "\n".join(extracted)


async def _read_import_text(file: UploadFile, *, pdf_only: bool = False) -> str:
    suffix = Path(file.filename or "").suffix.lower()
    allowed = (".pdf",) if pdf_only else (".csv", ".pdf")
    if suffix not in allowed:
        detail = "Only PDF files are supported" if pdf_only else "Only CSV and PDF files are supported"
        raise HTTPException(status_code=400, detail=detail)

    content = await file.read(_MAX_IMPORT_BYTES + 1)
    if len(content) > _MAX_IMPORT_BYTES:
        raise HTTPException(status_code=413, detail="File too large. Maximum 10MB allowed.")
    if suffix == ".pdf":
        try:
            return await anyio.to_thread.run_sync(_extract_pdf_text, content)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Invalid PDF file") from exc
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=400, detail="CSV file must be UTF-8 encoded") from exc


async def _bulk_insert_rows(
    db: AsyncSession,
    model,
    rows: list[dict],
    *,
    conflict_columns: tuple[str, ...] = (),
) -> int:
    if not rows:
        return 0
    dialect = db.bind.dialect.name if db.bind else "postgresql"
    if conflict_columns and dialect == "postgresql":
        statement = pg_insert(model).values(rows).on_conflict_do_nothing(
            index_elements=list(conflict_columns)
        )
    elif conflict_columns and dialect == "sqlite":
        statement = sqlite_insert(model).values(rows).on_conflict_do_nothing(
            index_elements=list(conflict_columns)
        )
    else:
        statement = insert(model).values(rows)
    result = await db.execute(statement)
    return result.rowcount if result.rowcount is not None and result.rowcount >= 0 else len(rows)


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
    db: AsyncSession = Depends(get_db),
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
    db: AsyncSession = Depends(get_db),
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
    db: AsyncSession = Depends(get_db),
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
    db: AsyncSession = Depends(get_db),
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
    db: AsyncSession = Depends(get_db),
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
    db: AsyncSession = Depends(get_db),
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
    db: AsyncSession = Depends(get_db),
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


@router.get("/courses/open/catalog", response_model=ApiResponse[list[dict]])
async def open_course_catalog(
    db: AsyncSession = Depends(get_db),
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
    db: AsyncSession = Depends(get_db),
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
    db: AsyncSession = Depends(get_db),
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


class LessonBulkReviewRequest(BaseModel):
    # Default: every lesson of the course still waiting for review.
    lesson_ids: list[UUID] | None = None


@router.post("/courses/{course_id}/lessons/review-bulk", response_model=ApiResponse[dict])
async def review_course_lessons(
    course_id: UUID,
    body: LessonBulkReviewRequest,
    db: AsyncSession = Depends(get_db),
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


@router.post("/courses/bulk-import", response_model=ApiResponse[dict])
async def bulk_import_courses(
    payload: CourseBulkImportRequest,
    db: AsyncSession = Depends(get_db),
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


# ============================================================================
# Unit Admin CRUD
# ============================================================================

@router.post("/units", response_model=ApiResponse[UnitResponse])
async def create_unit(
    unit: UnitCreate,
    db: AsyncSession = Depends(get_db),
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
    db: AsyncSession = Depends(get_db),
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
    db: AsyncSession = Depends(get_db),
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
    db: AsyncSession = Depends(get_db),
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
    db: AsyncSession = Depends(get_db),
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
    db: AsyncSession = Depends(get_db),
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
    db: AsyncSession = Depends(get_db),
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
    db: AsyncSession = Depends(get_db),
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
    db: AsyncSession = Depends(get_db),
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
    db: AsyncSession = Depends(get_db),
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


async def _assert_word_free(
    db: AsyncSession,
    word: str,
    part_of_speech: PartOfSpeech,
    own_id: Optional[UUID] = None,
    definition: Optional[str] = None,
) -> None:
    """409 before the unique indexes turn a duplicate into a 500."""
    same_word = func.lower(VocabularyItem.word) == word.strip().lower()
    query = select(VocabularyItem.id).where(same_word, VocabularyItem.part_of_speech == part_of_speech)
    if own_id:
        query = query.where(VocabularyItem.id != own_id)
    if await db.scalar(query.limit(1)):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f'"{word}" already exists with this part of speech',
        )
    sense = real_definition(definition).lower()
    if not sense:
        return
    query = select(VocabularyItem.part_of_speech).where(
        same_word, func.lower(func.trim(VocabularyItem.definition)) == sense
    )
    if own_id:
        query = query.where(VocabularyItem.id != own_id)
    if twin := await db.scalar(query.limit(1)):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f'"{word}" already has this definition as a {twin.value}; edit that card instead',
        )


def _missing(vocab: VocabularyItem) -> list[str]:
    """What the card still lacks; the background translator fills translations."""
    gaps = missing_parts(real_definition(vocab.definition), vocab.translation, vocab.word)
    return gaps if vocab.pronunciation else [*gaps, "pronunciation"]


# ============================================================================
# Vocabulary Admin CRUD
# ============================================================================

class VocabularyListResponse(ApiResponse[List[dict]]):
    total: int = 0


@router.get("/vocabulary", response_model=VocabularyListResponse)
async def list_vocabulary(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    search: Optional[str] = Query(None, max_length=100),
    level: Optional[DifficultyLevel] = None,
    part_of_speech: Optional[PartOfSpeech] = None,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(require_content)
) -> VocabularyListResponse:
    """List vocabulary items, filtered by word/translation text, CEFR level, POS, and creation date, with the filtered total."""
    conditions = []
    if level is not None:
        conditions.append(VocabularyItem.difficulty_level == level)
    if part_of_speech is not None:
        conditions.append(VocabularyItem.part_of_speech == part_of_speech)
    if date_from is not None:
        conditions.append(VocabularyItem.created_at >= datetime.combine(date_from, time.min, tzinfo=timezone.utc))
    if date_to is not None:
        conditions.append(
            VocabularyItem.created_at < datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=timezone.utc)
        )
    term = (search or "").strip()
    if term:
        needle = term.lower()
        conditions.append(
            or_(
                func.lower(VocabularyItem.word).contains(needle, autoescape=True),
                func.lower(VocabularyItem.translation["vi"].as_string()).contains(needle, autoescape=True),
            )
        )
    total = await db.scalar(select(func.count()).select_from(VocabularyItem).where(*conditions)) or 0
    result = await db.execute(
        select(VocabularyItem)
        .where(*conditions)
        .order_by(VocabularyItem.word, VocabularyItem.id)
        .limit(limit)
        .offset(offset)
    )
    items = result.scalars().all()

    return VocabularyListResponse(
        success=True,
        message=f"Retrieved {len(items)} vocabulary items",
        total=total,
        data=[{
            "id": str(item.id),
            "word": item.word,
            "definition": getattr(item, "definition", None),
            "translation": item.translation,
            "part_of_speech": item.part_of_speech,
            "pronunciation": getattr(item, "pronunciation", None),
            "difficulty_level": item.difficulty_level,
            "created_at": item.created_at.isoformat() if getattr(item, "created_at", None) else None,
        } for item in items]
    )


@router.post("/vocabulary", response_model=ApiResponse[dict])
async def create_vocabulary(
    word: str,
    definition: str,
    translation: str = "",
    part_of_speech: PartOfSpeech = PartOfSpeech.NOUN,
    pronunciation: Optional[str] = None,
    difficulty_level: DifficultyLevel = DifficultyLevel.A1,
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(require_content)
):
    """
    Create a new vocabulary item.
    
    Args:
        word: The vocabulary word
        definition: English definition
        translation: Vietnamese translation
        part_of_speech: Part of speech (noun, verb, adjective, etc.)
        pronunciation: IPA pronunciation
        difficulty_level: CEFR level (A1, A2, B1, B2, C1, C2)
    
    Admin only endpoint.
    """
    await _assert_word_free(db, word, part_of_speech, definition=definition)
    vocab = VocabularyItem(
        word=word,
        definition=definition,
        translation={"vi": translation} if translation else {},
        part_of_speech=part_of_speech,
        pronunciation=pronunciation,
        difficulty_level=difficulty_level
    )
    db.add(vocab)
    await db.commit()
    await db.refresh(vocab)
    missing = _missing(vocab)
    if missing:
        await schedule_enrichment(vocab)

    return ApiResponse(
        success=True,
        message="Vocabulary created" + (f"; still missing: {', '.join(missing)}" if missing else ""),
        data={
            "id": str(vocab.id),
            "word": vocab.word,
            "definition": vocab.definition,
            "translation": vocab.translation,
            "missing": missing,
        }
    )


@router.delete("/vocabulary/{vocab_id}", response_model=ApiResponse[dict])
async def delete_vocabulary(
    vocab_id: UUID,
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(require_content)
):
    """
    Delete a vocabulary item.
    
    Admin only endpoint.
    """
    result = await db.execute(
        select(VocabularyItem).where(VocabularyItem.id == vocab_id)
    )
    vocab = result.scalar_one_or_none()
    
    if not vocab:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Vocabulary not found"
        )
    
    await content_deletion.ensure_vocabulary_deletable(db, vocab_id)
    await db.delete(vocab)
    await db.commit()
    
    return ApiResponse(
        success=True,
        message="Vocabulary deleted successfully",
        data={"deleted": True, "vocab_id": str(vocab_id)}
    )


@router.put("/vocabulary/{vocab_id}", response_model=ApiResponse[dict])
async def update_vocabulary(
    vocab_id: UUID,
    word: Optional[str] = None,
    definition: Optional[str] = None,
    translation: Optional[str] = None,
    part_of_speech: Optional[PartOfSpeech] = None,
    pronunciation: Optional[str] = None,
    difficulty_level: Optional[DifficultyLevel] = None,
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(require_content)
):
    """Update a vocabulary item."""
    result = await db.execute(
        select(VocabularyItem).where(VocabularyItem.id == vocab_id)
    )
    vocab = result.scalar_one_or_none()
    if not vocab:
        raise HTTPException(status_code=404, detail="Vocabulary not found")

    if word is not None or part_of_speech is not None or definition is not None:
        await _assert_word_free(
            db, word or vocab.word, part_of_speech or vocab.part_of_speech, vocab_id,
            definition if definition is not None else vocab.definition,
        )
    if word is not None: vocab.word = word
    if definition is not None:
        if definition != vocab.definition and isinstance(vocab.translation, dict):
            # The translated definitions describe the old wording; the
            # translate script refills them.
            vocab.translation = {k: v for k, v in vocab.translation.items() if k != "definitions"}
        vocab.definition = definition
    if translation is not None:
        # Merge: the other locales and examples live in the same dict.
        vocab.translation = {**(vocab.translation or {}), "vi": translation}
    if part_of_speech is not None: vocab.part_of_speech = part_of_speech
    if pronunciation is not None: vocab.pronunciation = pronunciation
    if difficulty_level is not None: vocab.difficulty_level = difficulty_level
    invalidate_edited_provenance(vocab)

    await db.commit()
    await db.refresh(vocab)
    
    return ApiResponse(
        success=True,
        message="Vocabulary updated successfully",
        data={
            "id": str(vocab.id),
            "word": vocab.word,
            "definition": vocab.definition,
            "translation": vocab.translation,
            "part_of_speech": vocab.part_of_speech,
            "difficulty_level": vocab.difficulty_level,
            "missing": _missing(vocab),
        }
    )


@router.post("/vocabulary/bulk-import", response_model=ApiResponse[dict])
async def bulk_import_vocabulary(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(require_content)
) -> ApiResponse[dict]:
    """
    Bulk import vocabulary from CSV, or a PDF holding CSV text. First row: headers.

    Columns: word, part_of_speech, difficulty_level, pronunciation, definition, example,
    translation (or vi), es, fr, ja, ko, zh, and definition_<locale> for the six locales.
    Only complete rows are imported (vocabulary_import_gate); every other row comes back in
    ``errors`` with what it lacks. A word already filed under that part of speech, or with
    that definition under another one, is skipped as a duplicate; a learner's private card is
    not one: the row takes it over and counts as imported.
    """
    text = await _read_import_text(file)
    reader = csv.DictReader(io.StringIO(text))

    skipped = 0
    errors: list[str] = []
    pending: dict[tuple[str, str], dict] = {}
    senses: dict[tuple[str, str], int] = {}

    for row_num, raw in enumerate(reader, start=2):
        cell = lambda name: (raw.get(name) or "").strip()  # noqa: E731
        # Not crud.normalize_word: it strips characters, and the gate must see them to refuse.
        word = " ".join(cell("word").lower().split())
        if not word:
            skipped += 1
            continue
        row = {
            "word": word,
            "pos": cell("part_of_speech").lower(),
            "level": cell("difficulty_level").upper(),
            "pronunciation": cell("pronunciation"),
            "definition": cell("definition"),
            "examples": [cell("example")] if cell("example") else [],
            "vi": cell("vi") or cell("translation"),
            **{loc: cell(loc) for loc in ("es", "fr", "ja", "ko", "zh")},
            "definitions": {loc: cell(f"definition_{loc}") for loc in IMPORT_LOCALES},
        }
        gaps = import_gaps(row)
        if gaps:
            errors.append(f"Row {row_num} ({word}): missing {', '.join(gaps)}")
            continue
        key = (word, row["pos"])
        sense = (word, row["definition"].lower())
        if key in pending or sense in senses:
            skipped += 1
            continue
        senses[sense] = row_num
        pending[key] = {
            "word": word,
            **discovery_columns(word),
            "definition": row["definition"],
            "translation": translation_of(row),
            "part_of_speech": PartOfSpeech(row["pos"]),
            "pronunciation": row["pronunciation"],
            "difficulty_level": DifficultyLevel(row["level"]),
        }

    rows = []
    published = 0
    if pending:
        filed = (
            await db.scalars(
                select(VocabularyItem)
                .where(func.lower(VocabularyItem.word).in_({key[0] for key in pending}))
                .order_by(VocabularyItem.id)
                .with_for_update()
            )
        ).all()
        by_pos = {(c.word.lower(), PartOfSpeech(c.part_of_speech).value): c for c in filed}
        by_sense = {(c.word.lower(), (c.definition or "").strip().lower()): c for c in filed}
        for (word, pos), value in pending.items():
            sense = (word, value["definition"].lower())
            card = by_sense.get(sense) or by_pos.get((word, pos))
            if card is None:
                rows.append(value)
                continue
            if card.content_status != USER_WORD_STATUS:
                skipped += 1
                continue
            # A learner's private card is not a catalogue duplicate: the complete row takes it over.
            by_sense.pop((word, (card.definition or "").strip().lower()), None)
            publish_user_card(
                card,
                definition=value["definition"],
                translation=value["translation"],
                level=value["difficulty_level"],
                pronunciation=value["pronunciation"],
                tags=None,
            )
            if (word, pos) not in by_pos:
                by_pos.pop((word, PartOfSpeech(card.part_of_speech).value), None)
                card.part_of_speech = value["part_of_speech"]
                by_pos[(word, pos)] = card
            by_sense[sense] = card
            await db.flush()
            published += 1
    created = published + await _bulk_insert_rows(
        db,
        VocabularyItem,
        rows,
        conflict_columns=("word", "part_of_speech"),
    )
    await db.commit()

    return ApiResponse(
        success=True,
        message=(
            f"Imported {created} words, skipped {skipped} duplicates"
            + (f", {len(errors)} incomplete rows not imported" if errors else "")
        ),
        data={
            "created": created,
            "skipped": skipped,
            "rejected": len(errors),
            "errors": errors[:50],
        }
    )


@router.post("/import/extract-pdf-text", response_model=ApiResponse[dict])
async def extract_pdf_text(
    file: UploadFile = File(...),
    admin_user: User = Depends(require_content),
) -> ApiResponse[dict]:
    """Extract text from a PDF for the existing course text parser."""
    text = await _read_import_text(file, pdf_only=True)

    return ApiResponse(success=True, message="PDF text extracted", data={"text": text})


# ============================================================================
# Admin Image Upload
# ============================================================================

_IMAGE_SIGNATURES: tuple[tuple[bytes, str], ...] = (
    (b"\x89PNG\r\n\x1a\n", ".png"),
    (b"\xff\xd8\xff", ".jpg"),
)


def _sniff_image_extension(contents: bytes) -> str | None:
    for magic, ext in _IMAGE_SIGNATURES:
        if contents.startswith(magic):
            return ext
    if contents[:4] == b"RIFF" and contents[8:12] == b"WEBP":
        return ".webp"
    return None


async def _save_uploaded_image(file: UploadFile, subdir: str) -> tuple[str, str]:
    """Validate and store an admin image upload; returns (relative url path, filename)."""
    allowed_types = ["image/png", "image/jpeg", "image/webp"]
    if file.content_type not in allowed_types:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid file type: {file.content_type}. Allowed: {', '.join(allowed_types)}"
        )

    contents = await file.read()
    if len(contents) > 2 * 1024 * 1024:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File too large. Maximum 2MB allowed."
        )

    # The content type is whatever the client claimed; the bytes decide what is stored.
    extension = _sniff_image_extension(contents)
    if extension is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File content is not a PNG, JPEG or WEBP image.",
        )

    contents, extension = await anyio.to_thread.run_sync(optimize_image, contents, extension)

    if os.path.isdir(_MEDIA_DIR):
        target_dir = _MEDIA_DIR / subdir
        url_prefix = f"/media/{subdir}"
    else:
        target_dir = Path(__file__).resolve().parent.parent.parent / "static" / subdir
        url_prefix = f"/static/{subdir}"
    target_dir.mkdir(parents=True, exist_ok=True)

    import uuid
    filepath = target_dir / f"{uuid.uuid4().hex}{extension}"
    filepath.write_bytes(contents)
    return f"{url_prefix}/{filepath.name}", filepath.name


def _public_media_url(request: Request, path: str) -> str:
    origin = settings.MEDIA_PUBLIC_BASE_URL.rstrip("/") or str(request.base_url).rstrip("/")
    return f"{origin}{path}"


@router.post("/upload/badge", response_model=ApiResponse[dict])
async def upload_badge_image(
    file: UploadFile = File(...),
    admin_user: User = Depends(require_badge_upload)
):
    """Upload a badge image (PNG, JPG, WEBP, up to 2MB); returns its relative URL path."""
    url, filename = await _save_uploaded_image(file, "badges")
    return ApiResponse(
        success=True,
        message="Badge image uploaded successfully",
        data={"url": url, "filename": filename},
    )


@router.post("/upload/banner", response_model=ApiResponse[dict])
async def upload_banner_image(
    request: Request,
    file: UploadFile = File(...),
    admin_user: User = Depends(require_resource("banners")),
) -> ApiResponse[dict]:
    """Upload a banner image; the URL is absolute because the app renders it without a base URL."""
    path, filename = await _save_uploaded_image(file, "banners")
    return ApiResponse(
        success=True,
        message="Banner image uploaded successfully",
        data={"url": _public_media_url(request, path), "filename": filename},
    )


COURSE_IMAGE_SUBDIRS: dict[str, str] = {
    "thumbnail": "courses",
    "unit": "units",
    "exercise": "exercises",
}


@router.post("/upload/course-image", response_model=ApiResponse[dict])
async def upload_course_image(
    request: Request,
    kind: str = Query("thumbnail", pattern="^(thumbnail|unit|exercise)$"),
    file: UploadFile = File(...),
    admin_user: User = Depends(require_courses),
) -> ApiResponse[dict]:
    """Upload a course thumbnail, unit icon or exercise image; returns an absolute URL."""
    path, filename = await _save_uploaded_image(file, COURSE_IMAGE_SUBDIRS[kind])
    return ApiResponse(
        success=True,
        message="Image uploaded successfully",
        data={"url": _public_media_url(request, path), "filename": filename},
    )


@router.post("/upload/shop-icon", response_model=ApiResponse[dict])
async def upload_shop_icon(
    request: Request,
    file: UploadFile = File(...),
    admin_user: User = Depends(require_resource("shop")),
) -> ApiResponse[dict]:
    """Upload a shop item icon; avatar items render it as a network image, so the URL is absolute."""
    path, filename = await _save_uploaded_image(file, "shop")
    return ApiResponse(
        success=True,
        message="Shop icon uploaded successfully",
        data={"url": _public_media_url(request, path), "filename": filename},
    )


# ============================================================================
# Grammar Admin CRUD
# ============================================================================

@router.get("/grammar", response_model=ApiResponse[List[GrammarResponse]])
async def list_grammar_admin(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(require_content)
):
    result = await db.execute(
        select(GrammarItem).order_by(GrammarItem.created_at.desc()).limit(limit).offset(offset)
    )
    items = result.scalars().all()
    return ApiResponse(
        success=True,
        message=f"Retrieved {len(items)} grammar items",
        data=[GrammarResponse.model_validate(item) for item in items]
    )


@router.post("/grammar", response_model=ApiResponse[GrammarResponse])
async def create_grammar_admin(
    payload: GrammarCreate,
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(require_content)
):
    item = GrammarItem(
        title=payload.title,
        level=payload.level,
        topic=payload.topic,
        summary=payload.summary,
        content=payload.content,
        examples=payload.examples,
        tags=payload.tags,
        is_active=payload.is_active,
    )
    db.add(item)
    await db.commit()
    await db.refresh(item)
    return ApiResponse(success=True, message="Grammar created", data=GrammarResponse.model_validate(item))


@router.put("/grammar/{grammar_id}", response_model=ApiResponse[GrammarResponse])
async def update_grammar_admin(
    grammar_id: UUID,
    payload: GrammarUpdate,
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(require_content)
):
    result = await db.execute(select(GrammarItem).where(GrammarItem.id == grammar_id))
    item = result.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="Grammar item not found")

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(item, field, value)

    await db.commit()
    await db.refresh(item)
    return ApiResponse(success=True, message="Grammar updated", data=GrammarResponse.model_validate(item))


@router.delete("/grammar/{grammar_id}", response_model=ApiResponse[dict])
async def delete_grammar_admin(
    grammar_id: UUID,
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(require_content)
):
    result = await db.execute(select(GrammarItem).where(GrammarItem.id == grammar_id))
    item = result.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="Grammar item not found")
    await content_deletion.ensure_grammar_deletable(db, grammar_id)
    await db.delete(item)
    await db.commit()
    return ApiResponse(success=True, message="Grammar deleted", data={"deleted": True, "grammar_id": str(grammar_id)})


@router.post("/grammar/bulk-import", response_model=ApiResponse[dict])
async def bulk_import_grammar(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(require_content)
) -> ApiResponse[dict]:
    """
    Bulk import grammar rules from CSV or PDF containing CSV-formatted text.

    CSV format: title,level,topic,summary,content,tags
    tags is a ';'-separated list. First row must be headers.
    """
    text = await _read_import_text(file)
    reader = csv.DictReader(io.StringIO(text))

    skipped = 0
    errors = []
    pending: dict[str, dict] = {}

    for row_num, row in enumerate(reader, start=2):
        title = (row.get("title") or "").strip()
        content_text = (row.get("content") or "").strip()

        if not title or not content_text:
            skipped += 1
            continue

        if title in pending:
            skipped += 1
            continue

        try:
            tags = [t.strip() for t in (row.get("tags") or "").split(";") if t.strip()]
            item = {
                "title": title,
                "level": (row.get("level") or "A1").strip() or "A1",
                "topic": (row.get("topic") or "").strip() or None,
                "summary": (row.get("summary") or "").strip() or None,
                "content": content_text,
                "tags": tags or None,
            }
            item["level"] = GrammarCreate(**item).level
            pending[title] = item
        except Exception as e:
            errors.append(f"Row {row_num}: {str(e)}")

    existing = set(
        await db.scalars(select(GrammarItem.title).where(GrammarItem.title.in_(pending)))
    ) if pending else set()
    skipped += len(existing)
    created = await _bulk_insert_rows(
        db,
        GrammarItem,
        [value for key, value in pending.items() if key not in existing],
    )
    await db.commit()

    return ApiResponse(
        success=True,
        message=f"Imported {created} grammar rules, skipped {skipped} duplicates/blank rows",
        data={"created": created, "skipped": skipped, "errors": errors[:10]}
    )


# ============================================================================
# Question Bank Admin CRUD
# ============================================================================

async def _require_grammar(db: AsyncSession, grammar_id: Optional[UUID]) -> None:
    if grammar_id is not None and await db.get(GrammarItem, grammar_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grammar item not found")


@router.get("/questions", response_model=ApiResponse[List[QuestionResponse]])
async def list_questions_admin(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    level: Optional[str] = Query(None, max_length=20),
    q: Optional[str] = Query(None, max_length=200),
    question_type: Optional[str] = Query(None, max_length=50),
    review_state: Optional[Literal["needs_review", "approved", "rejected", "human"]] = Query(None),
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(require_content)
):
    stmt = select(QuestionItem)
    if review_state == "human":
        stmt = stmt.where(QuestionItem.review_state.is_(None))
    elif review_state:
        stmt = stmt.where(QuestionItem.review_state == review_state)
    if level and level.strip():
        stmt = stmt.where(QuestionItem.difficulty_level == level.strip().upper())
    if q and q.strip():
        stmt = stmt.where(QuestionItem.prompt.ilike(f"%{q.strip()}%"))
    if question_type and question_type.strip():
        stmt = stmt.where(QuestionItem.question_type == question_type.strip())
    result = await db.execute(
        stmt.order_by(QuestionItem.created_at.desc()).limit(limit).offset(offset)
    )
    items = result.scalars().all()
    return ApiResponse(
        success=True,
        message=f"Retrieved {len(items)} questions",
        data=[QuestionResponse.model_validate(item) for item in items]
    )


@router.post("/questions", response_model=ApiResponse[QuestionResponse])
async def create_question_admin(
    payload: QuestionCreate,
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(require_content)
):
    await _require_grammar(db, payload.grammar_id)
    item = QuestionItem(
        prompt=payload.prompt,
        question_type=payload.question_type,
        options=payload.options,
        answer=payload.answer,
        explanation=payload.explanation,
        difficulty_level=payload.difficulty_level,
        tags=payload.tags,
        grammar_id=payload.grammar_id,
        is_active=payload.is_active,
    )
    db.add(item)
    await db.commit()
    await db.refresh(item)
    return ApiResponse(success=True, message="Question created", data=QuestionResponse.model_validate(item))


@router.put("/questions/{question_id}", response_model=ApiResponse[QuestionResponse])
async def update_question_admin(
    question_id: UUID,
    payload: QuestionUpdate,
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(require_content)
):
    result = await db.execute(select(QuestionItem).where(QuestionItem.id == question_id))
    item = result.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="Question not found")

    await _require_grammar(db, payload.grammar_id)
    changes = payload.model_dump(exclude_unset=True)
    problems = question_bank_problems(
        changes.get("prompt", item.prompt),
        changes.get("question_type", item.question_type),
        changes.get("options", item.options),
        changes.get("answer", item.answer),
    )
    if problems:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Invalid question: " + "; ".join(problems),
        )
    if changes.get("is_active") is True and not question_review.activation_allowed(item, changes):
        raise refusal(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "An AI-drafted question can be switched on only after a reviewer approved this exact text",
            {"reason": "needs_review", "review_state": item.review_state},
        )
    for field, value in changes.items():
        setattr(item, field, value)
    withdrawn = question_review.withdraw_if_edited(item)

    await db.commit()
    await db.refresh(item)
    return ApiResponse(
        success=True,
        message="Question updated; its approval was withdrawn" if withdrawn else "Question updated",
        data=QuestionResponse.model_validate(item),
    )


class QuestionReviewRequest(BaseModel):
    decision: Literal["approve", "reject"]
    reason: Optional[str] = Field(None, max_length=1000)
    # The `content_hash` the reviewer was shown; approval is refused if the text changed since.
    expected_hash: Optional[str] = Field(None, max_length=128)


@router.post("/questions/{question_id}/review", response_model=ApiResponse[QuestionResponse])
async def review_question_admin(
    question_id: UUID,
    payload: QuestionReviewRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(require_content),
):
    """Approve or reject an AI-drafted question. Approval re-runs the item rules,
    stamps the hash of the text approved and switches the question on; any later edit
    to that text withdraws it. A human-written question has nothing to review."""
    item = await db.get(QuestionItem, question_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Question not found")
    if not question_review.is_ai(item):
        raise refusal(
            status.HTTP_409_CONFLICT, "Only an AI-drafted question is reviewed", {"reason": "not_ai_drafted"}
        )
    reason = (payload.reason or "").strip()
    warnings: list[str] = []
    if payload.decision == "reject":
        if len(reason) < question_review.REJECT_REASON_MIN_CHARS:
            raise refusal(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                f"A rejection needs a reason of at least {question_review.REJECT_REASON_MIN_CHARS} characters",
                {"reason": "reason_required"},
            )
    else:
        if payload.expected_hash != question_review.question_hash(item):
            raise refusal(
                status.HTTP_409_CONFLICT,
                "The question changed since it was shown; reload it and review again",
                {"reason": "content_changed"},
            )
        if not level_exam_service.is_gradable(item):
            raise refusal(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "The server cannot grade this question with certainty",
                {"reason": "not_gradable"},
            )
        results = await ai_service_client.content_lint(
            item.difficulty_level, [question_bank_builder.lint_exercise(item)]
        )
        if not results:
            raise refusal(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "The item-rules service did not answer; nothing was approved",
                {"reason": "lint_unavailable"},
            )
        if results[0]["blocking"]:
            raise refusal(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "The item rules block this question: " + "; ".join(results[0]["blocking"]),
                {"reason": "lint_blocking", "blocking": results[0]["blocking"]},
            )
        warnings = list(results[0]["warnings"])

    question_review.apply_review(
        item,
        decision=payload.decision,
        reviewer_id=str(admin_user.id),
        reason=reason or None,
        now=datetime.now(timezone.utc),
        warnings=warnings,
    )
    record_admin_action(
        db,
        admin_user,
        f"question_{payload.decision}",
        "question_bank",
        question_id,
        {"decision": payload.decision, "reason": reason or None, "hash": question_review.question_hash(item)},
        request,
    )
    await db.commit()
    await db.refresh(item)
    return ApiResponse(success=True, message="Question approved" if payload.decision == "approve" else "Question rejected", data=QuestionResponse.model_validate(item))


@router.delete("/questions/{question_id}", response_model=ApiResponse[dict])
async def delete_question_admin(
    question_id: UUID,
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(require_content)
):
    result = await db.execute(select(QuestionItem).where(QuestionItem.id == question_id))
    item = result.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="Question not found")
    await content_deletion.ensure_question_deletable(db, question_id)
    await db.delete(item)
    await db.commit()
    return ApiResponse(success=True, message="Question deleted", data={"deleted": True, "question_id": str(question_id)})


@router.post("/questions/bulk-import", response_model=ApiResponse[dict])
async def bulk_import_questions(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(require_content)
) -> ApiResponse[dict]:
    """
    Bulk import questions from CSV or PDF containing CSV-formatted text.

    CSV format: prompt,question_type,difficulty_level,options,answer,explanation,tags
    options/answer are JSON (quote the cell, e.g. "[""A"",""B""]"). tags is ';'-separated.
    First row must be headers.
    """
    text = await _read_import_text(file)
    reader = csv.DictReader(io.StringIO(text))

    skipped = 0
    errors = []
    rows: list[dict] = []
    seen_rows: set[str] = set()

    for row_num, row in enumerate(reader, start=2):
        prompt = (row.get("prompt") or "").strip()
        if not prompt:
            skipped += 1
            continue

        try:
            options_raw = (row.get("options") or "").strip()
            answer_raw = (row.get("answer") or "").strip()
            tags = [t.strip() for t in (row.get("tags") or "").split(";") if t.strip()]
            parsed_row = {
                "prompt": prompt,
                "question_type": (row.get("question_type") or "mcq").strip() or "mcq",
                "difficulty_level": (row.get("difficulty_level") or "A1").strip() or "A1",
                "options": json.loads(options_raw) if options_raw else None,
                "answer": json.loads(answer_raw) if answer_raw else None,
                "explanation": (row.get("explanation") or "").strip() or None,
                "tags": tags or None,
            }
            parsed_row["difficulty_level"] = QuestionCreate(**parsed_row).difficulty_level
            signature = json.dumps(parsed_row, sort_keys=True)
            if signature in seen_rows:
                skipped += 1
                continue
            seen_rows.add(signature)
            rows.append(parsed_row)
        except Exception as e:
            errors.append(f"Row {row_num}: {str(e)}")

    # A file can carry anything, model output included, so an imported question goes
    # through the same review gate as an AI draft before the level exam may draw it.
    imported_at = datetime.now(timezone.utc).isoformat()
    for parsed_row in rows:
        parsed_row.update(
            is_active=False,
            review_state=question_review.NEEDS_REVIEW,
            provenance={"origin": "csv_import", "imported_by": str(admin_user.id),
                        "imported_at": imported_at, "source_file": file.filename},
        )
    created = await _bulk_insert_rows(db, QuestionItem, rows)
    await db.commit()

    return ApiResponse(
        success=True,
        message=f"Imported {created} questions for review, skipped {skipped} blank rows",
        data={"created": created, "skipped": skipped, "errors": errors[:10]}
    )


# ============================================================================
# Test Exam Admin CRUD
# ============================================================================

@router.get("/test-exams", response_model=ApiResponse[List[TestExamResponse]])
async def list_test_exams_admin(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(require_content)
):
    result = await db.execute(
        select(TestExam).order_by(TestExam.created_at.desc()).limit(limit).offset(offset)
    )
    items = result.scalars().all()
    return ApiResponse(
        success=True,
        message=f"Retrieved {len(items)} test exams",
        data=[TestExamResponse.model_validate(item) for item in items]
    )


@router.post("/test-exams", response_model=ApiResponse[TestExamResponse])
async def create_test_exam_admin(
    payload: TestExamCreate,
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(require_content)
):
    item = TestExam(
        title=payload.title,
        description=payload.description,
        level=payload.level,
        duration_minutes=payload.duration_minutes,
        passing_score=payload.passing_score,
        question_ids=[str(q) for q in payload.question_ids] if payload.question_ids else None,
        is_published=payload.is_published,
    )
    db.add(item)
    await db.commit()
    await db.refresh(item)
    return ApiResponse(success=True, message="Test exam created", data=TestExamResponse.model_validate(item))


@router.put("/test-exams/{test_exam_id}", response_model=ApiResponse[TestExamResponse])
async def update_test_exam_admin(
    test_exam_id: UUID,
    payload: TestExamUpdate,
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(require_content)
):
    result = await db.execute(select(TestExam).where(TestExam.id == test_exam_id))
    item = result.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="Test exam not found")

    update_data = payload.model_dump(exclude_unset=True)
    if "question_ids" in update_data and update_data["question_ids"] is not None:
        update_data["question_ids"] = [str(q) for q in update_data["question_ids"]]
    for field, value in update_data.items():
        setattr(item, field, value)

    await db.commit()
    await db.refresh(item)
    return ApiResponse(success=True, message="Test exam updated", data=TestExamResponse.model_validate(item))


@router.delete("/test-exams/{test_exam_id}", response_model=ApiResponse[dict])
async def delete_test_exam_admin(
    test_exam_id: UUID,
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(require_content)
):
    result = await db.execute(select(TestExam).where(TestExam.id == test_exam_id))
    item = result.scalar_one_or_none()
    if not item:
        raise HTTPException(status_code=404, detail="Test exam not found")
    await db.delete(item)
    await db.commit()
    return ApiResponse(success=True, message="Test exam deleted", data={"deleted": True, "test_exam_id": str(test_exam_id)})


@router.post("/test-exams/bulk-import", response_model=ApiResponse[dict])
async def bulk_import_test_exams(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(require_content)
) -> ApiResponse[dict]:
    """
    Bulk import test exams from CSV or PDF containing CSV-formatted text.

    CSV format: title,description,level,duration_minutes,passing_score,question_ids,is_published
    question_ids is a ';'-separated list of question UUIDs. First row must be headers.
    """
    text = await _read_import_text(file)
    reader = csv.DictReader(io.StringIO(text))

    skipped = 0
    errors = []
    pending: dict[str, dict] = {}

    for row_num, row in enumerate(reader, start=2):
        title = (row.get("title") or "").strip()
        if not title:
            skipped += 1
            continue

        if title in pending:
            skipped += 1
            continue

        try:
            question_ids = [q.strip() for q in (row.get("question_ids") or "").split(";") if q.strip()]
            published_raw = (row.get("is_published") or "").strip().lower()
            item = {
                "title": title,
                "description": (row.get("description") or "").strip() or None,
                "level": (row.get("level") or "A1").strip() or "A1",
                "duration_minutes": int(row.get("duration_minutes") or 20),
                "passing_score": int(row.get("passing_score") or 70),
                "question_ids": question_ids or None,
                "is_published": published_raw in ("true", "1", "yes", "có"),
            }
            item["level"] = TestExamCreate(**item).level
            pending[title] = item
        except Exception as e:
            errors.append(f"Row {row_num}: {str(e)}")

    existing = set(
        await db.scalars(select(TestExam.title).where(TestExam.title.in_(pending)))
    ) if pending else set()
    skipped += len(existing)
    created = await _bulk_insert_rows(
        db,
        TestExam,
        [value for key, value in pending.items() if key not in existing],
    )
    await db.commit()

    return ApiResponse(
        success=True,
        message=f"Imported {created} test exams, skipped {skipped} duplicates/blank rows",
        data={"created": created, "skipped": skipped, "errors": errors[:10]}
    )
