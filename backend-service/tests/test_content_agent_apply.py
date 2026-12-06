import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import event, func, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.crud.vocabulary import vocabulary_crud
from app.models.content_agent import (
    ContentAgentJob,
    ContentAgentUpload,
    ContentProvenance,
    LessonVocabularyItem,
)
from app.models.course import Course, Lesson, Unit
from app.models.vocabulary import VocabularyItem
from app.services.content_agent_apply import ContentAgentApplyService
from app.services.vocabulary_catalog import normalize_word


@pytest.fixture
async def content_agent_db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    tables = [
        ContentAgentUpload.__table__,
        ContentAgentJob.__table__,
        Course.__table__,
        Unit.__table__,
        Lesson.__table__,
        VocabularyItem.__table__,
        LessonVocabularyItem.__table__,
        ContentProvenance.__table__,
    ]
    async with engine.begin() as connection:
        await connection.run_sync(
            lambda sync_connection: Base.metadata.create_all(
                sync_connection, tables=tables
            )
        )
    factory = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


def _artifact() -> dict:
    vocabulary = [
        {
            "word": "HELLO" if index == 0 else f"word{index}",
            "definition": f"Generated definition {index}",
            "part_of_speech": "noun",
            "difficulty_level": "A1",
            "topic": "daily_life",
            "source_name": "admin_upload",
            "license_mode": "admin_owned",
            "source_version": "job-upload-v1",
            "source_record_id": f"admin_upload:{index}",
            "license_id": "LicenseRef-Admin-Owned",
            "license_url": "https://lexilingo.me/legal/content-upload-rights",
            "attribution_text": "Administrator-owned or licensed upload",
            "raw_checksum": "b" * 64,
            "record_checksum": f"{index:064x}",
            "source_checksum": f"{index:064x}",
            "lineage": {
                "adapter": "admin_upload",
                "adapter_version": 1,
                "raw_path": "content-agent-upload/test",
                "source_location": f"row:{index}",
            },
            "content_usage": "full_text",
        }
        for index in range(8)
    ]
    exercises = [
        {
            "id": f"exercise-{index}",
            "type": "translate",
            "ui_type": "speaking_repeat",
            "question": f"Question {index}",
            "correct_answer": f"Answer {index}",
        }
        for index in range(4)
    ]
    return {
        "schema_version": 2,
        "prompt_version": "cefr-course-v2",
        "generation_key": "a" * 64,
        "source_manifest": [
            {
                "snapshot_id": f"admin_upload:job-upload-v1:{'b' * 64}",
                "source_name": "admin_upload",
                "source_version": "job-upload-v1",
                "official_url": "https://lexilingo.me/admin/content-agent/uploads",
                "license_id": "LicenseRef-Admin-Owned",
                "license_url": "https://lexilingo.me/legal/content-upload-rights",
                "attribution_text": "Administrator-owned or licensed upload",
                "retrieved_at": "2026-06-15T00:00:00Z",
                "raw_checksum": "b" * 64,
                "normalized_sha256": "c" * 64,
                "normalized_bytes": 128,
                "record_checksum_root": "d" * 64,
                "adapter_version": 1,
                "record_count": 8,
            }
        ],
        "courses": [
            {
                "title": "English A1 Foundations",
                "level": "A1",
                "units": [
                    {
                        "title": "Daily Life",
                        "order_index": 0,
                        "lessons": [
                            {
                                "title": "Greetings",
                                "order_index": 0,
                                "vocabulary": vocabulary,
                                "exercises": exercises,
                            }
                        ],
                    }
                ],
            }
        ],
    }


def _upload() -> ContentAgentUpload:
    return ContentAgentUpload(
        id=uuid.uuid4(),
        uploaded_by_id=uuid.uuid4(),
        filename="admin.csv",
        checksum="b" * 64,
        row_count=8,
        schema_version=1,
        records=[],
        expires_at=datetime.now(UTC) + timedelta(days=1),
        rights_confirmed=True,
        rights_confirmed_at=datetime.now(UTC),
        uploader_id=uuid.uuid4(),
    )


async def test_apply_reuses_vocabulary_and_is_idempotent(content_agent_db):
    existing = VocabularyItem(
        word="hello",
        definition="Curated definition",
        part_of_speech="noun",
        difficulty_level="A1",
    )
    upload = _upload()
    job = ContentAgentJob(
        requested_by_id=None,
        upload_id=upload.id,
        status="preview_ready",
        request_hash="a" * 64,
        revision=1,
        config={},
        progress={"stage": "preview_ready", "percent": 100},
        artifact=_artifact(),
    )
    content_agent_db.add_all([existing, upload, job])
    await content_agent_db.commit()

    applied_job, course_ids = await ContentAgentApplyService.apply(
        content_agent_db, job.id
    )
    await content_agent_db.commit()

    assert applied_job.status == "completed"
    assert len(course_ids) == 1
    assert (
        await content_agent_db.scalar(
            select(func.count(Course.id))
        )
        == 1
    )
    assert (
        await content_agent_db.scalar(
            select(func.count(VocabularyItem.id))
        )
        == 8
    )
    assert (
        await content_agent_db.scalar(
            select(func.count(LessonVocabularyItem.id))
        )
        == 8
    )
    await content_agent_db.refresh(existing)
    assert existing.definition == "Curated definition"
    lesson_id = await content_agent_db.scalar(select(Lesson.id))
    lesson_items = await vocabulary_crud.get_vocabulary_items(
        content_agent_db,
        course_id=course_ids[0],
        lesson_id=lesson_id,
        limit=20,
    )
    assert len(lesson_items) == 8
    assert existing in lesson_items
    provenance = await content_agent_db.scalar(
        select(ContentProvenance).where(
            ContentProvenance.entity_type == "vocabulary",
            ContentProvenance.entity_id == existing.id,
        )
    )
    assert provenance is not None
    assert provenance.source_version == "job-upload-v1"
    assert provenance.license_id == "LicenseRef-Admin-Owned"
    assert provenance.raw_checksum == "b" * 64
    assert provenance.lineage["adapter"] == "admin_upload"

    repeated_job, repeated_ids = await ContentAgentApplyService.apply(
        content_agent_db, job.id
    )

    assert repeated_job.id == job.id
    assert repeated_ids == course_ids
    assert repeated_job.created_entity_ids == {
        "course_ids": [str(course_ids[0])]
    }


async def test_apply_deduplicates_unicode_normalized_vocabulary(content_agent_db):
    raw_word = "Café’s—Menu"
    artifact = _artifact()
    artifact["courses"][0]["units"][0]["lessons"][0]["vocabulary"][0]["word"] = raw_word
    existing = VocabularyItem(
        word=normalize_word(raw_word),
        definition="Curated definition",
        part_of_speech="noun",
        difficulty_level="A1",
    )
    upload = _upload()
    job = ContentAgentJob(
        requested_by_id=None,
        upload_id=upload.id,
        status="preview_ready",
        request_hash="b" * 64,
        revision=1,
        config={},
        progress={"stage": "preview_ready", "percent": 100},
        artifact=artifact,
    )
    content_agent_db.add_all([existing, upload, job])
    await content_agent_db.commit()

    await ContentAgentApplyService.apply(content_agent_db, job.id)
    await content_agent_db.commit()

    assert await content_agent_db.scalar(
        select(func.count(VocabularyItem.id))
    ) == 8
    await content_agent_db.refresh(existing)
    assert existing.definition == "Curated definition"


async def test_apply_bulk_inserts_lesson_memberships_without_selects(content_agent_db):
    upload = _upload()
    job = ContentAgentJob(
        requested_by_id=None,
        upload_id=upload.id,
        status="preview_ready",
        request_hash="c" * 64,
        revision=1,
        config={},
        progress={"stage": "preview_ready", "percent": 100},
        artifact=_artifact(),
    )
    content_agent_db.add_all([upload, job])
    await content_agent_db.commit()
    statements: list[str] = []

    def capture_membership_sql(_conn, _cursor, statement, *_args):
        if "lesson_vocabulary_items" in statement:
            statements.append(statement)

    engine = content_agent_db.bind.sync_engine
    event.listen(engine, "before_cursor_execute", capture_membership_sql)
    try:
        await ContentAgentApplyService.apply(content_agent_db, job.id)
    finally:
        event.remove(engine, "before_cursor_execute", capture_membership_sql)

    assert sum(statement.lstrip().upper().startswith("INSERT") for statement in statements) == 1
    assert not any(statement.lstrip().upper().startswith("SELECT") for statement in statements)


def _enriched_job(upload: ContentAgentUpload) -> ContentAgentJob:
    artifact = _artifact()
    oewn = {
        **artifact["source_manifest"][0],
        "snapshot_id": f"oewn:2025+a2:{'e' * 64}",
        "source_name": "oewn",
        "source_version": "2025+a2",
        "license_id": "CC-BY-4.0",
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "attribution_text": "Open English WordNet 2025",
        "raw_checksum": "e" * 64,
    }
    artifact["source_manifest"].append(oewn)
    hello = artifact["courses"][0]["units"][0]["lessons"][0]["vocabulary"][0]
    hello.update(
        {
            "definition": "an expression of greeting",
            "pronunciation": "/həloʊ/",
            "example": "she said hello to everyone",
        }
    )
    hello["lineage"]["enrichment"] = [
        {
            "source_name": "oewn",
            "snapshot_id": oewn["snapshot_id"],
            "fields": ["definition", "example"],
        }
    ]
    return ContentAgentJob(
        requested_by_id=None,
        upload_id=upload.id,
        status="preview_ready",
        request_hash="a" * 64,
        revision=1,
        config={"pinned_snapshots": [oewn]},
        progress={"stage": "preview_ready", "percent": 100},
        artifact=artifact,
    )


async def test_apply_stores_enriched_fields_and_their_provenance(content_agent_db):
    upload = _upload()
    job = _enriched_job(upload)
    content_agent_db.add_all([upload, job])
    await content_agent_db.commit()

    await ContentAgentApplyService.apply(content_agent_db, job.id)
    await content_agent_db.commit()

    hello = await content_agent_db.scalar(
        select(VocabularyItem).where(VocabularyItem.word == "hello")
    )
    assert hello.definition == "an expression of greeting"
    assert hello.pronunciation == "/həloʊ/"
    assert hello.translation["examples"] == ["she said hello to everyone"]
    provenance = await content_agent_db.scalar(
        select(ContentProvenance).where(
            ContentProvenance.entity_type == "vocabulary",
            ContentProvenance.entity_id == hello.id,
        )
    )
    assert provenance.lineage["enrichment"][0]["source_name"] == "oewn"


async def test_apply_never_replaces_curated_pronunciation_with_enriched(content_agent_db):
    curated = VocabularyItem(
        word="hello",
        definition="Curated definition",
        pronunciation="/həˈloʊ/",
        part_of_speech="noun",
        difficulty_level="A1",
    )
    upload = _upload()
    job = _enriched_job(upload)
    content_agent_db.add_all([curated, upload, job])
    await content_agent_db.commit()

    await ContentAgentApplyService.apply(content_agent_db, job.id)
    await content_agent_db.commit()

    await content_agent_db.refresh(curated)
    assert curated.definition == "Curated definition"
    assert curated.pronunciation == "/həˈloʊ/"


async def test_apply_records_how_each_lesson_was_generated_and_verified(content_agent_db):
    artifact = _artifact()
    verification = {"method": "blind-answer-v1", "status": "none", "checked": 3, "agreed": 3, "dropped": []}
    lesson = artifact["courses"][0]["units"][0]["lessons"][0]
    lesson.update(generation_mode="template", verification=verification, model="m-1", prompt_version="mission-v1")
    upload = _upload()
    job = ContentAgentJob(
        requested_by_id=None,
        upload_id=upload.id,
        status="preview_ready",
        request_hash="a" * 64,
        revision=1,
        config={},
        progress={"stage": "preview_ready", "percent": 100},
        artifact=artifact,
    )
    content_agent_db.add_all([upload, job])
    await content_agent_db.commit()

    await ContentAgentApplyService.apply(content_agent_db, job.id)
    await content_agent_db.commit()

    content = (await content_agent_db.scalar(select(Lesson))).content
    assert content["generation_mode"] == "template"
    assert content["verification"] == verification
    provenance = content["provenance"]
    assert provenance["origin"] == "ai_agent"
    assert provenance["generator"] == "deterministic"
    assert provenance["source_job_id"] == str(job.id)
    assert provenance["verification"]["status"] == "none"
    assert provenance["model"] == "m-1" and provenance["prompt_version"] == "mission-v1"
    assert provenance["source_snapshot_ids"] is not None
    row = await content_agent_db.scalar(select(ContentProvenance).where(ContentProvenance.entity_type == "lesson"))
    assert row.job_id == job.id and row.metadata_json["model"] == "m-1"
    assert (await content_agent_db.scalar(select(Lesson))).review_status == "needs_review"


async def test_apply_leaves_provenance_out_when_the_artifact_has_none(content_agent_db):
    upload = _upload()
    job = ContentAgentJob(
        requested_by_id=None,
        upload_id=upload.id,
        status="preview_ready",
        request_hash="a" * 64,
        revision=1,
        config={},
        progress={"stage": "preview_ready", "percent": 100},
        artifact=_artifact(),
    )
    content_agent_db.add_all([upload, job])
    await content_agent_db.commit()

    await ContentAgentApplyService.apply(content_agent_db, job.id)
    await content_agent_db.commit()

    content = (await content_agent_db.scalar(select(Lesson))).content
    assert "generation_mode" not in content and "verification" not in content


async def _apply_one(content_agent_db, mutate):
    artifact = _artifact()
    mutate(artifact["courses"][0]["units"][0]["lessons"][0])
    upload = _upload()
    job = ContentAgentJob(
        requested_by_id=None, upload_id=upload.id, status="preview_ready", request_hash="a" * 64,
        revision=1, config={}, progress={"stage": "preview_ready", "percent": 100}, artifact=artifact,
    )
    content_agent_db.add_all([upload, job])
    await content_agent_db.commit()
    await ContentAgentApplyService.apply(content_agent_db, job.id)
    await content_agent_db.commit()
    return (await content_agent_db.scalar(select(Lesson))).content["provenance"]


async def test_a_retyped_exercise_is_marked_retyped_not_verified(content_agent_db):
    def mutate(lesson):
        lesson["generation_mode"] = "llm"
        lesson["model"], lesson["prompt_version"] = "m", "mission-v1"
        lesson["exercises"][0].update(
            ui_type="short_writing_answer", type="fill_blank", question="Which one is a fruit?",
            options=["apple", "table"], correct_answer="apple",
        )
        lesson["verification"] = {
            "method": "blind-answer-v1", "status": "verified", "checked": 0, "agreed": 0, "dropped": [],
            "exercises": {"exercise-0": "unverifiable"},
        }

    provenance = await _apply_one(content_agent_db, mutate)
    assert provenance["verification"]["exercises"]["exercise-0"] == "retyped"
    assert "legacy_derived" not in provenance


async def test_a_job_previewed_before_evidence_existed_is_marked_legacy_derived(content_agent_db):
    def mutate(lesson):
        lesson["generation_mode"] = "llm"
        lesson["verification"] = {"method": "blind-answer-v1", "checked": 3, "agreed": 3, "dropped": []}

    provenance = await _apply_one(content_agent_db, mutate)
    assert provenance["legacy_derived"] is True
    assert provenance["verification"]["exercises"]["exercise-0"] == "unverifiable"
