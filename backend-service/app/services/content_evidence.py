"""Evidence an AI-written lesson must carry before a course reaches learners.

Pure helpers (hash, provenance, edit merge) first, then `course_readiness`, the
single publish gate: shape, per-lesson human review, AI provenance, licence and
CEFR level fit. Provenance lives in `Lesson.content["provenance"]` and is only
ever written by the server; a client copy is dropped on every write.
"""
from __future__ import annotations

import copy
import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.concept_ids import concept_coverage
from app.core.content_hash import SERVER_KEYS, content_hash, exercises_hash, exercises_of, lesson_hash
from app.models.course import (
    Course,
    CoursePublishRecord,
    Lesson,
    Unit,
    exercise_shape_problems,
    sync_exercise_types,
)

__all__ = [
    "AI_ORIGINS",
    "APPROVED",
    "LEGACY",
    "NEEDS_REVIEW",
    "OVERRIDE_REASON_MIN_CHARS",
    "build_provenance",
    "clean_overrides",
    "merge_evidence",
    "canonical_exercise",
    "content_hash",
    "lesson_hash",
    "draft_hash",
    "exercise_hash",
    "course_readiness",
    "effective_provenance",
    "exercises_hash",
    "is_ai_origin",
    "gate_level_fit",
    "merge_on_edit",
    "unacknowledged_flags",
    "publish_if_ready",
    "publish_record",
    "evidence_summary",
    "publish_seeded",
    "stamp_new_content",
    "unmet",
    "verification_from_stats",
]

NEEDS_REVIEW = "needs_review"
APPROVED = "approved"
LEGACY = "legacy"

AI_ORIGINS = frozenset({"ai_agent", "ai_admin_draft", "ai_batch"})
ORIGINS = AI_ORIGINS | {"human", "import", "seed", "legacy"}

VERIFIED = "verified"
EDITED = "edited"
UNVERIFIABLE = "unverifiable"
DROPPED = "dropped"
RETYPED = "retyped"

OVERRIDE_REASON_MIN_CHARS = 20
OVERRIDABLE_CHECKS = frozenset({"level_fit", "ai_evidence_legacy", "item_quality"})


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _exercise_key(exercise: Any, index: int) -> str:
    exercise_id = exercise.get("id") if isinstance(exercise, dict) else None
    return str(exercise_id) if exercise_id else f"#{index}"


def _is_choice(exercise: Any) -> bool:
    """A question with a stored key among its options, which a blind pass can answer.
    One definition for the producer and the gate: `exercise_generation.is_verifiable`."""
    from app.services.exercise_generation import is_verifiable

    return isinstance(exercise, dict) and is_verifiable(exercise)


def verification_from_stats(stats: Mapping[str, Any] | None, exercises: list) -> dict[str, Any]:
    """Provenance `verification` from what a producer reported.

    Only a producer's own per-exercise map (`stats["exercises"]`, plus its `dropped` ids)
    can make an exercise `verified`; anything it does not name is `unverifiable`.
    """
    if not isinstance(stats, Mapping) or not stats:
        return {"method": None, "status": "none", "exercises": {}}
    raw = str(stats.get("status") or "")
    if raw == "verified":
        status = VERIFIED
    elif raw in ("partial", "unavailable", "none"):
        status = raw
    elif not raw:
        status = "none"
    else:
        status = "unavailable"
    reported = stats.get("exercises") if isinstance(stats.get("exercises"), Mapping) else {}
    per_exercise: dict[str, str] = {}
    for index, exercise in enumerate(exercises):
        key = _exercise_key(exercise, index)
        outcome = reported.get(key)
        if outcome in (EDITED, RETYPED):
            per_exercise[key] = outcome
            continue
        counts = status in (VERIFIED, "partial") and outcome == VERIFIED
        per_exercise[key] = VERIFIED if counts else UNVERIFIABLE
    for key, outcome in reported.items():
        if outcome == DROPPED:
            per_exercise[str(key)] = DROPPED
    for dropped in stats.get("dropped") or []:
        if dropped is not None:
            per_exercise[str(dropped)] = DROPPED
    verification = {"method": stats.get("method"), "status": status, "exercises": per_exercise}
    reported_flags = stats.get("flags") if isinstance(stats.get("flags"), Mapping) else {}
    flags = {
        str(key): list(notes)
        for key, notes in reported_flags.items()
        if notes and per_exercise.get(str(key), DROPPED) != DROPPED
    }
    if flags:
        verification["flags"] = flags
    return verification


def build_provenance(
    origin: str,
    *,
    generator: str | None = None,
    model: str | None = None,
    prompt_version: str | None = None,
    generated_at: str | None = None,
    source_job_id: str | None = None,
    verification: Mapping[str, Any] | None = None,
    human_edited: bool = False,
) -> dict[str, Any]:
    if origin not in ORIGINS:
        raise ValueError(f"unknown provenance origin: {origin}")
    return {
        "origin": origin,
        "generator": generator,
        "model": model,
        "prompt_version": prompt_version,
        "generated_at": generated_at or (_now_iso() if origin in AI_ORIGINS else None),
        "source_job_id": source_job_id,
        "verification": copy.deepcopy(dict(verification))
        if verification
        else {"method": None, "status": "none", "exercises": {}},
        "human_edited": human_edited,
    }


def effective_provenance(content: Any) -> dict[str, Any]:
    """The stored provenance, or one derived from the keys older writers left."""
    content = content if isinstance(content, dict) else {}
    stored = content.get("provenance")
    if isinstance(stored, dict) and stored.get("origin") in ORIGINS:
        merged = build_provenance(stored["origin"])
        merged.update(copy.deepcopy(stored))
        merged.setdefault("verification", {})
        verification = merged["verification"] if isinstance(merged["verification"], dict) else {}
        verification.setdefault("status", "none")
        verification.setdefault("exercises", {})
        merged["verification"] = verification
        return merged

    exercises = exercises_of(content)
    generated_by = content.get("generated_by")
    if generated_by == "exercise-generation":
        origin, generator = "ai_batch", "exercise-generation"
    elif generated_by == "cefr-content-agent":
        mode = content.get("generation_mode")
        origin, generator = "ai_agent", "deterministic" if mode == "template" else (mode or "llm")
    elif not exercises:
        origin, generator = "human", None
    else:
        origin, generator = "legacy", None

    verification = verification_from_stats(content.get("verification"), exercises) if origin in AI_ORIGINS else None
    derived = build_provenance(
        origin,
        generator=generator,
        model=content.get("model"),
        prompt_version=content.get("prompt_version"),
        generated_at=content.get("generated_at"),
        source_job_id=content.get("source_job_id"),
        verification=verification,
    )
    if origin in AI_ORIGINS:
        # Rebuilt from keys older writers left, not stored evidence: its gaps are overridable.
        derived["legacy_derived"] = True
    return derived


def is_ai_origin(content: Any) -> bool:
    return effective_provenance(content)["origin"] in AI_ORIGINS


def canonical_exercise(exercise: Any) -> Any:
    """An exercise as it is compared for evidence: `type` derived from `ui_type`, options
    reduced to their text (the editor rewrites string options as {id, text, is_correct}
    objects with fresh ids on every load, which is not an edit)."""
    if not isinstance(exercise, dict):
        return exercise
    canonical = sync_exercise_types({"exercises": [copy.deepcopy(exercise)]})["exercises"][0]
    options = canonical.get("options")
    if isinstance(options, list):
        canonical["options"] = [o.get("text", "") if isinstance(o, dict) else o for o in options]
    return canonical


def merge_evidence(
    old_content: Any,
    new_content: Any,
    drafts: Sequence[tuple[Mapping[str, Any], Sequence[str]]] = (),
) -> tuple[dict[str, Any], int]:
    """The content to store when an admin saves `new_content` over `old_content`, and how
    many exercises came from an AI draft.

    Server-owned keys are the stored ones, never the client's. Per exercise: exactly a draft's
    exercise takes that draft's mark; unchanged from the stored lesson keeps its stored mark;
    anything else is `edited`. `drafts` are (provenance, exercise hashes) pairs, latest first.
    """
    old = old_content if isinstance(old_content, dict) else {}
    merged = sync_exercise_types(copy.deepcopy(new_content) if isinstance(new_content, dict) else {})
    for key in SERVER_KEYS:
        merged.pop(key, None)
        if key in old:
            merged[key] = copy.deepcopy(old[key])

    old_provenance = effective_provenance(old)
    old_was_ai = old_provenance["origin"] in AI_ORIGINS
    old_marks: dict[str, str] = dict(old_provenance["verification"].get("exercises") or {})
    old_by_key = {_exercise_key(e, i): canonical_exercise(e) for i, e in enumerate(exercises_of(old))}
    old_flags: dict[str, list[str]] = dict(old_provenance["verification"].get("flags") or {})

    marks: dict[str, str] = {}
    # A warning is about the text it was raised on: an edited exercise carries none.
    flags: dict[str, list[str]] = {}
    used: list[Mapping[str, Any]] = []
    matched = 0
    edited = False
    new_exercises = exercises_of(merged)
    for index, exercise in enumerate(new_exercises):
        key = _exercise_key(exercise, index)
        digest = exercise_hash(exercise)
        source = next((d for d in drafts if digest in d[1]), None)
        if source is not None:
            matched += 1
            marks[key] = (source[0].get("verification") or {}).get("exercises", {}).get(key, UNVERIFIABLE)
            if notes := ((source[0].get("verification") or {}).get("flags") or {}).get(key):
                flags[key] = list(notes)
            if not any(source[0] is u for u in used):
                used.append(source[0])
        elif key in old_by_key and old_by_key[key] == canonical_exercise(exercise):
            if key in old_flags:
                flags[key] = old_flags[key]
            if key in old_marks:
                marks[key] = old_marks[key]
            elif not old_was_ai:
                marks[key] = EDITED
        else:
            marks[key] = EDITED
            edited = True

    if used and not old_was_ai:
        provenance = copy.deepcopy(dict(used[0]))
    else:
        provenance = old_provenance
    removed = bool(set(old_by_key) - {_exercise_key(e, i) for i, e in enumerate(new_exercises)})
    present = {exercise_hash(e) for e in new_exercises}
    drafted_all = all(set(d[1]) <= present for d in drafts if any(d[0] is u for u in used))
    provenance.setdefault("verification", {})["exercises"] = marks
    provenance["verification"].pop("flags", None)
    if flags:
        provenance["verification"]["flags"] = flags
    if edited or (old_by_key and removed) or not drafted_all:
        provenance["human_edited"] = True
    merged["provenance"] = provenance
    return merged, matched


def unacknowledged_flags(content: Any, acknowledged: Sequence[str]) -> list[str]:
    """Keys of the exercises carrying a warning the reviewer has not confirmed."""
    flags = effective_provenance(content)["verification"].get("flags") or {}
    seen = set(acknowledged)
    keys = [_exercise_key(e, i) for i, e in enumerate(exercises_of(content))]
    return [key for key in keys if flags.get(key) and key not in seen]


def merge_on_edit(old_content: Any, new_content: Any) -> dict[str, Any]:
    return merge_evidence(old_content, new_content)[0]


def stamp_new_content(content: Any, origin: str = "human") -> Any:
    """Content for a brand-new lesson: a client-sent evidence block is dropped and
    the server stamps its own origin (`human` unless the caller says otherwise)."""
    if not isinstance(content, dict):
        return content
    stamped = {key: value for key, value in content.items() if key not in SERVER_KEYS}
    stamped["provenance"] = build_provenance(origin)
    return stamped


def draft_hash(exercises: Any) -> str:
    """Hash of exercises in their canonical form."""
    return exercises_hash([canonical_exercise(e) for e in exercises])


def exercise_hash(exercise: Any) -> str:
    return exercises_hash([canonical_exercise(exercise)])


def clean_overrides(overrides: Mapping[str, Any] | None) -> tuple[dict[str, str], list[str]]:
    """(valid `{check: reason}`, problems). Only overridable checks may be overridden."""
    valid: dict[str, str] = {}
    problems: list[str] = []
    for check, reason in (overrides or {}).items():
        if check not in OVERRIDABLE_CHECKS:
            problems.append(f"{check} cannot be overridden")
        elif len(str(reason or "").strip()) < OVERRIDE_REASON_MIN_CHARS:
            problems.append(f"the {check} override needs a reason of at least {OVERRIDE_REASON_MIN_CHARS} characters")
        else:
            valid[check] = str(reason).strip()
    return valid, problems


async def gate_level_fit(view: Mapping[str, Any]) -> dict[str, Any]:
    """The level-fit result the gate uses: measured by ai-service, never raising."""
    from app.services.cefr_level_fit import course_level_fit_remote

    return await course_level_fit_remote(view)


async def gate_item_lint(level: str, exercises: list) -> list[dict[str, list[str]]] | None:
    """ai-service's item-writing rules for the gate; None when it cannot answer."""
    from app.clients.ai_service_client import content_lint

    return await content_lint(level, exercises)


async def _lesson_target_words(
    db: AsyncSession | None, lessons: list[Lesson]
) -> dict[uuid.UUID, list[str]]:
    """Target words per lesson (from LessonVocabularyItem + vocab:<slug> concept_ids) so
    the publish item-lint gate applies the same target-word exemption as generation."""
    by_lesson: dict[uuid.UUID, list[str]] = {}
    if db is not None and lessons:
        from app.models.content_agent import LessonVocabularyItem
        from app.models.vocabulary import VocabularyItem

        rows = await db.execute(
            select(LessonVocabularyItem.lesson_id, VocabularyItem.word)
            .join(VocabularyItem, VocabularyItem.id == LessonVocabularyItem.vocabulary_id)
            .where(LessonVocabularyItem.lesson_id.in_([lesson.id for lesson in lessons]))
        )
        for lesson_id, word in rows.all():
            if word:
                bucket = by_lesson.setdefault(lesson_id, [])
                if word not in bucket:
                    bucket.append(word)
    for lesson in lessons:
        for exercise in exercises_of(lesson.content):
            concept_id = exercise.get("concept_id") if isinstance(exercise, dict) else None
            if isinstance(concept_id, str) and concept_id.startswith("vocab:"):
                word = concept_id.partition(":")[2].replace("_", " ").strip()
                if word:
                    bucket = by_lesson.setdefault(lesson.id, [])
                    if word not in bucket:
                        bucket.append(word)
    return by_lesson


async def _item_quality_issues(
    course: Course, lessons: list[Lesson], db: AsyncSession | None = None
) -> list[dict[str, Any]]:
    """AI-written exercises that break an item-writing rule."""
    ai_lessons = [lesson for lesson in lessons if is_ai_origin(lesson.content)]
    targets_by_lesson = await _lesson_target_words(db, ai_lessons)
    items = [
        (
            lesson,
            number,
            {**exercise, "targets": targets_by_lesson[lesson.id]}
            if lesson.id in targets_by_lesson
            else exercise,
        )
        for lesson in ai_lessons
        for number, exercise in enumerate(exercises_of(lesson.content), start=1)
        if isinstance(exercise, dict)
    ]
    if not items:
        return []
    results = await gate_item_lint(str(course.level or ""), [exercise for _, _, exercise in items])
    if results is None:
        message = "item quality is unknown: level service unavailable or no CEFR level"
        return [{"check": "item_quality", "message": message, "lesson_id": None}]
    return [
        {
            "check": "item_quality",
            "message": f'lesson "{lesson.title}" exercise #{number}: {"; ".join(result["blocking"])}',
            "lesson_id": str(lesson.id),
        }
        for (lesson, number, _), result in zip(items, results)
        if result["blocking"]
    ]


def _check(check_id: str, label: str, issues: int, *, overridable: bool = False) -> dict[str, Any]:
    return {"id": check_id, "label": label, "passed": issues == 0, "overridable": overridable, "issue_count": issues}


def _lesson_issues(lesson: Lesson) -> list[tuple[str, str]]:
    """(check id, message) for one lesson."""
    issues: list[tuple[str, str]] = []
    title = lesson.title
    exercises = exercises_of(lesson.content)

    if not exercises:
        return [("playable", f'lesson "{title}" has no exercises')]
    for number, exercise in enumerate(exercises, start=1):
        ui_type = exercise.get("ui_type") if isinstance(exercise, dict) else "?"
        issues.extend(
            ("playable", f'lesson "{title}" exercise #{number} ({ui_type}): {problem}')
            for problem in exercise_shape_problems(exercise)
        )

    status = lesson.review_status or NEEDS_REVIEW
    if status == APPROVED:
        if lesson.reviewed_content_hash != lesson_hash(lesson):
            issues.append(("review", f'lesson "{title}" changed after it was approved'))
    else:
        issues.append(("review", f'lesson "{title}" is not approved yet ({status})'))

    provenance = effective_provenance(lesson.content)
    if provenance["origin"] in AI_ORIGINS:
        evidence = "ai_evidence_legacy" if provenance.get("legacy_derived") else "ai_evidence"
        deterministic = provenance.get("generator") == "deterministic"
        if not provenance.get("generator"):
            issues.append((evidence, f'lesson "{title}" is AI-written but records no generator'))
        elif not deterministic and not (provenance.get("model") and provenance.get("prompt_version")):
            issues.append((evidence, f'lesson "{title}" is AI-written but records no model and prompt version'))
        marks = provenance["verification"].get("exercises") or {}
        approved_now = status == APPROVED and lesson.reviewed_content_hash == lesson_hash(lesson)
        for index, exercise in enumerate(exercises):
            if not _is_choice(exercise):
                continue
            mark = marks.get(_exercise_key(exercise, index))
            if mark in (VERIFIED, EDITED) or (mark == RETYPED and approved_now):
                continue
            if mark == RETYPED:
                issues.append(
                    (evidence, f'lesson "{title}" exercise #{index + 1} was re-typed after verification and needs approval')
                )
            else:
                issues.append((evidence, f'lesson "{title}" exercise #{index + 1} has no verified answer key'))
        if not str(lesson.outcome or "").strip().startswith("You can"):
            issues.append(("ai_outcome", f'lesson "{title}" is AI-written and needs a can-do outcome ("You can ...")'))
    return issues


async def _licence_issues(db: AsyncSession, course_id: uuid.UUID, lessons: list[Lesson]) -> list[str]:
    from app.models.content_agent import ContentProvenance, LessonVocabularyItem

    issues: list[str] = []
    course_row = await db.scalar(
        select(ContentProvenance.id).where(
            ContentProvenance.entity_type == "course", ContentProvenance.entity_id == course_id
        )
    )
    if course_row is None:
        issues.append("the course has no content-agent provenance record")
    rows = await db.execute(
        select(
            ContentProvenance.source_name,
            ContentProvenance.license_mode,
            ContentProvenance.license_id,
            ContentProvenance.attribution_text,
        )
        .join(
            LessonVocabularyItem,
            (LessonVocabularyItem.vocabulary_id == ContentProvenance.entity_id)
            & (LessonVocabularyItem.source_job_id == ContentProvenance.job_id),
        )
        .where(
            ContentProvenance.entity_type == "vocabulary",
            LessonVocabularyItem.lesson_id.in_([lesson.id for lesson in lessons]),
        )
        .distinct()
    )
    for source, mode, license_id, attribution in rows.all():
        if mode == "generated":
            continue
        if not license_id:
            issues.append(f"vocabulary from {source} has no licence id")
        elif license_id != "LicenseRef-Admin-Owned" and not str(attribution or "").strip():
            issues.append(f"vocabulary from {source} ({license_id}) has no attribution text")
    return issues


async def course_readiness(
    db: AsyncSession,
    course_id: uuid.UUID,
    *,
    lexicon: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Everything standing between this course and publication.

    Walks course -> unit -> lesson, the chain learners and the roadmap use
    (`Lesson.course_id` is a denormalized copy that can disagree).
    """
    result = await db.execute(
        select(Lesson)
        .join(Unit, Unit.id == Lesson.unit_id)
        .where(Unit.course_id == course_id)
        .order_by(Unit.order_index, Lesson.order_index)
    )
    lessons = list(result.scalars().all())
    course = await db.get(Course, course_id)

    blockers: list[dict[str, Any]] = []
    overridable: list[dict[str, Any]] = []
    counts = {
        "playable": 0,
        "review": 0,
        "ai_evidence": 0,
        "ai_evidence_legacy": 0,
        "ai_outcome": 0,
        "source_licence": 0,
        "level_fit": 0,
        "item_quality": 0,
    }

    if not lessons:
        blockers.append({"check": "playable", "message": "the course has no lessons yet", "lesson_id": None})
        counts["playable"] += 1

    for lesson in lessons:
        for check_id, message in _lesson_issues(lesson):
            counts[check_id] += 1
            item = {"check": check_id, "message": message, "lesson_id": str(lesson.id)}
            (overridable if check_id in OVERRIDABLE_CHECKS else blockers).append(item)

    if any(effective_provenance(lesson.content)["origin"] == "ai_agent" for lesson in lessons):
        for message in await _licence_issues(db, course_id, lessons):
            counts["source_licence"] += 1
            blockers.append({"check": "source_licence", "message": message, "lesson_id": None})

    # A caller that passes a lexicon (seeding) wants no remote calls.
    if course is not None and lexicon is None:
        quality = await _item_quality_issues(course, lessons, db=db)
        counts["item_quality"] = len(quality)
        overridable.extend(quality)

    level_fit_summary: dict[str, Any] | None = None
    if lessons and course is not None:
        from app.services.cefr_level_fit import MIN_LISTED_WORDS, course_level_fit

        view = {
            "title": course.title,
            "level": course.level,
            "lessons": [
                {"title": lesson.title, "exercises": exercises_of(lesson.content)} for lesson in lessons
            ],
        }
        fit = course_level_fit(view, lexicon) if lexicon is not None else await gate_level_fit(view)
        profile = fit.pop("profile")
        level_fit_summary = {**fit, "unlisted": profile["unlisted"], "counts": profile["counts"]}
        verdict = fit["verdict"]
        if verdict != "fits":
            if verdict == "unknown" and fit.get("reason") == "level service unavailable":
                message = "level fit is unknown: level service unavailable"
            elif verdict == "unknown":
                message = (
                    f"level fit is unknown: only {fit['listed']} listed words "
                    f"(needs {MIN_LISTED_WORDS}) or no declared CEFR level"
                )
            elif verdict == "too_hard":
                message = (
                    f"too hard for {fit['declared']}: {fit['above_share'] * 100:.1f}% of listed words "
                    "sit above the declared level"
                )
            else:
                message = (
                    f"too easy for {fit['declared']}: only {fit['near_or_above_share'] * 100:.1f}% of listed "
                    "words are at or just below the declared level"
                )
            counts["level_fit"] += 1
            overridable.append({"check": "level_fit", "message": message, "detail": level_fit_summary})

    checks = [
        _check("playable", "Every lesson is playable", counts["playable"]),
        _check("review", "Every lesson is approved and unchanged since", counts["review"]),
        _check("ai_evidence", "AI lessons record generator, model, prompt version and verified answer keys", counts["ai_evidence"]),
        _check(
            "ai_evidence_legacy",
            "AI lessons written before evidence tracking record model, prompt version and verified answer keys",
            counts["ai_evidence_legacy"],
            overridable=True,
        ),
        _check("ai_outcome", "AI lessons have a can-do outcome", counts["ai_outcome"]),
        _check("source_licence", "Content-agent sources carry a licence and attribution", counts["source_licence"]),
        _check("level_fit", "Vocabulary fits the declared CEFR level", counts["level_fit"], overridable=True),
        _check("item_quality", "AI exercises follow the item-writing rules", counts["item_quality"], overridable=True),
    ]
    return {
        "course_id": str(course_id),
        "lesson_count": len(lessons),
        "checks": checks,
        "blockers": blockers,
        "overridable": overridable,
        "level_fit": level_fit_summary,
        "concept_coverage": concept_coverage(lesson.content for lesson in lessons),
        "lesson_hashes": {str(lesson.id): lesson_hash(lesson) for lesson in lessons},
        "ready": not blockers and not overridable,
    }


def unmet(report: Mapping[str, Any], overrides: Mapping[str, str] | None = None) -> list[dict[str, Any]]:
    """What still blocks publication once `overrides` (already `clean_overrides`-ed) are applied."""
    given = overrides or {}
    remaining = list(report["blockers"])
    remaining.extend(item for item in report["overridable"] if item["check"] not in given)
    return remaining


def publish_record(
    course_id: uuid.UUID,
    published_by: uuid.UUID | None,
    report: Mapping[str, Any],
    applied: Mapping[str, str],
) -> CoursePublishRecord:
    """The append-only evidence row for a draft -> published transition."""
    return CoursePublishRecord(
        course_id=course_id,
        published_by=published_by,
        gate_report={key: value for key, value in report.items() if key != "lesson_hashes"},
        overrides=[{"check": check, "reason": reason} for check, reason in applied.items()],
        lesson_hashes=dict(report["lesson_hashes"]),
    )


async def publish_if_ready(
    db: AsyncSession,
    course_id: uuid.UUID,
    *,
    published_by: uuid.UUID | None = None,
    overrides: Mapping[str, Any] | None = None,
) -> list[str]:
    """Publish the course through the gate. Returns what still blocks it (empty = published);
    a blocked course is left exactly as it was. The caller commits."""
    valid, problems = clean_overrides(overrides)
    report = await course_readiness(db, course_id)
    remaining = unmet(report, valid)
    if problems or remaining:
        return problems + [item["message"] for item in remaining]
    needed = {item["check"] for item in report["overridable"]}
    course = await db.get(Course, course_id)
    if course is None:
        return ["course not found"]
    course.is_published = True
    db.add(publish_record(course_id, published_by, report, {c: r for c, r in valid.items() if c in needed}))
    return []


SEED_REASON = "development seed"


async def publish_seeded(db: AsyncSession, course_id: uuid.UUID) -> list[str]:
    """Publish a development seed course through a publish record carrying the `seed`
    override. Only playability is still enforced. Refused in production; the caller commits.
    Returns what blocks it (empty = published)."""
    from app.core.config import settings

    if settings.is_production:
        raise RuntimeError("seed publishing is refused in production")
    report = await course_readiness(db, course_id, lexicon={})
    playable = [item["message"] for item in report["blockers"] if item["check"] == "playable"]
    if playable:
        return playable
    course = await db.get(Course, course_id)
    if course is None:
        return ["course not found"]
    course.is_published = True
    db.add(publish_record(course_id, None, report, {"seed": SEED_REASON}))
    return []


async def evidence_summary(db: AsyncSession) -> dict[str, Any]:
    """Per course: lessons by review state, and AI lessons whose evidence is missing."""
    rows = await db.execute(
        select(Course.id, Course.title, Course.is_published, Lesson).join(Lesson, Lesson.course_id == Course.id)
    )
    courses: dict[Any, dict[str, Any]] = {}
    for course_id, title, published, lesson in rows.all():
        entry = courses.setdefault(
            course_id,
            {
                "course_id": str(course_id),
                "title": title,
                "is_published": bool(published),
                "lessons": 0,
                "legacy": 0,
                "needs_review": 0,
                "approved": 0,
                "ai_lessons": 0,
                "ai_missing_evidence": 0,
            },
        )
        entry["lessons"] += 1
        entry[lesson.review_status if lesson.review_status in (LEGACY, APPROVED) else NEEDS_REVIEW] += 1
        if is_ai_origin(lesson.content):
            entry["ai_lessons"] += 1
            if any(check in ("ai_evidence", "ai_evidence_legacy") for check, _ in _lesson_issues(lesson)):
                entry["ai_missing_evidence"] += 1
    items = sorted(courses.values(), key=lambda item: (not item["is_published"], item["title"]))
    totals = {
        key: sum(item[key] for item in items)
        for key in ("lessons", "legacy", "needs_review", "approved", "ai_lessons", "ai_missing_evidence")
    }
    return {"courses": items, "totals": totals}
