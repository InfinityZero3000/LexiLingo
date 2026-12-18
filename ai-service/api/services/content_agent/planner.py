"""Deterministic CEFR/topic curriculum planning."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Iterable

from api.models.content_agent import (
    CEFR_LEVEL_ORDER,
    CEFRLevel,
    ContentUsage,
    GenerationRequest,
    NormalizedSourceRecord,
    PartOfSpeech,
)
from api.services.content_agent.topic_words import Scorer, one_per_word, rank_words

MIN_SPARE_WORDS = 10


class InsufficientVocabularyError(ValueError):
    """Raised when a selected level cannot fill one valid lesson."""


@dataclass(frozen=True)
class PlannedLesson:
    title: str
    order_index: int
    level: CEFRLevel
    topic: str
    vocabulary: tuple[NormalizedSourceRecord, ...]


@dataclass(frozen=True)
class PlannedUnit:
    title: str
    order_index: int
    topic: str
    lessons: tuple[PlannedLesson, ...]


@dataclass(frozen=True)
class PlannedCourse:
    title: str
    description: str
    level: CEFRLevel
    units: tuple[PlannedUnit, ...]


@dataclass(frozen=True)
class CurriculumPlan:
    courses: tuple[PlannedCourse, ...]
    catalog_size: int
    rejected_low_confidence: int
    # Next-best words, used when a planned word gets no usable definition.
    spares: tuple[NormalizedSourceRecord, ...] = ()


def topic_slug(value: str) -> str:
    slug = re.sub(r"[^\w]+", "_", value.casefold()).strip("_")
    return slug or "general"


def _title(value: str) -> str:
    return value.replace("_", " ").strip().title()


def _identity(record: NormalizedSourceRecord) -> tuple[str, PartOfSpeech]:
    return (record.word or "", record.part_of_speech)


def _preference(record: NormalizedSourceRecord) -> tuple[int, int, int, str]:
    usage_rank = {
        ContentUsage.METADATA_ONLY: 0,
        ContentUsage.LABEL_ONLY: 1,
        ContentUsage.FULL_TEXT: 2,
    }[record.content_usage]
    return (
        usage_rank,
        int(bool(record.definition)),
        int(bool(record.example)),
        record.record_id,
    )


def _deduplicate(
    records: Iterable[NormalizedSourceRecord],
) -> list[NormalizedSourceRecord]:
    catalog: dict[tuple[str, PartOfSpeech], NormalizedSourceRecord] = {}
    for record in records:
        if not record.word:
            continue
        key = _identity(record)
        existing = catalog.get(key)
        if existing is None or _preference(record) > _preference(existing):
            catalog[key] = record
    return sorted(
        catalog.values(),
        key=lambda record: (
            record.declared_topic,
            record.word or "",
            record.part_of_speech.value,
            record.record_id,
        ),
    )


def _take_cyclic_unique(
    records: list[NormalizedSourceRecord],
    *,
    start: int,
    count: int,
) -> tuple[NormalizedSourceRecord, ...]:
    selected: list[NormalizedSourceRecord] = []
    # By word, not (word, pos): one lesson must not teach "about" twice (adverb
    # and preposition), and the matching exercises key on the word.
    seen: set[str] = set()
    for offset in range(len(records)):
        record = records[(start + offset) % len(records)]
        word = (record.word or "").casefold()
        if word in seen:
            continue
        selected.append(record)
        seen.add(word)
        if len(selected) == count:
            break
    return tuple(selected)


def _course_title(title_focus: str | None, level: str) -> str:
    focus = (title_focus or "").strip()
    if not focus:
        return f"English {level} Foundations"
    # An admin who already wrote the level ("A2 Everyday Vocabulary") got "... A2" twice.
    if re.search(rf"\b{re.escape(level)}\b", focus, re.I):
        return focus
    return f"{focus} {level}"


def _take_ranked(
    ranked: list[NormalizedSourceRecord],
    used: set[str],
    count: int,
) -> tuple[NormalizedSourceRecord, ...]:
    chosen = [r for r in ranked if (r.word or "").casefold() not in used][:count]
    if len(chosen) < count:  # pool exhausted: reuse, as the unranked planner does
        taken = {(r.word or "").casefold() for r in chosen}
        chosen += [r for r in ranked if (r.word or "").casefold() not in taken][
            : count - len(chosen)
        ]
    used.update((r.word or "").casefold() for r in chosen)
    return tuple(chosen)


def _listed_words(
    level_records: list[NormalizedSourceRecord],
    request: GenerationRequest,
    level: str,
    needed: int,
) -> list[NormalizedSourceRecord]:
    """The admin's own word list, in their order, each word checked against the seed."""
    by_word = {
        (r.word or "").casefold(): r for r in one_per_word(level_records)
    }
    missing = [word for word in request.word_list if word not in by_word]
    if missing:
        raise InsufficientVocabularyError(
            f"not in the selected sources at {level}: {', '.join(missing[:20])}"
        )
    if len(request.word_list) < needed:
        raise InsufficientVocabularyError(
            f"the word list has {len(request.word_list)} words; {needed} are required"
        )
    return [by_word[word] for word in request.word_list]


def _shortage_detail(
    records: list[NormalizedSourceRecord], level: object, threshold: float
) -> str:
    """Why a level came up short, so the admin knows what to upload."""
    at_level = [r for r in records if r.word and r.declared_cefr == level]
    low = sum(1 for r in at_level if r.classification_confidence < threshold)
    unlabelled = sum(1 for r in records if r.word and r.declared_cefr is None)
    parts = [f"{len(at_level)} records are labelled {level.value}"]
    if low:
        parts.append(f"{low} of them are under the confidence threshold {threshold:g}")
    if unlabelled:
        parts.append(
            f"{unlabelled} have no CEFR label (reference sources such as OEWN and "
            "CMUdict never choose words)"
        )
    return f" ({'; '.join(parts)}). Upload a CSV or JSON with a declared_cefr column for this level."


def plan_curriculum(
    records: list[NormalizedSourceRecord],
    request: GenerationRequest,
    scorer: Scorer | None = None,
) -> CurriculumPlan:
    """Create stable topic units and lesson vocabulary allocations."""

    selected_levels = set(request.levels)
    rejected_low_confidence = sum(
        1
        for record in records
        if record.word
        and record.declared_cefr in selected_levels
        and record.classification_confidence < request.confidence_threshold
    )
    eligible = [
        record
        for record in records
        if record.word
        and record.declared_cefr in selected_levels
        and record.classification_confidence >= request.confidence_threshold
    ]
    catalog = _deduplicate(eligible)
    courses: list[PlannedCourse] = []
    spares: list[NormalizedSourceRecord] = []

    for level in sorted(request.levels, key=CEFR_LEVEL_ORDER.__getitem__):
        level_records = [
            record for record in catalog if record.declared_cefr == level
        ]
        distinct_words = {(record.word or "").casefold() for record in level_records}
        if len(distinct_words) < request.words_per_lesson:
            raise InsufficientVocabularyError(
                f"{level.value} has {len(distinct_words)} usable vocabulary records; "
                f"{request.words_per_lesson} are required"
                + _shortage_detail(records, level, request.confidence_threshold)
            )

        requested_topics = [
            topic_slug(topic)
            for topic in request.topic_focus
            if topic.strip()
        ]
        available_topics = sorted(
            {record.declared_topic for record in level_records}
        )
        topics = list(dict.fromkeys(requested_topics or available_topics or ["general"]))

        needed = (
            request.units_per_course
            * request.lessons_per_unit
            * request.words_per_lesson
        )
        spare_count = max(MIN_SPARE_WORDS, needed // 4)
        listed = (
            _listed_words(level_records, request, level.value, needed)
            if request.word_list
            else None
        )
        ranked: dict[str, list[NormalizedSourceRecord]] = {}
        if listed is None and requested_topics and scorer is not None:
            ranked = {t: rank_words(level_records, t, scorer) for t in topics}
            if any(len(pool) < request.words_per_lesson for pool in ranked.values()):
                raise InsufficientVocabularyError(
                    f"{level.value} has too few content words for one lesson"
                )

        units: list[PlannedUnit] = []
        used: set[str] = set()
        lesson_cursor = 0
        for unit_index in range(request.units_per_course):
            topic = topics[unit_index % len(topics)]
            topic_records = [
                record for record in level_records if record.declared_topic == topic
            ]
            other_records = [
                record for record in level_records if record.declared_topic != topic
            ]
            pool = one_per_word([*topic_records, *other_records])
            lessons: list[PlannedLesson] = []
            for lesson_index in range(request.lessons_per_unit):
                start = lesson_cursor * request.words_per_lesson
                if listed is not None:
                    vocabulary = tuple(listed[start : start + request.words_per_lesson])
                    used.update((r.word or "").casefold() for r in vocabulary)
                elif ranked:
                    vocabulary = _take_ranked(
                        ranked[topic], used, request.words_per_lesson
                    )
                else:
                    vocabulary = _take_cyclic_unique(
                        pool, start=start, count=request.words_per_lesson
                    )
                    used.update((r.word or "").casefold() for r in vocabulary)
                lessons.append(
                    PlannedLesson(
                        title=f"{_title(topic)} {lesson_index + 1}",
                        order_index=lesson_index,
                        level=level,
                        topic=topic,
                        vocabulary=vocabulary,
                    )
                )
                lesson_cursor += 1

            unit_suffix = (
                f" {unit_index // len(topics) + 1}"
                if request.units_per_course > len(topics)
                else ""
            )
            units.append(
                PlannedUnit(
                    title=f"{_title(topic)}{unit_suffix}",
                    order_index=unit_index,
                    topic=topic,
                    lessons=tuple(lessons),
                )
            )

        if listed is not None:
            reserve = listed
        elif ranked:
            reserve = one_per_word([r for pool in ranked.values() for r in pool])
        else:
            reserve = one_per_word(level_records)
        spares += [r for r in reserve if (r.word or "").casefold() not in used][
            :spare_count
        ]

        course_title = _course_title(request.title_focus, level.value)
        courses.append(
            PlannedCourse(
                title=course_title,
                description=(
                    f"An original {level.value} English course organized by topic."
                ),
                level=level,
                units=tuple(units),
            )
        )

    return CurriculumPlan(
        courses=tuple(courses),
        catalog_size=len(catalog),
        rejected_low_confidence=rejected_low_confidence,
        spares=tuple(spares),
    )


def plan_to_dict(plan: CurriculumPlan) -> dict:
    """JSON form, so a job's plan survives between per-lesson generate calls."""

    def dump(records: Iterable[NormalizedSourceRecord]) -> list[dict]:
        return [record.model_dump(mode="json") for record in records]

    return {
        "catalog_size": plan.catalog_size,
        "rejected_low_confidence": plan.rejected_low_confidence,
        "spares": dump(plan.spares),
        "courses": [
            {
                "title": course.title,
                "description": course.description,
                "level": course.level.value,
                "units": [
                    {
                        "title": unit.title,
                        "order_index": unit.order_index,
                        "topic": unit.topic,
                        "lessons": [
                            {
                                "title": lesson.title,
                                "order_index": lesson.order_index,
                                "topic": lesson.topic,
                                "vocabulary": dump(lesson.vocabulary),
                            }
                            for lesson in unit.lessons
                        ],
                    }
                    for unit in course.units
                ],
            }
            for course in plan.courses
        ],
    }


def plan_from_dict(data: dict) -> CurriculumPlan:
    def load(rows: list[dict]) -> tuple[NormalizedSourceRecord, ...]:
        return tuple(NormalizedSourceRecord.model_validate(row) for row in rows)

    return CurriculumPlan(
        catalog_size=data["catalog_size"],
        rejected_low_confidence=data["rejected_low_confidence"],
        spares=load(data["spares"]),
        courses=tuple(
            PlannedCourse(
                title=course["title"],
                description=course["description"],
                level=CEFRLevel(course["level"]),
                units=tuple(
                    PlannedUnit(
                        title=unit["title"],
                        order_index=unit["order_index"],
                        topic=unit["topic"],
                        lessons=tuple(
                            PlannedLesson(
                                title=lesson["title"],
                                order_index=lesson["order_index"],
                                level=CEFRLevel(course["level"]),
                                topic=lesson["topic"],
                                vocabulary=load(lesson["vocabulary"]),
                            )
                            for lesson in unit["lessons"]
                        ),
                    )
                    for unit in course["units"]
                ),
            )
            for course in data["courses"]
        ),
    )
