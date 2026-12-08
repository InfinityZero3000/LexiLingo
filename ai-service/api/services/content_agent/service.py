"""Content-agent ingestion and generation orchestration."""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections import Counter
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from itertools import zip_longest

from api.models.content_agent import (
    ArtifactSourceManifest,
    ContentAgentArtifact,
    GenerationProgress,
    GenerationRequest,
    LessonArtifact,
    NormalizedSourceRecord,
    QualityArtifact,
    RecordBatchResponse,
    SnapshotAttachmentResponse,
    SnapshotReference,
    SourceSnapshotDescriptor,
    SourceRecordBatch,
    SuggestedWord,
    SuggestWordsRequest,
    SuggestWordsResponse,
)
from api.services.content_agent.adapters import (
    normalize_etl_records,
    normalize_source_records,
)
from api.services.content_agent.generator import (
    CourseGenerator,
    DeterministicCourseGenerator,
    assemble_courses,
    planned_lessons,
)
from api.services.content_agent.enrichment import enrich_plan
from api.services.content_agent.item_rules import stem_key
from api.services.content_agent.planner import (
    CurriculumPlan,
    InsufficientVocabularyError,
    plan_curriculum,
    plan_from_dict,
    plan_to_dict,
    topic_slug,
)
from api.services.content_agent.policies import (
    find_missing_production_exercise_lessons,
    get_source_policy,
)
from api.services.content_agent.store import ContentAgentStore, RecordLimitExceeded
from api.services.content_agent.topic_words import (
    _FUNCTION_WORDS,
    Scorer,
    live_scorer,
    one_per_word,
    rank_words,
)
from api.services.content_etl.contracts import SourceManifest, SourceRecordV2
from api.services.content_etl.registry import get_source_definition
from api.services.content_etl.storage import SnapshotStorage, StorageIntegrityError


class JobContextNotFound(LookupError):
    """Raised when a job context is absent or expired."""


class ContentAgentService:
    def __init__(
        self,
        *,
        store: ContentAgentStore,
        generator: CourseGenerator | None = None,
        scorer_factory: Callable[[], Awaitable[Scorer]] = live_scorer,
    ) -> None:
        self.scorer_factory = scorer_factory
        self.store = store
        self.generator = generator or DeterministicCourseGenerator()

    async def ingest_records(
        self,
        job_id: str,
        batch: SourceRecordBatch,
    ) -> RecordBatchResponse:
        # existing_cefr records may only be loaded from an approved ETL snapshot,
        # never ingested directly through the batch API.
        effective_source = batch.source_name or ""
        record_sources = {
            str(rec.get("source_name") or effective_source).strip().lower()
            for rec in batch.records
        }
        if effective_source.strip().lower() != "admin_upload" or record_sources != {
            "admin_upload"
        }:
            raise ValueError(
                "Licensed dataset records must be loaded from an approved snapshot; "
                "only admin_upload may use direct ingestion"
            )
        normalized = normalize_source_records(
            batch.records,
            source_name=batch.source_name,
        )
        stored_records = await self.store.append(job_id, normalized)
        return RecordBatchResponse(
            accepted_records=len(normalized),
            stored_records=stored_records,
        )

    async def generate(
        self,
        job_id: str,
        request: GenerationRequest,
        *,
        storage_factory: Callable[[], SnapshotStorage] | None = None,
    ) -> ContentAgentArtifact | GenerationProgress:
        """Plans on the first call, then writes one lesson per call.

        A whole course in one request outlived the caller's timeout, and the
        retry started it again from the first lesson.
        """
        records = await self._job_records(job_id, request)
        attached_snapshots = [
            snapshot
            for snapshot in await self.store.get_snapshots(job_id)
            if request.sources is None or snapshot.source_name in request.sources
        ]
        async with self.store.lock(job_id):
            state = await self.store.get_state(job_id)
            requested = request.model_dump(mode="json")
            if state is None or state["request"] != requested:
                state = await self._plan(
                    records, request, attached_snapshots, storage_factory
                )
            plan = plan_from_dict(state["plan"])
            lessons = planned_lessons(plan)
            done: list[dict] = state["lessons"]
            if len(done) < len(lessons):
                spares = list(plan.spares)
                self.generator.warnings = []
                self.generator.used_stems = {
                    stem_key(exercise) for lesson in done for exercise in lesson["exercises"]
                }
                lesson = await self.generator.generate_lesson(
                    lessons[len(done)], request, spares
                )
                done.append(lesson.model_dump(mode="json"))
                state["plan"]["spares"] = [r.model_dump(mode="json") for r in spares]
                state["warnings"] += self.generator.warnings
                await self.store.set_state(job_id, state)
        if len(done) < len(lessons):
            return GenerationProgress(done=len(done), total=len(lessons))
        return self._artifact(
            job_id, request, records, attached_snapshots, plan, state
        )

    async def suggest_words(
        self,
        request: SuggestWordsRequest,
        *,
        storage: SnapshotStorage,
    ) -> SuggestWordsResponse:
        """Level words closest to the topic, for the admin to review before a job."""
        records = (
            normalize_source_records(request.records, source_name="admin_upload")
            if request.records
            else []
        )
        for reference in request.snapshots:
            manifest = storage.read_manifest(
                reference.source_id, reference.source_version
            )
            if manifest.status != "approved" or manifest.snapshot_id != reference.snapshot_id:
                raise StorageIntegrityError(
                    f"Snapshot {reference.snapshot_id} is not approved"
                )
            if get_source_policy(manifest.source_name.value).role == "seed":
                records += await asyncio.to_thread(
                    _load_snapshot_records, storage, manifest
                )
        level_records = [
            r
            for r in records
            if r.word
            and r.declared_cefr == request.level
            and r.classification_confidence >= request.confidence_threshold
        ]
        if not level_records:
            raise InsufficientVocabularyError(
                f"no {request.level.value} words in the selected sources"
            )
        topics = [topic_slug(t) for t in request.topic_focus if t.strip()]
        if topics:
            scorer = await self.scorer_factory()
            ranked = await asyncio.to_thread(
                lambda: [rank_words(level_records, topic, scorer) for topic in topics]
            )
            # Take the topics in turn, so the second topic is not crowded out by the first.
            merged = one_per_word(
                [r for row in zip_longest(*ranked) for r in row if r is not None]
            )
        else:
            merged = one_per_word(
                [r for r in level_records if r.part_of_speech not in _FUNCTION_WORDS]
            ) or one_per_word(level_records)
        return SuggestWordsResponse(
            words=[
                SuggestedWord(word=r.word or "", part_of_speech=r.part_of_speech)
                for r in merged[: request.count]
            ],
            available=len(one_per_word(level_records)),
        )

    async def _job_records(
        self, job_id: str, request: GenerationRequest
    ) -> list[NormalizedSourceRecord]:
        records = await self.store.get(job_id) or []
        if request.sources is not None:
            selected_sources = set(request.sources)
            records = [
                record for record in records if record.source_name in selected_sources
            ]
        if not records:
            raise JobContextNotFound(
                f"Content-agent job context not found or expired: {job_id}"
            )

        records = [
            record.model_copy(
                update={
                    "source_version": record.source_version or "job-upload-v1",
                    "source_record_id": record.source_record_id or record.record_id,
                    "license_id": record.license_id or "LicenseRef-Admin-Owned",
                    "license_url": (
                        record.license_url
                        or "https://lexilingo.me/legal/content-upload-rights"
                    ),
                    "attribution_text": (
                        record.attribution_text
                        or "Administrator-owned or licensed upload"
                    ),
                    "raw_checksum": record.raw_checksum or record.checksum,
                    "lineage": record.lineage
                    or {
                        "adapter": "admin_upload",
                        "adapter_version": 1,
                        "raw_path": f"content-agent-upload/{job_id}",
                        "source_location": record.record_id,
                    },
                    "source_content_usage": (
                        record.source_content_usage or record.content_usage.value
                    ),
                }
            )
            if record.source_name == "admin_upload"
            else record
            for record in records
        ]
        return records

    async def _plan(
        self,
        records: list[NormalizedSourceRecord],
        request: GenerationRequest,
        attached_snapshots: list[SourceSnapshotDescriptor],
        storage_factory: Callable[[], SnapshotStorage] | None,
    ) -> dict:
        scorer = None
        if request.topic_focus and not request.word_list:
            scorer = await self.scorer_factory()
        plan = await asyncio.to_thread(plan_curriculum, records, request, scorer)
        references = [
            snapshot
            for snapshot in attached_snapshots
            if get_source_policy(snapshot.source_name).role == "reference"
        ]
        enrichment: dict = {"checksums": [], "metrics": {}, "warnings": []}
        names = sorted(snapshot.source_name for snapshot in references)
        if references:
            if storage_factory is None:
                raise RuntimeError("Reference snapshots need ETL storage to enrich")
            plan, report = await asyncio.to_thread(
                enrich_plan, plan, storage=storage_factory(), references=references
            )
            enrichment = {
                "checksums": report.checksums,
                "metrics": report.metrics(names),
                "warnings": report.warnings(names),
            }
        return {
            "request": request.model_dump(mode="json"),
            "plan": plan_to_dict(plan),
            "enrichment": enrichment,
            "warnings": [],
            "lessons": [],
        }

    def _artifact(
        self,
        job_id: str,
        request: GenerationRequest,
        records: list[NormalizedSourceRecord],
        attached_snapshots: list[SourceSnapshotDescriptor],
        plan: CurriculumPlan,
        state: dict,
    ) -> ContentAgentArtifact:
        courses = assemble_courses(
            plan,
            [LessonArtifact.model_validate(item) for item in state["lessons"]],
            self.generator.course_tag,
        )
        source_counts = Counter(record.source_name for record in records)
        attached_by_source = {
            snapshot.source_name: snapshot for snapshot in attached_snapshots
        }
        source_manifest: list[ArtifactSourceManifest] = []
        # Every pinned snapshot belongs in the manifest, including references
        # that contributed no record of their own.
        for source_name in sorted({*source_counts, *attached_by_source}):
            snapshot = attached_by_source.get(source_name)
            if snapshot is not None:
                source_manifest.append(
                    ArtifactSourceManifest(
                        snapshot_id=snapshot.snapshot_id,
                        source_name=snapshot.source_name,
                        source_version=snapshot.source_version,
                        official_url=snapshot.official_url,
                        license_id=snapshot.license_id,
                        license_url=snapshot.license_url,
                        attribution_text=snapshot.attribution_text,
                        retrieved_at=snapshot.retrieved_at,
                        raw_checksum=snapshot.raw_checksum,
                        normalized_sha256=snapshot.normalized_sha256,
                        normalized_bytes=snapshot.normalized_bytes,
                        record_checksum_root=snapshot.record_checksum_root,
                        adapter_version=snapshot.adapter_version,
                        record_count=snapshot.record_count,
                    )
                )
                continue

            source_records = [
                record for record in records if record.source_name == source_name
            ]
            checksum_values = sorted(
                record.checksum or record.record_id for record in source_records
            )
            record_checksum_root = hashlib.sha256(
                "\n".join(checksum_values).encode("utf-8")
            ).hexdigest()
            normalized_payload = json.dumps(
                checksum_values,
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode("utf-8")
            raw_checksums = {
                record.raw_checksum
                for record in source_records
                if record.raw_checksum is not None
            }
            aggregate_checksum = (
                next(iter(raw_checksums))
                if len(raw_checksums) == 1
                else hashlib.sha256(
                    "\n".join(checksum_values).encode("utf-8")
                ).hexdigest()
            )
            snapshot_checksum = hashlib.sha256(
                "\n".join(
                    checksum_values
                ).encode("utf-8")
            ).hexdigest()
            source_manifest.append(
                ArtifactSourceManifest(
                    snapshot_id=f"{source_name}:job:{job_id}:{snapshot_checksum}",
                    source_name=source_name,
                    source_version="job-upload-v1",
                    official_url="https://lexilingo.me/admin/content-agent/uploads",
                    license_id="LicenseRef-Admin-Owned",
                    license_url="https://lexilingo.me/legal/content-upload-rights",
                    attribution_text="Administrator-owned or licensed upload",
                    retrieved_at=_stable_manifest_time(
                        source_name,
                        job_id,
                        snapshot_checksum,
                    ),
                    raw_checksum=aggregate_checksum,
                    normalized_sha256=hashlib.sha256(normalized_payload).hexdigest(),
                    normalized_bytes=len(normalized_payload),
                    record_checksum_root=record_checksum_root,
                    adapter_version=1,
                    record_count=source_counts[source_name],
                )
            )

        generation_payload = {
            "request": request.model_dump(mode="json"),
            "records": [
                {
                    "record_id": record.record_id,
                    "checksum": record.checksum,
                    "content_usage": record.content_usage.value,
                }
                for record in sorted(records, key=lambda item: item.record_id)
            ],
            "enrichment": state["enrichment"]["checksums"],
        }
        generation_key = hashlib.sha256(
            json.dumps(
                generation_payload,
                ensure_ascii=False,
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()
        warnings = list(
            dict.fromkeys([*state["enrichment"]["warnings"], *state["warnings"]])
        )
        if plan.rejected_low_confidence:
            warnings.append(
                f"Rejected {plan.rejected_low_confidence} low-confidence records"
            )
        blocking_errors = find_missing_production_exercise_lessons(courses)

        return ContentAgentArtifact(
            generation_key=generation_key,
            source_manifest=source_manifest,
            courses=courses,
            quality=QualityArtifact(
                warnings=warnings,
                blocking_errors=blocking_errors,
                metrics={
                    "input_records": len(records),
                    "catalog_size": plan.catalog_size,
                    "rejected_low_confidence": plan.rejected_low_confidence,
                    "enrichment": state["enrichment"]["metrics"],
                    "courses": len(courses),
                    "lessons": sum(
                        len(unit.lessons)
                        for course in courses
                        for unit in course.units
                    ),
                },
            ),
        )

    async def attach_snapshots(
        self,
        job_id: str,
        snapshots: list[SnapshotReference],
        *,
        storage: SnapshotStorage,
    ) -> SnapshotAttachmentResponse:
        existing = await self.store.get_snapshots(job_id)
        if existing:
            existing_refs = {
                (item.source_id, item.source_version, item.snapshot_id)
                for item in existing
            }
            requested_refs = {
                (item.source_id, item.source_version, item.snapshot_id)
                for item in snapshots
            }
            if existing_refs != requested_refs:
                raise ValueError(
                    "Job already has a different set of attached snapshots"
                )
            records = await self.store.get(job_id) or []
            return SnapshotAttachmentResponse(
                attached_snapshots=len(existing),
                stored_records=len(records),
            )

        if len({item.source_id for item in snapshots}) != len(snapshots):
            raise ValueError("Snapshot source IDs must be unique")

        descriptors: list[SourceSnapshotDescriptor] = []
        normalized_records = []
        planned_records = 0
        for reference in snapshots:
            manifest = storage.read_manifest(
                reference.source_id,
                reference.source_version,
            )
            if manifest.status != "approved":
                raise StorageIntegrityError(
                    f"Snapshot {reference.snapshot_id} is not approved"
                )
            if manifest.snapshot_id != reference.snapshot_id:
                raise StorageIntegrityError(
                    "Requested snapshot_id does not match the stored manifest"
                )
            if get_source_policy(manifest.source_name.value).role == "seed":
                planned_records += manifest.counts.approved
                if planned_records > self.store.max_records:
                    raise RecordLimitExceeded(
                        f"Job record limit exceeded ({self.store.max_records}): "
                        f"snapshots carry {planned_records} records"
                    )
                normalized_records.extend(
                    await asyncio.to_thread(
                        _load_snapshot_records, storage, manifest
                    )
                )
            else:
                # Reference corpora are searched at generate time, never loaded.
                await asyncio.to_thread(
                    storage.verify_snapshot,
                    manifest.source_name,
                    manifest.source_version,
                )
            definition = get_source_definition(manifest.source_name)
            descriptors.append(
                SourceSnapshotDescriptor(
                    source_id=manifest.source_name.value,
                    source_name=manifest.source_name.value,
                    source_version=manifest.source_version,
                    snapshot_id=manifest.snapshot_id,
                    official_url=str(manifest.official_url),
                    license_id=manifest.license_id.value,
                    license_url=str(manifest.license_url),
                    attribution_text=manifest.attribution_text,
                    retrieved_at=manifest.retrieved_at,
                    raw_checksum=manifest.raw_sha256,
                    normalized_sha256=manifest.normalized_sha256,
                    normalized_bytes=manifest.normalized_bytes,
                    record_checksum_root=manifest.record_checksum_root,
                    adapter_version=manifest.adapter_version,
                    record_count=manifest.counts.approved,
                    enabled=definition.default_enabled,
                )
            )

        stored_records = await self.store.attach_snapshot_records(
            job_id,
            normalized_records,
            descriptors,
        )
        return SnapshotAttachmentResponse(
            attached_snapshots=len(descriptors),
            stored_records=stored_records,
        )

    async def delete(self, job_id: str) -> None:
        await self.store.delete(job_id)


def _load_snapshot_records(
    storage: SnapshotStorage,
    manifest: SourceManifest,
) -> list[NormalizedSourceRecord]:
    raw_records = storage.read_normalized_records(
        manifest.source_name,
        manifest.source_version,
    )
    source_records = [SourceRecordV2.model_validate(record) for record in raw_records]
    for record in source_records:
        if (
            record.source_name != manifest.source_name
            or record.source_version != manifest.source_version
            or record.raw_checksum != manifest.raw_sha256
        ):
            raise StorageIntegrityError(
                "Normalized record provenance does not match its manifest"
            )
    return normalize_etl_records(source_records)


def _stable_manifest_time(source_name: str, job_id: str, checksum: str) -> datetime:
    seed = hashlib.sha256(f"{source_name}:{job_id}:{checksum}".encode()).hexdigest()
    seconds = int(seed[:12], 16) % (20 * 365 * 24 * 60 * 60)
    return datetime(2020, 1, 1, tzinfo=UTC) + timedelta(seconds=seconds)
