"""Admin-only API for CEFR content-agent jobs."""

from __future__ import annotations

import json
import logging
import uuid
from datetime import UTC, datetime, timedelta

import httpx
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from app.core.celery_app import celery_app
from app.core.config import settings
from app.core.database import get_db
from app.core.dependencies import _get_user_role_level, require_resource
from app.models.content_agent import ContentAgentUpload
from app.models.course import repaired_shape_problems
from app.models.rbac import AuditLog
from app.models.user import User
from app.schemas.content_agent import (
    ContentAgentJobCreate,
    ContentAgentJobResponse,
    ContentAgentRecordUpdate,
    ContentAgentSuggestWords,
    ContentAgentUploadResponse,
    ExerciseArtifact,
    SourceSnapshotDescriptor,
)
from app.schemas.response import ApiResponse
from app.services.content_agent_apply import ContentAgentApplyService
from app.services.content_agent_client import ContentAgentClient
from app.services.content_agent_jobs import ContentAgentJobService
from app.services.content_agent_sources import (
    SourceResolutionError,
    canonicalize_sources,
    get_source_catalog,
    require_labelled_source,
    resolve_snapshots,
)
from app.services.content_agent_uploads import (
    MAX_UPLOAD_BYTES,
    detect_upload_format,
    parse_content_upload,
)
from app.services.content_agent_validation import (
    _has_production,
    gate_error_lines,
    validate_artifact,
)
from app.tasks.content_agent import run_content_agent

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/admin/content-agent", tags=["Content Agent"])


def _require_enabled() -> None:
    if not settings.CONTENT_AGENT_ENABLED:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Content agent is disabled",
        )
    if not settings.CONTENT_AGENT_SERVICE_TOKEN.strip():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Content agent service token is not configured",
        )


def _job_response(job) -> ContentAgentJobResponse:
    return ContentAgentJobResponse.model_validate(job)


def _audit(
    db: AsyncSession,
    *,
    admin: User,
    action: str,
    resource_id: uuid.UUID,
    details: dict,
) -> None:
    db.add(
        AuditLog(
            user_id=admin.id,
            action=action,
            resource_type="content_agent_job",
            resource_id=str(resource_id),
            details=json.dumps(details, sort_keys=True),
        )
    )


def _enqueue(job) -> None:
    result = run_content_agent.delay(str(job.id))
    job.celery_task_id = result.id


@router.post(
    "/uploads",
    response_model=ApiResponse[ContentAgentUploadResponse],
    status_code=status.HTTP_201_CREATED,
)
async def upload_source_file(
    file: UploadFile = File(...),
    rights_confirmed: bool = Query(
        default=False,
        description=(
            "Must be true to attest that the uploader has rights to use "
            "this content in LexiLingo. Uploads without attestation cannot "
            "be used in content-agent jobs."
        ),
    ),
    db: AsyncSession = Depends(get_db, scope="function"),
    admin: User = Depends(require_resource("content_agent")),
):
    _require_enabled()
    if not rights_confirmed:
        raise HTTPException(
            status_code=422,
            detail="Upload rights attestation is required",
        )
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    await file.close()
    try:
        upload_format = detect_upload_format(file.filename or "upload", content)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    allowed_types_by_format = {
        "csv": {"text/csv", "application/csv", "application/octet-stream"},
        "json": {"application/json", "text/json", "application/octet-stream"},
    }
    if file.content_type is not None and file.content_type not in (
        allowed_types_by_format[upload_format]
    ):
        raise HTTPException(status_code=415, detail="Unsupported upload MIME type")
    try:
        parsed = parse_content_upload(
            file.filename or "upload",
            content,
            rights_confirmed=rights_confirmed,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    if parsed.errors:
        raise HTTPException(
            status_code=422,
            detail={"message": "Upload contains invalid rows", "errors": parsed.errors},
        )

    upload = ContentAgentUpload(
        uploaded_by_id=admin.id,
        filename=parsed.filename,
        checksum=parsed.checksum,
        row_count=len(parsed.records),
        schema_version=parsed.schema_version,
        records=parsed.records,
        expires_at=datetime.now(UTC)
        + timedelta(days=settings.CONTENT_AGENT_UPLOAD_TTL_DAYS),
        rights_confirmed=parsed.rights_confirmed,
        rights_confirmed_at=parsed.rights_confirmed_at,
        uploader_id=admin.id,
    )
    db.add(upload)
    await db.flush()
    return ApiResponse(
        message="Upload validated",
        data=ContentAgentUploadResponse.model_validate(upload),
    )


@router.get(
    "/sources",
    response_model=ApiResponse[list[SourceSnapshotDescriptor]],
)
async def list_sources(
    _: User = Depends(require_resource("content_agent")),
):
    _require_enabled()
    try:
        catalog = await get_source_catalog(ContentAgentClient())
        descriptors = [
            SourceSnapshotDescriptor.model_validate(entry)
            for entry in catalog
        ]
    except Exception as exc:
        logger.warning("Could not load content-agent source catalog", exc_info=True)
        raise HTTPException(
            status_code=503,
            detail="Content-agent source catalog is unavailable",
        ) from exc
    return ApiResponse(data=descriptors)


async def _usable_upload(
    db: AsyncSession, upload_id: uuid.UUID, admin: User
) -> ContentAgentUpload:
    upload = await db.get(ContentAgentUpload, upload_id)
    if upload is None or upload.uploaded_by_id != admin.id:
        raise HTTPException(status_code=404, detail="Upload not found")
    if upload.expires_at <= datetime.now(UTC):
        raise HTTPException(status_code=410, detail="Upload has expired")
    if not upload.rights_confirmed:
        raise HTTPException(
            status_code=422,
            detail="Upload rights attestation is required",
        )
    return upload


async def _pin_sources(sources: list[str]) -> tuple[list[str], list[dict]]:
    canonical_sources = canonicalize_sources(sources)
    real_sources = [
        source for source in canonical_sources if source != "admin_upload"
    ]
    try:
        require_labelled_source(canonical_sources)
        catalog = (
            await get_source_catalog(ContentAgentClient())
            if real_sources
            else []
        )
        return canonical_sources, resolve_snapshots(canonical_sources, catalog)
    except SourceResolutionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        logger.warning("Could not resolve content-agent sources", exc_info=True)
        raise HTTPException(
            status_code=503,
            detail="Content-agent source catalog is unavailable",
        ) from exc


@router.post("/suggest-words", response_model=ApiResponse[dict])
async def suggest_words(
    payload: ContentAgentSuggestWords,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin: User = Depends(require_resource("content_agent")),
):
    """Level words closest to the topic, for the admin to edit before creating a job."""
    _require_enabled()
    sources, pinned = await _pin_sources(payload.sources)
    records: list[dict] = []
    if payload.upload_id is not None and "admin_upload" in sources:
        records = list((await _usable_upload(db, payload.upload_id, admin)).records)
    try:
        suggestions = await ContentAgentClient().suggest_words(
            {
                "level": payload.level,
                "topic_focus": payload.topic_focus,
                "count": payload.count,
                "confidence_threshold": payload.confidence_threshold,
                "records": records,
                "snapshots": [
                    {
                        key: snapshot[key]
                        for key in ("source_id", "source_version", "snapshot_id")
                    }
                    for snapshot in pinned
                ],
            }
        )
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 422:
            detail = exc.response.json().get("detail")
            raise HTTPException(status_code=422, detail=str(detail)[:500]) from exc
        logger.warning("Word suggestion failed", exc_info=True)
        raise HTTPException(status_code=503, detail="Word suggestion is unavailable") from exc
    except httpx.HTTPError as exc:
        logger.warning("Word suggestion failed", exc_info=True)
        raise HTTPException(status_code=503, detail="Word suggestion is unavailable") from exc
    return ApiResponse(data=suggestions)


@router.post(
    "/jobs",
    response_model=ApiResponse[ContentAgentJobResponse],
    status_code=status.HTTP_202_ACCEPTED,
)
async def create_job(
    payload: ContentAgentJobCreate,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin: User = Depends(require_resource("content_agent")),
):
    _require_enabled()
    active_count = await ContentAgentJobService.count_active_by_requester(db, admin.id)
    if active_count >= settings.CONTENT_AGENT_MAX_ACTIVE_JOBS_PER_ADMIN:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                f"You already have {active_count} active content-agent jobs. "
                "Wait for existing jobs to complete before creating more."
            ),
        )
    if payload.upload_id is not None:
        await _usable_upload(db, payload.upload_id, admin)
    canonical_sources, pinned_snapshots = await _pin_sources(payload.sources)
    resolved_payload = ContentAgentJobCreate.model_validate(
        {
            **payload.model_dump(mode="json"),
            "sources": canonical_sources,
            "pinned_snapshots": pinned_snapshots,
            "source_ids": [
                snapshot["snapshot_id"] for snapshot in pinned_snapshots
            ],
        }
    )
    try:
        job = await ContentAgentJobService.create(
            db, requested_by_id=admin.id, config=resolved_payload
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    _audit(
        db,
        admin=admin,
        action="create",
        resource_id=job.id,
        details={"config": resolved_payload.model_dump(mode="json")},
    )
    await db.commit()
    try:
        _enqueue(job)
        await db.commit()
    except Exception:
        await ContentAgentJobService.fail(
            db, job, "Could not enqueue content-agent job"
        )
        await db.commit()
        logger.exception("Could not enqueue content-agent job")
        raise HTTPException(status_code=503, detail="Content-agent worker unavailable")
    return ApiResponse(message="Content-agent job queued", data=_job_response(job))


@router.get("/jobs", response_model=ApiResponse[list[ContentAgentJobResponse]])
async def list_jobs(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db, scope="function"),
    _: User = Depends(require_resource("content_agent")),
):
    jobs = await ContentAgentJobService.list(db, limit=limit, offset=offset)
    return ApiResponse(data=[_job_response(job) for job in jobs])


async def _get_job_or_404(
    db: AsyncSession, job_id: uuid.UUID, *, lock: bool = False
):
    job = await ContentAgentJobService.get(db, job_id, lock=lock)
    if job is None:
        raise HTTPException(status_code=404, detail="Content-agent job not found")
    return job


def _require_job_owner(job, admin: User) -> None:
    """Super-admins may touch any job; regular admins only their own.

    Returns 404 (not 403) to prevent BOLA enumeration — callers cannot
    distinguish "job doesn't exist" from "job belongs to another admin".
    """
    if _get_user_role_level(admin) < 2 and job.requested_by_id != admin.id:
        raise HTTPException(status_code=404, detail="Content-agent job not found")


@router.get(
    "/jobs/{job_id}", response_model=ApiResponse[ContentAgentJobResponse]
)
async def get_job(
    job_id: uuid.UUID,
    db: AsyncSession = Depends(get_db, scope="function"),
    _: User = Depends(require_resource("content_agent")),
):
    return ApiResponse(data=_job_response(await _get_job_or_404(db, job_id)))


@router.get("/jobs/{job_id}/preview", response_model=ApiResponse[dict])
async def get_preview(
    job_id: uuid.UUID,
    db: AsyncSession = Depends(get_db, scope="function"),
    _: User = Depends(require_resource("content_agent")),
):
    job = await _get_job_or_404(db, job_id)
    if not job.artifact:
        raise HTTPException(status_code=409, detail="Preview is not ready")
    return ApiResponse(
        data={
            "artifact": job.artifact,
            "warnings": job.warnings,
            "blocking_errors": job.blocking_errors,
        }
    )


@router.patch(
    "/jobs/{job_id}/records/{record_id}", response_model=ApiResponse[dict]
)
async def update_job_record(
    job_id: uuid.UUID,
    record_id: str,
    payload: ContentAgentRecordUpdate,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin: User = Depends(require_resource("content_agent")),
):
    """Edit one generated exercise (and optionally its lesson's outcome)
    before the job is approved. Applies to the preview artifact only —
    `apply` re-reads the same job.artifact, so this edit is what gets
    published once the admin approves."""
    job = await _get_job_or_404(db, job_id, lock=True)
    _require_job_owner(job, admin)
    if job.status != "preview_ready" or not job.artifact:
        raise HTTPException(
            status_code=409, detail="Job has no editable preview artifact"
        )

    exercise_found: dict | None = None
    lesson_found: dict | None = None
    for course in job.artifact.get("courses", []):
        for unit in course.get("units", []):
            for lesson in unit.get("lessons", []):
                for exercise in lesson.get("exercises", []):
                    if exercise.get("id") == record_id:
                        exercise_found = exercise
                        lesson_found = lesson
                        break
    if exercise_found is None:
        raise HTTPException(
            status_code=404, detail="Exercise record not found in this job"
        )

    updates = payload.model_dump(exclude_unset=True, exclude={"lesson_outcome"})
    merged = {**exercise_found, **updates}
    try:
        validated = ExerciseArtifact.model_validate(merged)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    problems = repaired_shape_problems(validated.model_dump(mode="json"))
    if problems:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Invalid exercise: " + "; ".join(problems),
        )
    exercise_found.update(validated.model_dump(mode="json"))
    verification = lesson_found.get("verification")
    if not isinstance(verification, dict):
        verification = lesson_found["verification"] = {"method": None, "status": "none"}
    verification.setdefault("exercises", {})[record_id] = "edited"
    if isinstance(verification.get("flags"), dict):
        verification["flags"].pop(record_id, None)

    if payload.lesson_outcome is not None:
        lesson_found["outcome"] = payload.lesson_outcome

    if "schema_version" in job.artifact:
        admin_upload_context = None
        if job.upload_id is not None:
            upload = await db.get(ContentAgentUpload, job.upload_id)
            if upload is not None:
                admin_upload_context = {
                    "checksum": upload.checksum,
                    "row_count": upload.row_count,
                }
        validation = validate_artifact(
            job.artifact,
            pinned_snapshots=list((job.config or {}).get("pinned_snapshots") or []),
            admin_upload=admin_upload_context,
        )
        production_errors = [
            f"Lesson '{les.get('title')}' (unit '{u.get('title')}') has no "
            "production exercise (speaking/writing) — recognition-only "
            "lessons are not allowed."
            for c in job.artifact.get("courses", [])
            if isinstance(c, dict)
            for u in c.get("units", [])
            if isinstance(u, dict)
            for les in u.get("lessons", [])
            if isinstance(les, dict) and not _has_production(les.get("exercises") or [])
        ]
        if isinstance(job.artifact.get("quality"), dict):
            job.artifact["quality"]["blocking_errors"] = production_errors
        job.blocking_errors = [*production_errors, *gate_error_lines(validation)]
        flag_modified(job, "blocking_errors")

    flag_modified(job, "artifact")
    await db.commit()
    await db.refresh(job)
    _audit(
        db,
        admin=admin,
        action="edit_record",
        resource_id=job.id,
        details={"record_id": record_id},
    )
    return ApiResponse(message="Record updated", data={"artifact": job.artifact})


@router.post("/jobs/{job_id}/apply", response_model=ApiResponse[dict])
async def apply_job(
    job_id: uuid.UUID,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin: User = Depends(require_resource("content_agent")),
):
    _require_enabled()
    _require_job_owner(await _get_job_or_404(db, job_id), admin)
    try:
        job, course_ids = await ContentAgentApplyService.apply(db, job_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    _audit(
        db,
        admin=admin,
        action="apply",
        resource_id=job.id,
        details={"course_ids": [str(course_id) for course_id in course_ids]},
    )
    return ApiResponse(
        message="Draft courses created",
        data={
            "job": _job_response(job).model_dump(mode="json"),
            "course_ids": [str(course_id) for course_id in course_ids],
        },
    )


@router.post(
    "/jobs/{job_id}/retry", response_model=ApiResponse[ContentAgentJobResponse]
)
async def retry_job(
    job_id: uuid.UUID,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin: User = Depends(require_resource("content_agent")),
):
    _require_enabled()
    job = await _get_job_or_404(db, job_id, lock=True)
    _require_job_owner(job, admin)
    try:
        await ContentAgentJobService.retry(db, job)
        _audit(db, admin=admin, action="retry", resource_id=job.id, details={})
        await db.commit()
        _enqueue(job)
        await db.commit()
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except Exception:
        await ContentAgentJobService.fail(
            db, job, "Could not enqueue content-agent job"
        )
        await db.commit()
        logger.exception("Could not requeue content-agent job")
        raise HTTPException(status_code=503, detail="Content-agent worker unavailable")
    return ApiResponse(message="Content-agent job requeued", data=_job_response(job))


@router.post(
    "/jobs/{job_id}/cancel", response_model=ApiResponse[ContentAgentJobResponse]
)
async def cancel_job(
    job_id: uuid.UUID,
    db: AsyncSession = Depends(get_db, scope="function"),
    admin: User = Depends(require_resource("content_agent")),
):
    job = await _get_job_or_404(db, job_id, lock=True)
    _require_job_owner(job, admin)
    try:
        await ContentAgentJobService.cancel(db, job)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    _audit(db, admin=admin, action="cancel", resource_id=job.id, details={})
    await db.commit()
    if job.celery_task_id and hasattr(celery_app, "control"):
        try:
            celery_app.control.revoke(job.celery_task_id, terminate=False)
        except Exception:
            logger.warning(
                "Could not revoke content-agent task %s",
                job.celery_task_id,
                exc_info=True,
            )
    return ApiResponse(message="Content-agent job cancelled", data=_job_response(job))
