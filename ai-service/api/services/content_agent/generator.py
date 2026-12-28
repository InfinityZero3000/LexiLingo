"""Content generation behind a replaceable interface: deterministic templates
or an LLM-backed mission generator, both producing the same artifact shape."""

from __future__ import annotations

import asyncio
from collections.abc import Iterable
from dataclasses import replace
import functools
import hashlib
import json
import logging
import os
import re
from typing import Protocol

import httpx
from pydantic import ValidationError

from api.core.groq_endpoint import groq_chat_url
from api.core.groq_key_pool import get_available_groq_key, record_groq_key_usage
from api.services.trace_cag.llm_client import _throttled_post_json, groq_key_used
from api.models.content_agent import (
    CourseArtifact,
    ExerciseArtifact,
    GenerationRequest,
    LessonArtifact,
    NormalizedSourceRecord,
    UnitArtifact,
    VocabularyArtifact,
)
from api.services.content_agent.item_rules import (
    LINT_UI_TYPES,
    MAX_PASSAGE_WORDS,
    MAX_STEM_WORDS,
    RULES_VERSION,
    _normalized,
    item_problems,
    lesson_problems,
    public_reason,
    stem_key,
)
from api.services.content_agent.planner import (
    CurriculumPlan,
    InsufficientVocabularyError,
    PlannedLesson,
)
from api.services.content_agent.policies import lesson_survives_verification
from api.services.content_agent.verification import verify_exercises
from api.services.content_agent.word_sheet import DELIBERATION, complete_vocabulary

logger = logging.getLogger(__name__)


class CourseGenerator(Protocol):
    course_tag: str
    warnings: list[str]
    used_stems: set[str]

    async def generate_lesson(
        self,
        planned_lesson: PlannedLesson,
        request: GenerationRequest,
        spares: list[NormalizedSourceRecord],
    ) -> LessonArtifact: ...

    async def generate_courses(
        self,
        plan: CurriculumPlan,
        request: GenerationRequest,
    ) -> list[CourseArtifact]: ...


def planned_lessons(plan: CurriculumPlan) -> list[PlannedLesson]:
    return [
        lesson
        for course in plan.courses
        for unit in course.units
        for lesson in unit.lessons
    ]


def assemble_courses(
    plan: CurriculumPlan,
    lessons: Iterable[LessonArtifact],
    course_tag: str,
) -> list[CourseArtifact]:
    """`lessons` are in `planned_lessons` order."""
    done = iter(lessons)

    def scoped_lesson(course_index: int, unit_index: int, lesson_index: int) -> LessonArtifact:
        # Lesson order starts over in each unit. Scope IDs at assembly so both
        # freshly generated and resumed lessons are unique across the artifact.
        lesson = next(done).model_copy(deep=True)

        def scoped_id(exercise_id: str) -> str:
            return _stable_id("exercise", course_index, unit_index, lesson_index, exercise_id)

        for exercise in lesson.exercises:
            exercise.id = scoped_id(exercise.id)
        if lesson.verification is not None:
            for key in ("exercises", "flags"):
                if key in lesson.verification:
                    lesson.verification[key] = {
                        scoped_id(exercise_id): value
                        for exercise_id, value in lesson.verification[key].items()
                    }
            if "dropped" in lesson.verification:
                lesson.verification["dropped"] = [
                    scoped_id(exercise_id) for exercise_id in lesson.verification["dropped"]
                ]
        return lesson

    return [
        CourseArtifact(
            title=course.title,
            description=course.description,
            level=course.level,
            tags=["generated", course_tag, course.level.value],
            units=[
                UnitArtifact(
                    title=unit.title,
                    description=f"Topic-based {course.level.value} practice.",
                    order_index=unit.order_index,
                    lessons=[
                        scoped_lesson(course_index, unit_index, lesson_index)
                        for lesson_index, _ in enumerate(unit.lessons)
                    ],
                )
                for unit_index, unit in enumerate(course.units)
            ],
        )
        for course_index, course in enumerate(plan.courses)
    ]


def _stable_id(*parts: object) -> str:
    payload = "|".join(str(part) for part in parts)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:20]


def _vocab_concept_id(record: NormalizedSourceRecord) -> str | None:
    if not record.word:
        return None
    slug = "_".join(record.word.strip().lower().split())
    return f"vocab:{slug}" if slug else None


_GRAMMAR_SOURCE_FILES = ("seed_graph.json", "01_grammar_gaps.json")
_GRAMMAR_ID = re.compile(r"concept:grammar\.([a-z0-9_]+)")
_SLUG = re.compile(r"[a-z0-9_]+")


@functools.lru_cache(maxsize=1)
def grammar_concept_slugs() -> frozenset[str]:
    """Grammar points the knowledge graph knows, so lesson ids meet chat diagnoses on one row."""
    kg_dir = os.getenv("KG_DATA_DIR", "").strip() or os.path.join(
        os.path.dirname(__file__), "..", "..", "..", "data", "kg"
    )
    slugs: set[str] = set()
    for name in _GRAMMAR_SOURCE_FILES:
        try:
            with open(os.path.join(kg_dir, name), encoding="utf-8") as handle:
                slugs.update(_GRAMMAR_ID.findall(handle.read()))
        except OSError:
            continue
    return frozenset(slugs)


def checked_concept_id(raw: object) -> str | None:
    """A generated concept id, or None when nothing could match it.

    Withheld ids keep the exercise but record no learner evidence for it.
    """
    if not isinstance(raw, str):
        return None
    kind, _, slug = raw.strip().lower().partition(":")
    if not _SLUG.fullmatch(slug):
        return None
    if kind == "vocab":
        return f"vocab:{slug}"
    if kind == "grammar":
        known = grammar_concept_slugs()
        return f"grammar:{slug}" if not known or slug in known else None
    return None


def _real_definition(record: NormalizedSourceRecord) -> str | None:
    return (record.definition or "").strip() or None


def _meaning(record: NormalizedSourceRecord) -> str | None:
    return (record.translation_vi or "").strip() or _real_definition(record)


def _cloze(example: str | None, word: str | None) -> tuple[str, str] | None:
    """The example with the word blanked, and the text that was blanked."""
    if not example or not word:
        return None
    found = list(re.finditer(rf"\b{re.escape(word)}\b", example, re.IGNORECASE))
    # A second occurrence would print the answer next to the gap.
    if len(found) != 1:
        return None
    match = found[0]
    return f"{example[: match.start()]}{{blank}}{example[match.end():]}", match.group(0)


def _matching_pairs(lesson: PlannedLesson, start: int) -> list[tuple[str, str]]:
    """Up to three word/meaning pairs. A "," or ":" inside a pair would be split
    by the grader, and a repeated meaning makes the pairing ambiguous."""
    words = list(lesson.vocabulary)
    pairs: list[tuple[str, str]] = []
    for record in words[start:] + words[:start]:
        meaning = _meaning(record)
        if not record.word or not meaning:
            continue
        if any(ch in text for ch in ",:" for text in (record.word, meaning)):
            continue
        if any(record.word == key or meaning == value for key, value in pairs):
            continue
        pairs.append((record.word, meaning))
        if len(pairs) == 3:
            break
    return pairs


def _true_false(
    lesson: PlannedLesson, lesson_key: tuple, start: int
) -> ExerciseArtifact | None:
    """A statement about what a lesson word means; false ones borrow another
    word's definition. Which of the two a lesson gets is fixed by its own key."""
    words = list(lesson.vocabulary)
    rotated = words[start:] + words[:start]
    defined = [r for r in rotated if r.word and _real_definition(r)]
    if not defined:
        return None
    target = defined[0]
    definition = _real_definition(target)
    answer = "True"
    if int(_stable_id(*lesson_key, "tf"), 16) % 2:
        other = next(
            (r for r in defined[1:] if _real_definition(r) != definition), None
        )
        if other is not None:
            definition, answer = _real_definition(other), "False"
    return ExerciseArtifact(
        id=_stable_id(*lesson_key, 7),
        type="true_false",
        ui_type="true_or_false",
        concept_id=_vocab_concept_id(target),
        question=f"True or false: the word '{target.word}' means \"{definition}\".",
        options=["True", "False"],
        correct_answer=answer,
        explanation=f"'{target.word}' means \"{_real_definition(target)}\".",
    )


def _choice_options(
    lesson: PlannedLesson,
    target_index: int,
) -> list[str]:
    words = [record.word or "" for record in lesson.vocabulary]
    target = words[target_index % len(words)]
    target_norm = _normalized(target).replace(" ", "")
    start = target_index % len(words)
    options: list[str] = []
    seen_norms: set[str] = set()
    for offset in range(len(words)):
        candidate = words[(start + offset) % len(words)]
        norm = _normalized(candidate).replace(" ", "")
        if candidate and norm and norm not in seen_norms:
            options.append(candidate)
            seen_norms.add(norm)
        if len(options) == 4:
            break
    if target and target_norm not in seen_norms and options:
        options[-1] = target
    return sorted(options)


def _matching_exercise(
    lesson: PlannedLesson, lesson_key: tuple, record: NormalizedSourceRecord
) -> ExerciseArtifact | None:
    pairs = _matching_pairs(lesson, 5)
    if len(pairs) < 2:
        return None
    return ExerciseArtifact(
        id=_stable_id(*lesson_key, 5),
        type="matching",
        ui_type="match_word_to_meaning",
        concept_id=_vocab_concept_id(record),
        question=f"Pair each word with its meaning: {', '.join(key for key, _ in pairs)}.",
        options=[key for key, _ in pairs] + [value for _, value in pairs],
        correct_answer=", ".join(f"{key}:{value}" for key, value in pairs),
    )


def _cloze_exercise(
    lesson_key: tuple, record: NormalizedSourceRecord
) -> ExerciseArtifact | None:
    blanked = _cloze(record.example, record.word)
    if blanked is None:
        return None
    question, answer = blanked
    # One letter admits too much ("The dog eats its f..." is food as well as feed).
    start = answer[: 2 if len(answer) > 3 else 1]
    return ExerciseArtifact(
        id=_stable_id(*lesson_key, 6),
        type="fill_blank",
        ui_type="fill_in_the_blank",
        concept_id=_vocab_concept_id(record),
        question=f"Complete the sentence: {question} (It starts with '{start}'.)",
        correct_answer=answer,
        explanation=_real_definition(record),
    )


def _base_exercises(lesson: PlannedLesson) -> list[ExerciseArtifact | None]:
    """One slot per template; a slot is None when the lesson's words cannot
    support it truthfully (no real definition, no usable example)."""
    vocabulary = list(lesson.vocabulary)
    first = vocabulary[0]
    second = vocabulary[1]
    third = vocabulary[2]
    fourth = vocabulary[3]
    fifth = vocabulary[4]
    sixth = vocabulary[5]
    seventh = vocabulary[6]
    lesson_key = (
        lesson.level.value,
        lesson.topic,
        lesson.order_index,
        ",".join(record.record_id for record in vocabulary),
    )

    exercises = [
        ExerciseArtifact(
            id=_stable_id(*lesson_key, 0),
            type="translate",
            ui_type="speaking_repeat",
            concept_id=_vocab_concept_id(first),
            question="Listen, then repeat the target phrase clearly.",
            correct_answer=first.example or first.word or "",
            explanation="Focus on clear rhythm and complete word sounds.",
        ),
        ExerciseArtifact(
            id=_stable_id(*lesson_key, 1),
            type="translate",
            ui_type="pronunciation_practice",
            concept_id=_vocab_concept_id(second),
            question="Pronounce the target word after the audio.",
            correct_answer=second.word or "",
            explanation="Speak slowly first, then repeat at a natural pace.",
        ),
        (
            ExerciseArtifact(
                id=_stable_id(*lesson_key, 2),
                type="fill_blank",
                ui_type="dictation",
                concept_id=_vocab_concept_id(third),
                question="Listen and type the complete sentence.",
                correct_answer=third.example,
                hint="Replay the audio and listen for word endings.",
            )
            if third.example
            else None
        ),
        ExerciseArtifact(
            id=_stable_id(*lesson_key, 3),
            type="multiple_choice",
            ui_type="listen_and_choose",
            concept_id=_vocab_concept_id(fourth),
            question="Listen and choose the word you hear.",
            options=_choice_options(lesson, 3),
            correct_answer=fourth.word or "",
        ),
        (
            ExerciseArtifact(
                id=_stable_id(*lesson_key, 4),
                type="multiple_choice",
                ui_type="multiple_choice",
                concept_id=_vocab_concept_id(fifth),
                question=f'Which lesson word means: "{_real_definition(fifth)}"?',
                options=_choice_options(lesson, 4),
                correct_answer=fifth.word or "",
            )
            if _real_definition(fifth)
            else None
        ),
        _matching_exercise(lesson, lesson_key, sixth),
        _cloze_exercise(lesson_key, seventh),
        _true_false(lesson, lesson_key, 7),
        (
            ExerciseArtifact(
                id=_stable_id(*lesson_key, 8),
                type="translate",
                ui_type="translation_choice",
                concept_id=_vocab_concept_id(first),
                question=f"Choose the English lesson word for: {first.translation_vi}",
                options=_choice_options(lesson, 0),
                correct_answer=first.word or "",
            )
            if (first.translation_vi or "").strip()
            else None
        ),
        (
            ExerciseArtifact(
                id=_stable_id(*lesson_key, 9),
                type="reorder",
                ui_type="arrange_the_sentence",
                concept_id=_vocab_concept_id(second),
                question="Arrange the words into a correct sentence.",
                options=second.example.rstrip(".").split(),
                correct_answer=second.example,
            )
            if second.example
            else None
        ),
    ]
    return exercises


def _knowledge_count(request: GenerationRequest) -> int:
    mix = request.exercise_mix
    return request.exercises_per_lesson - mix.speaking - mix.listening


def _ensure_can_do_outcome(outcome: object, topic: str, level: str) -> str:
    """Every AI-origin lesson must carry a 'You can ...' outcome to pass the publish gate."""
    text = " ".join(str(outcome or "").split())
    if text and not DELIBERATION.search(text):
        lowered = text.lower()
        if lowered.startswith("you can ") or lowered == "you can":
            return "You can" + text[7:]
        for prefix in ("learners can ", "students can ", "learner can ", "student can "):
            if lowered.startswith(prefix):
                return "You can " + text[len(prefix) :]
        if lowered.startswith("can "):
            return "You can " + text[4:]
    clean_topic = topic.replace("_", " ").strip() or "general"
    return f"You can understand and use {level} {clean_topic} vocabulary in context."


def _configured_exercises(
    lesson: PlannedLesson,
    request: GenerationRequest,
    knowledge: int | None = None,
) -> list[ExerciseArtifact]:
    words = list(lesson.vocabulary)
    targets = [record.word for record in words if record.word]
    selected: list[ExerciseArtifact] = []
    seen: set[tuple[str, str, str]] = set()
    groups = {"speaking": slice(0, 2), "listening": slice(2, 4), "knowledge": slice(4, None)}

    def append_from(group: str, count: int, offset: int = 0) -> None:
        taken = 0
        for strict in (True, False):
            # Each further round starts at other words, so no item is repeated.
            for start in range(0, len(words) * 3, 3):
                cut = start % len(words)
                rotated = replace(lesson, vocabulary=tuple(words[cut:] + words[:cut]))
                templates = [e for e in _base_exercises(rotated)[groups[group]] if e]
                turn = offset % len(templates) if templates else 0
                for exercise in templates[turn:] + templates[:turn]:
                    key = (exercise.ui_type, exercise.question, exercise.correct_answer)
                    if taken == count or key in seen:
                        continue
                    if (
                        strict
                        and exercise.ui_type in LINT_UI_TYPES
                        and item_problems(
                            exercise.model_dump(),
                            level=lesson.level.value,
                            targets=targets,
                            typed_ok=True,
                        )[0]
                    ):
                        continue
                    seen.add(key)
                    exercise.id = _stable_id(
                        lesson.level.value, lesson.topic, lesson.order_index, group, taken
                    )
                    selected.append(exercise)
                    taken += 1
                if taken == count:
                    return

    append_from("speaking", request.exercise_mix.speaking)
    append_from("listening", request.exercise_mix.listening)
    # Lessons start at different knowledge templates, so a course meets all of them.
    append_from(
        "knowledge",
        _knowledge_count(request) if knowledge is None else knowledge,
        offset=lesson.order_index,
    )
    return selected


def _deterministic_vocabulary(
    planned_lesson: PlannedLesson,
    level: object,
) -> list[VocabularyArtifact]:
    undefined = [r.word or "" for r in planned_lesson.vocabulary if not _real_definition(r)]
    if undefined:
        raise InsufficientVocabularyError(f"no definition for: {', '.join(undefined)}")
    return [
        VocabularyArtifact(
            word=record.word or "",
            definition=_real_definition(record),
            translation_vi=record.translation_vi,
            example=record.example,
            pronunciation=record.pronunciation,
            part_of_speech=record.part_of_speech,
            difficulty_level=level,
            topic=record.declared_topic,
            source_name=record.source_name,
            source_url=record.source_url,
            license_mode=record.license_mode.value,
            source_checksum=record.checksum,
            source_version=record.source_version,
            source_record_id=record.source_record_id,
            license_id=record.license_id,
            license_url=record.license_url,
            attribution_text=record.attribution_text,
            raw_checksum=record.raw_checksum,
            record_checksum=record.checksum,
            lineage=record.lineage,
            content_usage=(
                record.source_content_usage or record.content_usage.value
            ),
        )
        for record in planned_lesson.vocabulary
    ]


def _deterministic_lesson(
    planned_lesson: PlannedLesson,
    level: object,
    request: GenerationRequest,
) -> LessonArtifact:
    return LessonArtifact(
        title=planned_lesson.title,
        description=(
            f"Practice {level.value} vocabulary "
            f"for {planned_lesson.topic.replace('_', ' ')}."
        ),
        outcome=_ensure_can_do_outcome(None, planned_lesson.topic, level.value),
        order_index=planned_lesson.order_index,
        vocabulary=_deterministic_vocabulary(planned_lesson, level),
        exercises=_configured_exercises(planned_lesson, request),
        estimated_minutes=max(10, request.exercises_per_lesson * 2),
        xp_reward=request.exercises_per_lesson * 2,
        generation_mode="template",
        model=None,
        prompt_version=None,
    )


class DeterministicCourseGenerator:
    """Local generator used by tests and deployments without model access."""

    course_tag = "cefr"
    model_name: str | None = None

    def __init__(self) -> None:
        self.warnings: list[str] = []
        # Questions the course already asks; the service fills it between calls.
        self.used_stems: set[str] = set()

    async def generate_lesson(
        self,
        planned_lesson: PlannedLesson,
        request: GenerationRequest,
        spares: list[NormalizedSourceRecord],
    ) -> LessonArtifact:
        completed, notes = await complete_vocabulary(planned_lesson, spares, call=None)
        self.warnings += notes
        return _deterministic_lesson(completed, completed.level, request)

    async def generate_courses(
        self,
        plan: CurriculumPlan,
        request: GenerationRequest,
    ) -> list[CourseArtifact]:
        self.warnings = []
        self.used_stems = set()
        spares = list(plan.spares)
        lessons = [
            await self.generate_lesson(lesson, request, spares)
            for lesson in planned_lessons(plan)
        ]
        return assemble_courses(plan, lessons, self.course_tag)


# Mirrors contracts/content-agent/exercise-types-v1.json — the contract file is
# not shipped in this image, so tests/test_content_contract_parity.py asserts
# the two stay identical.
# The base type is derived from ui_type, never taken from the model: qwen wrote
# "dialogue_completion" into "type", and the whole lesson fell back to templates.
UI_TYPE_TO_TYPE: dict[str, str] = {
    "multiple_choice": "multiple_choice",
    "true_or_false": "true_false",
    "fill_in_the_blank": "fill_blank",
    "arrange_the_sentence": "reorder",
    "translation_choice": "translate",
    "dialogue_completion": "fill_blank",
    "collocation_choice": "multiple_choice",
    "dictation": "fill_blank",
    "grammar_correction": "fill_blank",
    "image_based_choice": "multiple_choice",
    "listen_and_choose": "multiple_choice",
    "match_word_to_meaning": "matching",
    "vocabulary_flashcard": "multiple_choice",
    "pronunciation_practice": "translate",
    "reading_comprehension": "multiple_choice",
    "short_writing_answer": "fill_blank",
    "speaking_repeat": "translate",
    "categorization": "matching",
    "cognitive_fluidity": "matching",
}

# image_based_choice is supported by the app but excluded from generation: there
# is no image pipeline, so a question about a picture is unanswerable.
SUPPORTED_UI_TYPES: frozenset[str] = frozenset(UI_TYPE_TO_TYPE)

GENERATED_UI_TYPES: frozenset[str] = SUPPORTED_UI_TYPES - {"image_based_choice"}

PRODUCTION_UI_TYPES: frozenset[str] = frozenset(
    {
        "fill_in_the_blank",
        "dictation",
        "grammar_correction",
        "short_writing_answer",
        "dialogue_completion",
        "speaking_repeat",
        "pronunciation_practice",
    }
)

_GEMINI_URL_TEMPLATE = (
    "https://generativelanguage.googleapis.com/v1beta/models/"
    "{model}:generateContent?key={api_key}"
)


# What only a model can write; everything with a key derivable from the word sheet is code-built.
MODEL_UI_TYPES: tuple[str, ...] = (
    "dialogue_completion",
    "reading_comprehension",
    "collocation_choice",
    "grammar_correction",
    "short_writing_answer",
)
MAX_MODEL_ITEMS = 5
MAX_REWRITES = 2


# A quoted span, not an apostrophe inside a word ("didn't", "essay's"); the app's
# extractQuotedWord took "s introduction: " out of "a model essay's introduction: '...'".
_QUOTED = re.compile(
    r"(?<![A-Za-z])'((?:[^']|(?<=[A-Za-z])'(?=[A-Za-z])){3,}?)'(?![A-Za-z])"
    r'|"([^"]{3,})"|[\u2018\u201c]([^\u2019\u201d]{3,})[\u2019\u201d]'
)


def _unusable_exercise(raw_exercise: dict) -> str | None:
    fields = [raw_exercise.get(key) for key in ("question", "correct_answer", "explanation")]
    fields += [option for option in raw_exercise.get("options") or [] if isinstance(option, str)]
    if any(DELIBERATION.search(str(field or "")) for field in fields):
        return "the model's own deliberation leaked into the item"
    ui_type = raw_exercise.get("ui_type")
    if ui_type not in MODEL_UI_TYPES:
        return f"ui_type {ui_type!r} is not one the model may write"
    question = str(raw_exercise.get("question") or "")
    if not question.strip() or not str(raw_exercise.get("correct_answer") or "").strip():
        return "question or correct_answer is empty"
    if ui_type == "grammar_correction" and not _QUOTED.search(question):
        # The widget prints the quoted part as "Incorrect sentence"; without one it
        # printed the whole instruction there, gap and all.
        return "grammar_correction quotes no sentence to correct"
    return _widget_misfit(ui_type, question)


# What each widget shows (flutter-app/lib/features/learning/presentation/widgets/
# exercises/); an item shaped for another widget lost its question on screen.
def _widget_misfit(ui_type: str, question: str) -> str | None:
    if ui_type == "reading_comprehension" and ("{blank}" in question or not question.rstrip().endswith("?")):
        return "reading_comprehension needs a passage that ends in a question, with no {blank}"
    if ui_type == "dialogue_completion" and not re.search(r"\bA:.*\bB:", question, re.S):
        return "dialogue_completion needs 'A: ...' and 'B: ...' lines"
    if ui_type in {"dialogue_completion", "collocation_choice"} and "{blank}" not in question:
        return f"{ui_type} needs one {{blank}}"
    return None


MISSION_PROMPT_VERSION = "mission-v2"


def _mission_prompt(planned_lesson: PlannedLesson, level: object, wanted: int) -> str:
    words = ", ".join(
        f"{record.word} ({record.translation_vi})" if record.translation_vi else record.word or ""
        for record in planned_lesson.vocabulary
        if record.word
    )
    situation = planned_lesson.topic.replace("_", " ")
    grammar_list = ", ".join(sorted(grammar_concept_slugs())) or "any snake_case point"
    stem = MAX_STEM_WORDS.get(level.value, 60)
    passage = MAX_PASSAGE_WORDS.get(level.value, 200)
    return f"""
    Write exercises for one task-based English mission lesson.

    CEFR level: {level.value}
    Situation: {situation}
    Target words: {words}

    Return a JSON object with keys "title" (a short mission title, not a grammar topic),
    "outcome" (one sentence starting "You can...") and "exercises": exactly {wanted} objects:
      {{"ui_type": one of {", ".join(MODEL_UI_TYPES)},
        "phase": "pre_task" | "task_cycle" | "language_focus",
        "concept_id": "grammar:<point>" with a point from [{grammar_list}], or "vocab:<target word>",
        "question": "...", "options": [...], "correct_answer": "...", "explanation": "..."}}

    Shape of each type:
    - dialogue_completion: two lines "A: ..." and "B: ..." with one {{blank}}.
    - collocation_choice: a sentence with one {{blank}}; options are words a learner could confuse.
    - reading_comprehension: a 2-4 sentence passage, then one question ending in "?". No {{blank}}.
    - grammar_correction: an instruction quoting a wrong sentence ('She go to work.'); options are
      versions of that sentence, exactly one of them correct and different from the quoted one.
    - short_writing_answer: a task answered in one sentence, worded "In English, ..."; "correct_answer" is a
      model answer, no "options", no {{blank}}. At most ONE exercise of this type.

    Rules checked by a program; an item that breaks one is rejected:
    1. Every type except short_writing_answer has 3 or 4 different options; "correct_answer" is one
       of them, copied exactly. Never "all of the above", "none of the above" or "both A and B".
    2. Only one option may be possible: the sentence or the other speaker's line must rule out each
       wrong option. Options are different real words, never spelling variants or invented forms.
    3. Never write the answer in the question.
    4. No "a {{blank}}" or "an {{blank}}" unless every option fits that article.
    5. Use at least one target word in every exercise.
    6. Apart from the target words, use only words a {level.value} learner knows.
    7. A question is at most {stem} words ({passage} for reading_comprehension).
    8. Natural English a native speaker would say; each question is about this situation.
    9. There are no pictures or audio. Never repeat a question.
    """


def _rewrite_note(rejected: list[str], missing: int) -> str:
    if not rejected:
        return ""
    lines = "\n".join(f"    - {reason}" for reason in rejected)
    return (
        f"\n    These items were rejected:\n{lines}\n"
        f"    Write exactly {missing} new exercises that avoid these faults.\n"
    )


class LLMMissionGenerator(DeterministicCourseGenerator):
    """Mission-based generator: one LLM call per lesson, TBLT-shaped output.

    Falls back to the deterministic generator per-lesson on any error (missing
    API key, network failure, malformed response) so a job never fails outright
    because of a single bad LLM call.
    """

    course_tag = "mission"

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-2.5-flash",
        timeout_seconds: float = 45.0,
        max_attempts: int = 3,
    ) -> None:
        self._api_key = api_key
        self._url = _GEMINI_URL_TEMPLATE.format(model=model, api_key=api_key)
        self._timeout_seconds = timeout_seconds
        self._max_attempts = max_attempts
        self.model_name = model
        self.warnings: list[str] = []
        self.used_stems: set[str] = set()

    async def generate_lesson(
        self,
        planned_lesson: PlannedLesson,
        request: GenerationRequest,
        spares: list[NormalizedSourceRecord],
    ) -> LessonArtifact:
        if not self._api_key:
            note = "template fallback for every lesson: no API key"
            if note not in self.warnings:
                self.warnings.append(note)
            return await super().generate_lesson(planned_lesson, request, spares)

        async with httpx.AsyncClient() as client:

            async def call(prompt: str) -> dict:
                return await self._call_json(client, prompt, temperature=0.3)

            completed, notes = await complete_vocabulary(
                planned_lesson, spares, call=call, model=self.model_name
            )
            self.warnings += notes
            return await self._generate_lesson(client, completed, completed.level, request)

    async def _generate_lesson(
        self,
        client: httpx.AsyncClient,
        planned_lesson: PlannedLesson,
        level: object,
        request: GenerationRequest,
    ) -> LessonArtifact:
        wanted = min((_knowledge_count(request) + 1) // 2, MAX_MODEL_ITEMS)
        if wanted <= 0:
            return _deterministic_lesson(planned_lesson, level, request)
        try:
            title, outcome, written, flags = await self._write_items(
                client, planned_lesson, level, wanted
            )
            exercises = _configured_exercises(
                planned_lesson, request, _knowledge_count(request) - len(written)
            ) + written
            lesson = LessonArtifact(
                title=title,
                description=f"Mission: {planned_lesson.topic.replace('_', ' ')} ({level.value}).",
                outcome=_ensure_can_do_outcome(outcome, planned_lesson.topic, level.value),
                order_index=planned_lesson.order_index,
                vocabulary=_deterministic_vocabulary(planned_lesson, level),
                exercises=exercises,
                estimated_minutes=max(10, request.exercises_per_lesson * 2),
                xp_reward=request.exercises_per_lesson * 2,
                generation_mode="llm",
                model=self.model_name,
                prompt_version=MISSION_PROMPT_VERSION,
            )

            async def call(prompt: str) -> dict:
                return await self._call_json(client, prompt, temperature=0)

            kept, stats = await verify_exercises(
                lesson.exercises,
                level=level.value,
                lesson_title=lesson.title,
                topic=planned_lesson.topic.replace("_", " "),
                call=call,
            )
            if stats["dropped"]:
                self.warnings.append(
                    f'answer key disagreed in lesson "{lesson.title}": dropped '
                    f"{len(stats['dropped'])} of {stats['checked']} checked exercises"
                )
                if not lesson_survives_verification(kept):
                    raise ValueError(
                        f"only {len(kept)} of {len(lesson.exercises)} exercises survived verification"
                    )
            for exercise in kept:
                notes = flags.get(exercise.id, []) + stats["flags"].get(exercise.id, [])
                if notes:
                    stats["flags"][exercise.id] = notes
            stats["rules"] = RULES_VERSION
            targets = [record.word for record in planned_lesson.vocabulary if record.word]
            self.warnings += [
                f'lesson "{lesson.title}": {problem}' for problem in lesson_problems(kept, targets)
            ]
            self.used_stems |= {stem_key(e.model_dump()) for e in kept if e.ui_type in MODEL_UI_TYPES}
            return lesson.model_copy(update={"exercises": kept, "verification": stats})
        except (
            httpx.HTTPError,
            ValueError,
            ValidationError,
            KeyError,
            TypeError,
            # e.g. "No Groq key available (all rate limited)" — one throttled
            # lesson must not take the whole job down with it. VerificationUnavailable
            # is one too: an unchecked lesson is not shipped as model-written.
            RuntimeError,
        ) as exc:
            logger.warning(
                "LLM mission generation failed for lesson '%s', falling back to "
                "deterministic template: %s",
                planned_lesson.title,
                exc,
            )
            self.warnings.append(
                f'template fallback for lesson "{planned_lesson.title}": {exc}'
            )
            return _deterministic_lesson(planned_lesson, level, request)

    async def _write_items(
        self,
        client: httpx.AsyncClient,
        planned_lesson: PlannedLesson,
        level: object,
        wanted: int,
    ) -> tuple[str, str | None, list[ExerciseArtifact], dict[str, list[str]]]:
        """Model items that pass the rules, rewritten with the reasons when they do not."""
        targets = [record.word for record in planned_lesson.vocabulary if record.word]
        lesson_key = (
            level.value,
            planned_lesson.topic,
            planned_lesson.order_index,
            ",".join(record.record_id for record in planned_lesson.vocabulary),
        )
        prompt = _mission_prompt(planned_lesson, level, wanted)
        title, outcome = planned_lesson.title, None
        written: list[ExerciseArtifact] = []
        flags: dict[str, list[str]] = {}
        stems = set(self.used_stems)
        rejected: list[str] = []
        dropped: list[str] = []
        for attempt in range(MAX_REWRITES + 1):
            try:
                raw = await self._call_model(client, prompt + _rewrite_note(rejected, wanted - len(written)))
                items = list(raw["exercises"])
            except (httpx.HTTPError, ValueError, KeyError, TypeError, RuntimeError):
                # A failed rewrite keeps what already passed.
                if written:
                    break
                raise
            if attempt == 0:
                title, outcome = raw.get("title") or title, raw.get("outcome")
            rejected = []
            for item in items:
                if len(written) == wanted:
                    break
                if not isinstance(item, dict):
                    continue
                problem = _unusable_exercise(item)
                warnings: list[str] = []
                if not problem:
                    blocking, warnings = item_problems(item, level=level.value, targets=targets)
                    if stem_key(item) in stems:
                        blocking.append("repeats a question the course already asks")
                    if item["ui_type"] == "short_writing_answer" and any(
                        e.ui_type == "short_writing_answer" for e in written
                    ):
                        blocking.append("only one short_writing_answer per lesson")
                    problem = "; ".join(blocking)
                if not problem:
                    try:
                        exercise = ExerciseArtifact(
                            id=_stable_id(*lesson_key, "model", len(written)),
                            type=UI_TYPE_TO_TYPE[item["ui_type"]],
                            ui_type=item["ui_type"],
                            phase=item.get("phase") or "task_cycle",
                            concept_id=checked_concept_id(item.get("concept_id")),
                            question=item["question"],
                            options=item.get("options") or None,
                            correct_answer=item["correct_answer"],
                            explanation=item.get("explanation"),
                        )
                    except ValidationError:
                        problem = "a field has the wrong type or value"
                if problem:
                    rejected.append(f"{str(item.get('question'))[:80]!r}: {problem}")
                    dropped.append(public_reason(problem))
                    continue
                written.append(exercise)
                stems.add(stem_key(item))
                if warnings:
                    flags[exercise.id] = warnings
            if len(written) == wanted:
                break
        if dropped:
            self.warnings.append(
                f'rejected {len(dropped)} model items in lesson "{title}": '
                + "; ".join(dict.fromkeys(dropped))
            )
        if not written:
            reasons = "; ".join(dict.fromkeys(dropped)) or "none returned"
            raise ValueError(f"no model-written item passed ({reasons})")
        if len(written) < wanted:
            self.warnings.append(
                f'lesson "{title}": only {len(written)} of {wanted} model-written items passed; '
                "code-built items fill the rest"
            )
        return title, outcome, written, flags

    async def _call_model(self, client: httpx.AsyncClient, prompt: str) -> dict:
        return await self._call_json(client, prompt)

    async def _call_json(
        self,
        client: httpx.AsyncClient,
        prompt: str,
        temperature: float | None = None,
    ) -> dict:
        config: dict = {"responseMimeType": "application/json"}
        if temperature is not None:
            config["temperature"] = temperature
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": config,
        }
        last_error: Exception | None = None
        for attempt in range(self._max_attempts):
            try:
                response = await client.post(
                    self._url, json=payload, timeout=self._timeout_seconds
                )
            except httpx.HTTPError as exc:
                last_error = exc
                if attempt < self._max_attempts - 1:
                    await self._backoff(attempt)
                continue

            if response.status_code == 200:
                result = response.json()
                text_response = result["candidates"][0]["content"]["parts"][0]["text"]
                return json.loads(text_response)
            if response.status_code == 429 or response.status_code >= 500:
                last_error = httpx.HTTPStatusError(
                    f"Gemini returned {response.status_code}",
                    request=response.request,
                    response=response,
                )
                if attempt < self._max_attempts - 1:
                    await self._backoff(attempt)
                continue
            response.raise_for_status()

        raise last_error or RuntimeError("Gemini generation failed with no response")

    @staticmethod
    async def _backoff(attempt: int) -> None:
        await asyncio.sleep(min(15 * (attempt + 1), 30))


class GroqMissionGenerator(LLMMissionGenerator):
    """The same TBLT prompt, served by the Groq key pool.

    Gemini is the original backend, but a job silently degrades to the
    deterministic template when its key is rejected — which is what an expired
    GEMINI_API_KEY did. Groq keys are already pooled and rate-limited for the
    rest of the service, so the content agent can share them.
    """

    def __init__(
        self,
        model: str | None = None,
        timeout_seconds: float = 60.0,
        max_attempts: int = 3,
    ) -> None:
        super().__init__(
            api_key="groq-key-pool",
            timeout_seconds=timeout_seconds,
            max_attempts=max_attempts,
        )
        # Deliberately not falling back to GROQ_MODEL: that one names whatever
        # the short service calls use, and a whole lesson deserves the bigger
        # model when the two differ.
        self._model = (
            model or os.getenv("CONTENT_AGENT_GROQ_MODEL") or "qwen/qwen3.8-27b"
        )
        self.model_name = self._model

    async def _call_json(
        self,
        client: httpx.AsyncClient,
        prompt: str,
        temperature: float | None = None,
    ) -> dict:
        payload = {
            "model": self._model,
            "messages": [{"role": "user", "content": prompt}],
            "response_format": {"type": "json_object"},
            "temperature": 0.7 if temperature is None else temperature,
        }
        last_error: Exception | None = None
        for attempt in range(self._max_attempts):
            api_key = await get_available_groq_key(estimated_tokens=2000)
            if not api_key:
                last_error = RuntimeError("No Groq key available (all rate limited)")
                if attempt < self._max_attempts - 1:
                    await self._backoff(attempt)
                continue
            try:
                # One try each: this loop picks a fresh key and backs off by itself.
                response = await _throttled_post_json(
                    provider="groq",
                    url=groq_chat_url(),
                    payload=payload,
                    headers={"Authorization": f"Bearer {api_key}"},
                    timeout=self._timeout_seconds,
                    max_retries=1,
                )
            except httpx.HTTPError as exc:
                last_error = exc
                if attempt < self._max_attempts - 1:
                    await self._backoff(attempt)
                continue

            if response is None:
                last_error = RuntimeError("This Groq key is cooling down")
                if attempt < self._max_attempts - 1:
                    await self._backoff(attempt)
                continue
            if response.status_code == 200:
                data = response.json()
                await record_groq_key_usage(
                    groq_key_used(response, api_key), int((data.get("usage") or {}).get("total_tokens") or 2000)
                )
                return json.loads(data["choices"][0]["message"]["content"])
            if response.status_code == 429 or response.status_code >= 500:
                last_error = httpx.HTTPStatusError(
                    f"Groq returned {response.status_code}",
                    request=response.request,
                    response=response,
                )
                if attempt < self._max_attempts - 1:
                    await self._backoff(attempt)
                continue
            response.raise_for_status()

        raise last_error or RuntimeError("Groq generation failed with no response")
