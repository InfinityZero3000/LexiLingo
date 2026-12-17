"""Transactional application of validated CEFR course artifacts."""

from __future__ import annotations

import uuid
from typing import Any
from datetime import UTC, datetime

from sqlalchemy import insert
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.content_agent import (
    ContentAgentJob,
    ContentAgentUpload,
    ContentProvenance,
    LessonVocabularyItem,
)
from app.models.course import Course, Lesson, Unit, retype_misused_writing
from app.schemas.content_agent import ContentAgentArtifact, VocabularyArtifact
from app.services import content_evidence
from app.services.content_agent_jobs import ContentAgentJobService
from app.services.content_agent_validation import gate_error_lines, validate_artifact
from app.services.vocabulary_catalog import normalize_word, upsert_vocabulary_batch

_STORABLE_LICENSE_MODES = frozenset(
    {"generated", "approved_dataset", "admin_owned", "public_domain_verified"}
)


def _translation_payload(vocabulary: VocabularyArtifact) -> dict | None:
    payload: dict[str, object] = {}
    if vocabulary.translation_vi:
        payload["vi"] = vocabulary.translation_vi
    if vocabulary.example:
        payload["examples"] = [vocabulary.example]
    return payload or None


def _course_tags(course_level: str, source_topics: list[str]) -> dict:
    topics = list(dict.fromkeys(t for t in source_topics if t))
    return {
        "categories": ["cefr", course_level],
        "source": ["content-agent"],
        "topics": topics or ["general"],
    }


def _lesson_skill(exercises: list[dict]) -> str:
    """Which skill a generated lesson credits, read off its own exercises.

    Listening is the only one the artifact marks unambiguously: the validator
    requires an `audio_url` on listening exercises. Everything the generator
    currently emits otherwise (multiple_choice, fill_blank, translate,
    matching, reorder, true_false) is vocabulary or grammar practice, and the
    grammar share is decided per exercise rather than per lesson — so a lesson
    with no audio is labelled vocabulary, which is what these lessons are.
    """
    if any(exercise.get("audio_url") for exercise in exercises):
        return "listening"
    return "vocabulary"


def _lesson_provenance(
    job_id: Any, lesson_data: Any, exercises: list[dict], retyped_ids: list[str], source_ids: list[str]
) -> dict[str, Any]:
    """The server's evidence for one applied lesson.

    An exercise re-typed here (a writing item that was really a choice question) was never
    shown to the blind pass as a choice, so it is marked `retyped` and needs a human's approval.
    A job previewed before the artifact carried model, prompt version and the per-exercise map
    is marked `legacy_derived`, so its gap is the waivable one.
    """
    verification = content_evidence.verification_from_stats(lesson_data.verification, exercises)
    for exercise_id in retyped_ids:
        verification["exercises"][exercise_id] = content_evidence.RETYPED
    provenance = content_evidence.build_provenance(
        "ai_agent",
        generator="deterministic"
        if lesson_data.generation_mode == "template"
        else (lesson_data.generation_mode or "llm"),
        model=lesson_data.model,
        prompt_version=lesson_data.prompt_version,
        source_job_id=str(job_id),
        verification=verification,
    )
    provenance["source_snapshot_ids"] = source_ids
    pre_evidence = lesson_data.generation_mode != "template" and (
        lesson_data.prompt_version is None or "exercises" not in (lesson_data.verification or {})
    )
    if pre_evidence:
        provenance["legacy_derived"] = True
    return provenance


class ContentAgentApplyService:
    @staticmethod
    async def apply(
        db: AsyncSession, job_id: uuid.UUID
    ) -> tuple[ContentAgentJob, list[uuid.UUID]]:
        job = await ContentAgentJobService.get(db, job_id, lock=True)
        if job is None:
            raise LookupError("Content-agent job not found")
        if job.status == "completed":
            values = job.created_entity_ids.get(
                "course_ids", job.created_entity_ids.get("courses", [])
            )
            return job, [uuid.UUID(value) for value in values]
        if job.status != "preview_ready":
            raise ValueError("Only preview-ready jobs can be applied")
        if job.blocking_errors:
            raise ValueError("Job has blocking validation errors")
        if not job.artifact:
            raise ValueError("Job has no preview artifact")

        manifest_sources = {
            str(entry.get("source_name") or "")
            for entry in (job.artifact.get("source_manifest") or [])
            if isinstance(entry, dict)
        }
        upload = (
            await db.get(ContentAgentUpload, job.upload_id)
            if job.upload_id is not None
            else None
        )
        admin_upload_context = None
        if "admin_upload" in manifest_sources:
            if upload is None:
                raise ValueError("Admin upload content requires a surviving upload")
            if upload.expires_at <= datetime.now(UTC):
                raise ValueError("Referenced upload has expired")
            if not upload.rights_confirmed:
                raise ValueError("Upload rights attestation is required")
            admin_upload_context = {
                "checksum": upload.checksum,
                "row_count": upload.row_count,
            }

        # --- Pure artifact validation gate -----------------------------------
        pinned_snapshots = list((job.config or {}).get("pinned_snapshots") or [])
        report = validate_artifact(
            job.artifact,
            pinned_snapshots=pinned_snapshots,
            admin_upload=admin_upload_context,
        )
        if report.is_blocking:
            lines = gate_error_lines(report)
            more = f" (+{len(lines) - 3} more)" if len(lines) > 3 else ""
            raise ValueError(
                f"Artifact failed validation gates: {'; '.join(lines[:3])}{more}"
            )

        artifact = ContentAgentArtifact.model_validate(job.artifact)
        source_ids = [item.snapshot_id for item in artifact.source_manifest]
        if artifact.quality.blocking_errors:
            raise ValueError("Artifact has blocking validation errors")
        # --- Gather all vocab items for batch upsert -------------------------
        all_vocab_items: list[dict] = []
        for course_data in artifact.courses:
            for unit_data in course_data.units:
                for lesson_data in unit_data.lessons:
                    for vocab_data in lesson_data.vocabulary:
                        if vocab_data.license_mode not in _STORABLE_LICENSE_MODES:
                            raise ValueError(
                                "Artifact contains vocabulary from a non-storable "
                                f"source mode: {vocab_data.license_mode}"
                            )
                        all_vocab_items.append(
                            {
                                "word": vocab_data.word,
                                "part_of_speech": vocab_data.part_of_speech,
                                "definition": vocab_data.definition,
                                "translation": _translation_payload(vocab_data),
                                "pronunciation": vocab_data.pronunciation,
                                "audio_url": vocab_data.audio_url,
                                "difficulty_level": vocab_data.difficulty_level,
                                "topic": vocab_data.topic,
                                "source_name": vocab_data.source_name,
                            }
                        )

        await ContentAgentJobService.transition(db, job, "applying", percent=100)

        # Batch upsert all vocabulary, get stable word→id map
        vocab_identity = await upsert_vocabulary_batch(db, all_vocab_items)

        created_course_ids: list[uuid.UUID] = []
        membership_rows: dict[tuple[uuid.UUID, uuid.UUID], dict] = {}
        for course_data in artifact.courses:
            # Collect unique topics across all lessons in the course
            course_topics: list[str] = []
            for unit_data in course_data.units:
                for lesson_data in unit_data.lessons:
                    for vocab_data in lesson_data.vocabulary:
                        if vocab_data.topic not in course_topics:
                            course_topics.append(vocab_data.topic)

            course = Course(
                title=course_data.title,
                description=course_data.description,
                language=course_data.language,
                level=course_data.level,
                tags=_course_tags(course_data.level, course_topics),
                is_published=False,
                total_lessons=sum(len(unit.lessons) for unit in course_data.units),
                total_xp=sum(
                    lesson.xp_reward
                    for unit in course_data.units
                    for lesson in unit.lessons
                ),
                estimated_duration=sum(
                    lesson.estimated_minutes
                    for unit in course_data.units
                    for lesson in unit.lessons
                ),
            )
            db.add(course)
            await db.flush()
            created_course_ids.append(course.id)
            db.add(
                ContentProvenance(
                    job_id=job.id,
                    entity_type="course",
                    entity_id=course.id,
                    source_name="content_agent",
                    license_mode="generated",
                    is_generated=True,
                    metadata_json={"generation_key": artifact.generation_key},
                )
            )

            for unit_data in course_data.units:
                unit = Unit(
                    course_id=course.id,
                    title=unit_data.title,
                    description=unit_data.description,
                    order_index=unit_data.order_index,
                    total_lessons=len(unit_data.lessons),
                )
                db.add(unit)
                await db.flush()

                for lesson_data in unit_data.lessons:
                    exercises = [
                        exercise.model_dump(mode="json")
                        for exercise in lesson_data.exercises
                    ]
                    # Generators label some True/False and pick-one questions
                    # as free writing, which the app renders as a bare text box.
                    retyped_ids = [
                        str(exercise.get("id"))
                        for exercise in exercises
                        if retype_misused_writing(exercise) and exercise.get("id")
                    ]
                    lesson = Lesson(
                        course_id=course.id,
                        unit_id=unit.id,
                        title=lesson_data.title,
                        description=lesson_data.description,
                        outcome=lesson_data.outcome,
                        order_index=lesson_data.order_index,
                        lesson_type="vocabulary",
                        skill=_lesson_skill(exercises),
                        pass_threshold=80,
                        estimated_minutes=lesson_data.estimated_minutes,
                        xp_reward=lesson_data.xp_reward,
                        total_exercises=len(exercises),
                        content={
                            "version": 2,
                            "generated_by": "cefr-content-agent",
                            "source_job_id": str(job.id),
                            "exercises": exercises,
                            **{
                                key: value
                                for key, value in (
                                    ("generation_mode", lesson_data.generation_mode),
                                    ("verification", lesson_data.verification),
                                )
                                if value is not None
                            },
                            "provenance": _lesson_provenance(
                                job.id, lesson_data, exercises, retyped_ids, source_ids
                            ),
                        },
                    )
                    db.add(lesson)
                    await db.flush()
                    db.add(
                        ContentProvenance(
                            job_id=job.id,
                            entity_type="lesson",
                            entity_id=lesson.id,
                            source_name="content_agent",
                            license_mode="generated",
                            is_generated=True,
                            metadata_json={
                                "generation_mode": lesson_data.generation_mode,
                                "model": lesson_data.model,
                                "prompt_version": lesson_data.prompt_version,
                                "verification_status": (lesson_data.verification or {}).get("status"),
                                "source_snapshot_ids": source_ids,
                            },
                        )
                    )

                    for vocab_order, vocab_data in enumerate(lesson_data.vocabulary):
                        key = (
                            normalize_word(vocab_data.word),
                            vocab_data.part_of_speech,
                        )
                        vocab_id = vocab_identity[key]

                        membership_rows.setdefault(
                            (lesson.id, vocab_id),
                            {
                                "lesson_id": lesson.id,
                                "vocabulary_id": vocab_id,
                                "source_job_id": job.id,
                                "order_index": vocab_order,
                            },
                        )
                        db.add(
                            ContentProvenance(
                                job_id=job.id,
                                entity_type="vocabulary",
                                entity_id=vocab_id,
                                source_name=vocab_data.source_name,
                                source_url=vocab_data.source_url,
                                license_mode=vocab_data.license_mode,
                                source_checksum=vocab_data.source_checksum,
                                is_generated=vocab_data.license_mode == "generated",
                                source_version=vocab_data.source_version,
                                license_id=vocab_data.license_id,
                                license_url=vocab_data.license_url,
                                attribution_text=vocab_data.attribution_text,
                                raw_checksum=vocab_data.raw_checksum,
                                record_checksum=(
                                    vocab_data.record_checksum
                                    or vocab_data.source_checksum
                                ),
                                lineage=vocab_data.lineage,
                                content_usage=vocab_data.content_usage,
                                rights_confirmed_at=(
                                    upload.rights_confirmed_at
                                    if upload is not None
                                    and vocab_data.source_name == "admin_upload"
                                    else None
                                ),
                                rights_statement_version=(
                                    "admin-upload-v1"
                                    if upload is not None
                                    and vocab_data.source_name == "admin_upload"
                                    else None
                                ),
                                metadata_json={
                                    "lesson_id": str(lesson.id),
                                    "topic": vocab_data.topic,
                                    "source_record_id": (
                                        vocab_data.source_record_id
                                    ),
                                },
                            )
                        )

        rows = list(membership_rows.values())
        if rows:
            dialect = db.bind.dialect.name if db.bind else "postgresql"
            if dialect == "postgresql":
                statement = pg_insert(LessonVocabularyItem).values(rows)
                statement = statement.on_conflict_do_nothing(
                    index_elements=["lesson_id", "vocabulary_id"]
                )
            elif dialect == "sqlite":
                statement = sqlite_insert(LessonVocabularyItem).values(rows)
                statement = statement.on_conflict_do_nothing(
                    index_elements=["lesson_id", "vocabulary_id"]
                )
            else:
                statement = insert(LessonVocabularyItem).values(rows)
            await db.execute(statement)

        job.created_entity_ids = {
            "course_ids": [str(course_id) for course_id in created_course_ids]
        }
        job.completed_at = datetime.now(UTC)
        await ContentAgentJobService.transition(db, job, "completed", percent=100)
        await db.flush()
        return job, created_course_ids
