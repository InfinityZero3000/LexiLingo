"""Celery orchestration for CEFR course generation."""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import TypeVar

import httpx
from pydantic import ValidationError
from sqlalchemy import delete

from app.core.celery_app import celery_app
from app.core.config import settings
from app.core.database import AsyncSessionLocal, close_db
from app.models.content_agent import ContentAgentUpload
from app.schemas.content_agent import ContentAgentArtifact
from app.services.content_agent_apply import ContentAgentApplyService
from app.services.content_agent_client import ContentAgentClient
from app.services.content_agent_jobs import ContentAgentJobService
from app.services.content_agent_sources import (
    SourceResolutionError,
    get_source_catalog,
    resolve_snapshots,
)
from app.services.content_agent_validation import (
    drop_unplayable_exercises,
    gate_error_lines,
    EVIDENCE_WARNING_CODES,
    validate_artifact,
)

logger = logging.getLogger(__name__)
T = TypeVar("T")


class JobCancelled(Exception):
    pass


@celery_app.task(name="app.tasks.content_agent.run_content_agent")
def run_content_agent(job_id: str) -> dict:
    return asyncio.run(_with_db_cleanup(_run_content_agent(uuid.UUID(job_id))))


async def _with_db_cleanup(coro):
    try:
        return await coro
    finally:
        await close_db()


async def _locked_active_job(db, job_id: uuid.UUID):
    job = await ContentAgentJobService.get(db, job_id, lock=True)
    if job is None:
        raise LookupError(f"Content-agent job {job_id} does not exist")
    if job.status == "cancelled":
        raise JobCancelled
    return job


def _is_transient_ai_error(exc: Exception) -> bool:
    if isinstance(exc, (httpx.TimeoutException, httpx.TransportError)):
        return True
    return (
        isinstance(exc, httpx.HTTPStatusError)
        and exc.response.status_code in {408, 429, 500, 502, 503, 504}
    )


async def _with_transient_retry(
    operation: Callable[[], Awaitable[T]],
    *,
    attempts: int = 3,
    base_delay: float = 0.25,
) -> T:
    for attempt in range(attempts):
        try:
            return await operation()
        except Exception as exc:
            if attempt == attempts - 1 or not _is_transient_ai_error(exc):
                raise
            await asyncio.sleep(base_delay * (2**attempt))
    raise RuntimeError("unreachable")


def _service_detail(response: httpx.Response) -> str:
    try:
        detail = response.json().get("detail")
    except (ValueError, AttributeError):
        return ""
    return detail.strip()[:240] if isinstance(detail, str) else ""


def _public_error_message(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        return "Generated content failed schema validation"
    if isinstance(exc, (httpx.TimeoutException, httpx.TransportError)):
        return "AI content service is temporarily unavailable"
    if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 413:
        return (
            "Selected word lists hold more records than one job can carry; "
            "split the list across several jobs"
        )
    if isinstance(exc, httpx.HTTPStatusError):
        message = f"AI content service request failed with status {exc.response.status_code}"
        reason = _service_detail(exc.response)
        # Only admins read this. A 4xx from ai-service says what was wrong with the
        # input; without it the job just showed a status code and invited a retry.
        if reason and 400 <= exc.response.status_code < 500:
            message = f"{message}: {reason}"
        return message
    if isinstance(exc, SourceResolutionError):
        return "Source resolution failed — check that all requested sources are approved and active"
    if isinstance(exc, ValueError):
        return "Content-agent input or generated content was invalid"
    return "Content-agent generation failed"


async def _ingest_batches(
    client: ContentAgentClient,
    job_id: uuid.UUID,
    records: list[dict],
    *,
    batch_size: int = 1000,
) -> None:
    for start in range(0, len(records), batch_size):
        batch = records[start : start + batch_size]
        await _with_transient_retry(
            lambda batch=batch: client.ingest_records(job_id, batch)
        )


async def _attach_pinned_snapshots(
    client: ContentAgentClient,
    job_id: uuid.UUID,
    pinned_snapshots: list[dict],
) -> None:
    if not pinned_snapshots:
        return
    await _with_transient_retry(
        lambda: client.attach_snapshots(job_id, pinned_snapshots)
    )


async def _generate_course(
    client: ContentAgentClient,
    job_id: uuid.UUID,
    config: dict,
    on_progress: Callable[[int, int], Awaitable[None]],
) -> dict:
    """ai-service writes one lesson per call; returns the artifact after the last."""
    while True:
        # Slower back-off than the other calls: a throttled model needs seconds,
        # and a retry repeats only this lesson.
        payload = await _with_transient_retry(
            lambda: client.generate(job_id, config), attempts=5, base_delay=5
        )
        if payload.get("status") != "partial":
            return payload
        await on_progress(payload["done"], payload["total"])


async def _run_content_agent(job_id: uuid.UUID) -> dict:
    async with AsyncSessionLocal() as db:
        job = await ContentAgentJobService.get(db, job_id, lock=True)
        if job is None:
            raise LookupError(f"Content-agent job {job_id} does not exist")
        if not settings.CONTENT_AGENT_ENABLED:
            await ContentAgentJobService.fail(db, job, "Content agent is disabled")
            await db.commit()
            return {"job_id": str(job_id), "status": "failed"}
        if job.status != "queued":
            return {"job_id": str(job_id), "status": job.status}

        client: ContentAgentClient | None = None
        try:
            client = ContentAgentClient()

            # -------------------------------------------------------------------
            # Stage: resolving_sources — pin snapshot IDs at job creation time.
            # On retry, reuse the snapshots already stored in config so results
            # are deterministic even if the catalog changes between attempts.
            # -------------------------------------------------------------------
            job = await _locked_active_job(db, job_id)
            await ContentAgentJobService.transition(
                db, job, "resolving_sources", percent=5
            )
            await db.commit()

            sources: list[str] = job.config.get("sources", [])
            real_sources = [s for s in sources if s != "admin_upload"]
            pinned_snapshots: list[dict] = list(
                job.config.get("pinned_snapshots", [])
            )
            if real_sources and not pinned_snapshots:
                catalog = await _with_transient_retry(
                    lambda: get_source_catalog(client)
                )
                pinned_snapshots = resolve_snapshots(sources, catalog)
                async with db.begin_nested():
                    job = await _locked_active_job(db, job_id)
                    config = dict(job.config)
                    config["pinned_snapshots"] = pinned_snapshots
                    job.config = config
                    await db.flush()
                await db.commit()

            # -------------------------------------------------------------------
            # Stage: loading_snapshots — signal AI service to load pinned data
            # -------------------------------------------------------------------
            job = await _locked_active_job(db, job_id)
            await ContentAgentJobService.transition(
                db, job, "loading_snapshots", percent=10
            )
            await db.commit()

            await _attach_pinned_snapshots(
                client,
                job.id,
                pinned_snapshots,
            )

            # -------------------------------------------------------------------
            # Stage: normalizing_upload — ingest admin upload if present
            # -------------------------------------------------------------------
            records: list[dict] = []
            admin_upload_context: dict | None = None
            if job.upload_id is not None and "admin_upload" in sources:
                upload = await db.get(ContentAgentUpload, job.upload_id)
                if upload is None:
                    raise ValueError("Referenced upload no longer exists")
                if upload.expires_at <= datetime.now(UTC):
                    raise ValueError("Referenced upload has expired")
                if not upload.rights_confirmed:
                    raise ValueError(
                        "Upload rights attestation is required before use in a job"
                    )
                admin_upload_context = {
                    "checksum": upload.checksum,
                    "row_count": upload.row_count,
                }
                records = [
                    {
                        **record,
                        "raw_checksum": upload.checksum,
                        "source_version": record.get(
                            "source_version",
                            "job-upload-v1",
                        ),
                        "source_record_id": record.get("source_record_id")
                        or record.get("record_id"),
                        "license_id": "LicenseRef-Admin-Owned",
                        "license_url": (
                            "https://lexilingo.me/legal/content-upload-rights"
                        ),
                        "attribution_text": (
                            "Administrator-owned or licensed upload"
                        ),
                    }
                    for record in upload.records
                ]

            job = await _locked_active_job(db, job_id)
            await ContentAgentJobService.transition(
                db, job, "normalizing_upload", percent=15
            )
            await db.commit()

            if records:
                await _ingest_batches(client, job.id, records)

            # -------------------------------------------------------------------
            # Stages: classifying → planning → generating
            # -------------------------------------------------------------------
            stages = [
                ("classifying", 35),
                ("planning", 55),
                ("generating", 70),
            ]
            for stage, percent in stages:
                job = await _locked_active_job(db, job_id)
                await ContentAgentJobService.transition(
                    db,
                    job,
                    stage,
                    percent=percent,
                    counters={"input_records": len(records)},
                )
                await db.commit()

            async def report(done: int, total: int) -> None:
                nonlocal job
                # Raises JobCancelled, so a cancel stops between lessons.
                job = await _locked_active_job(db, job_id)
                await ContentAgentJobService.transition(
                    db,
                    job,
                    "generating",
                    percent=70 + 19 * done // total,
                    counters={
                        "input_records": len(records),
                        "lessons_done": done,
                        "lessons_total": total,
                    },
                )
                await db.commit()

            config = dict(job.config)
            try:
                artifact_payload = await _generate_course(client, job_id, config, report)
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code != 404 or not (records or pinned_snapshots):
                    raise
                await _attach_pinned_snapshots(client, job.id, pinned_snapshots)
                if records:
                    await _ingest_batches(client, job_id, records)
                artifact_payload = await _generate_course(client, job_id, config, report)

            # -------------------------------------------------------------------
            # Stage: validating
            # -------------------------------------------------------------------
            job = await _locked_active_job(db, job_id)
            await ContentAgentJobService.transition(db, job, "validating", percent=90)
            await db.commit()

            artifact = ContentAgentArtifact.model_validate(artifact_payload)
            artifact_json = artifact.model_dump(mode="json")
            dropped = drop_unplayable_exercises(artifact_json)
            # The gates apply runs, run now: a preview that apply would refuse used to
            # show no blocking error, and Apply answered with a bare gate code.
            validation = validate_artifact(
                artifact_json,
                pinned_snapshots=list(job.config.get("pinned_snapshots") or []),
                admin_upload=admin_upload_context,
            )
            gate_errors = gate_error_lines(validation)
            evidence_warnings = [
                f"{w.code} at {w.path}: {w.message}"
                for w in validation.warnings
                if w.code in EVIDENCE_WARNING_CODES
            ]
            job = await _locked_active_job(db, job_id)
            await ContentAgentJobService.set_preview(
                db,
                job,
                artifact=artifact_json,
                source_manifest=[
                    item.model_dump(mode="json")
                    for item in artifact.source_manifest
                ],
                warnings=[*artifact.quality.warnings, *dropped, *evidence_warnings],
                blocking_errors=[*artifact.quality.blocking_errors, *gate_errors],
            )
            await db.commit()

            # apply_on_success is honoured but preview blocking is the default;
            # admin must explicitly call /apply unless this flag is set.
            if job.config.get("apply_on_success") and not job.blocking_errors:
                await ContentAgentApplyService.apply(db, job.id)
                await db.commit()

            logger.info("Content-agent job %s reached %s", job.id, job.status)
            return {"job_id": str(job.id), "status": job.status}
        except JobCancelled:
            await db.rollback()
            return {"job_id": str(job_id), "status": "cancelled"}
        except Exception as exc:
            await db.rollback()
            job = await ContentAgentJobService.get(db, job_id, lock=True)
            if job is not None and job.status != "cancelled":
                await ContentAgentJobService.fail(
                    db, job, _public_error_message(exc)
                )
                await db.commit()
            logger.exception("Content-agent job %s failed", job_id)
            raise
        finally:
            if client is not None:
                try:
                    await client.delete_context(job_id)
                except Exception:
                    logger.warning(
                        "Could not delete AI content-agent context for %s",
                        job_id,
                        exc_info=True,
                    )


@celery_app.task(
    name="app.tasks.content_agent.cleanup_expired_content_agent_uploads"
)
def cleanup_expired_content_agent_uploads() -> int:
    return asyncio.run(_with_db_cleanup(_cleanup_expired_content_agent_uploads()))


async def _cleanup_expired_content_agent_uploads() -> int:
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            delete(ContentAgentUpload).where(
                ContentAgentUpload.expires_at <= datetime.now(UTC)
            )
        )
        await db.commit()
        return result.rowcount or 0
