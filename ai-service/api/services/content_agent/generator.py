"""Content generation behind a replaceable interface: deterministic templates
or an LLM-backed mission generator, both producing the same artifact shape."""

from __future__ import annotations

import asyncio
import functools
import hashlib
import json
import logging
import os
import re
from typing import Protocol

import httpx
from pydantic import ValidationError

from api.core.groq_key_pool import get_available_groq_key
from api.services.trace_cag.llm_client import _qwen_reasoning_overrides
from api.models.content_agent import (
    CourseArtifact,
    ExerciseArtifact,
    GenerationRequest,
    LessonArtifact,
    NormalizedSourceRecord,
    UnitArtifact,
    VocabularyArtifact,
)
from api.services.content_agent.planner import (
    CurriculumPlan,
    PlannedLesson,
)
from api.services.content_agent.policies import lesson_survives_verification
from api.services.content_agent.verification import verify_exercises

logger = logging.getLogger(__name__)


class CourseGenerator(Protocol):
    async def generate_courses(
        self,
        plan: CurriculumPlan,
        request: GenerationRequest,
    ) -> list[CourseArtifact]: ...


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


def _generated_definition(record: NormalizedSourceRecord) -> str:
    if record.definition:
        return record.definition
    level = record.declared_cefr.value if record.declared_cefr else "CEFR"
    topic = record.declared_topic.replace("_", " ")
    return f"An original {level}-level word or phrase for discussing {topic}."


def _real_definition(record: NormalizedSourceRecord) -> str | None:
    return (record.definition or "").strip() or None


def _meaning(record: NormalizedSourceRecord) -> str | None:
    return (record.translation_vi or "").strip() or _real_definition(record)


def _cloze(example: str | None, word: str | None) -> tuple[str, str] | None:
    """The example with the word blanked, and the text that was blanked."""
    if not example or not word:
        return None
    match = re.search(rf"\b{re.escape(word)}\b", example, re.IGNORECASE)
    if not match:
        return None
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


def _generated_example(record: NormalizedSourceRecord) -> str:
    if record.example:
        return record.example
    topic = record.declared_topic.replace("_", " ")
    return f"We use {record.word} while talking about {topic}."


def _choice_options(
    lesson: PlannedLesson,
    target_index: int,
) -> list[str]:
    words = [record.word or "" for record in lesson.vocabulary]
    target = words[target_index % len(words)]
    start = target_index % len(words)
    options: list[str] = []
    for offset in range(len(words)):
        candidate = words[(start + offset) % len(words)]
        if candidate and candidate not in options:
            options.append(candidate)
        if len(options) == 4:
            break
    if target not in options:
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
    return ExerciseArtifact(
        id=_stable_id(*lesson_key, 6),
        type="fill_blank",
        ui_type="fill_in_the_blank",
        concept_id=_vocab_concept_id(record),
        question=f"Complete the sentence: {question}",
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
            correct_answer=_generated_example(first),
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
        ExerciseArtifact(
            id=_stable_id(*lesson_key, 2),
            type="fill_blank",
            ui_type="dictation",
            concept_id=_vocab_concept_id(third),
            question="Listen and type the complete sentence.",
            correct_answer=_generated_example(third),
            hint="Replay the audio and listen for word endings.",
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
                question=f"Choose the English lesson word for: {_meaning(first)}",
                options=_choice_options(lesson, 0),
                correct_answer=first.word or "",
            )
            if _meaning(first)
            else None
        ),
        ExerciseArtifact(
            id=_stable_id(*lesson_key, 9),
            type="reorder",
            ui_type="arrange_the_sentence",
            concept_id=_vocab_concept_id(second),
            question="Arrange the words to form the sentence you hear.",
            options=_generated_example(second).rstrip(".").split(),
            correct_answer=_generated_example(second),
        ),
    ]
    return exercises


def _configured_exercises(
    lesson: PlannedLesson,
    request: GenerationRequest,
) -> list[ExerciseArtifact]:
    base = _base_exercises(lesson)
    groups = {
        "speaking": [e for e in base[:2] if e],
        "listening": [e for e in base[2:4] if e],
        "knowledge": [e for e in base[4:] if e],
    }
    selected: list[ExerciseArtifact] = []

    def append_from(group_name: str, count: int) -> None:
        templates = groups[group_name]
        for index in range(count if templates else 0):
            exercise = templates[index % len(templates)].model_copy(deep=True)
            exercise.id = _stable_id(
                lesson.level.value,
                lesson.topic,
                lesson.order_index,
                group_name,
                index,
            )
            selected.append(exercise)

    append_from("speaking", request.exercise_mix.speaking)
    append_from("listening", request.exercise_mix.listening)
    append_from(
        "knowledge",
        request.exercises_per_lesson
        - request.exercise_mix.speaking
        - request.exercise_mix.listening,
    )
    return selected


def _deterministic_vocabulary(
    planned_lesson: PlannedLesson,
    level: object,
) -> list[VocabularyArtifact]:
    return [
        VocabularyArtifact(
            word=record.word or "",
            definition=_generated_definition(record),
            translation_vi=record.translation_vi,
            example=_generated_example(record),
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

    async def generate_courses(
        self,
        plan: CurriculumPlan,
        request: GenerationRequest,
    ) -> list[CourseArtifact]:
        courses: list[CourseArtifact] = []
        for planned_course in plan.courses:
            units: list[UnitArtifact] = []
            for planned_unit in planned_course.units:
                lessons: list[LessonArtifact] = [
                    _deterministic_lesson(planned_lesson, planned_course.level, request)
                    for planned_lesson in planned_unit.lessons
                ]
                units.append(
                    UnitArtifact(
                        title=planned_unit.title,
                        description=(
                            f"Topic-based {planned_course.level.value} practice."
                        ),
                        order_index=planned_unit.order_index,
                        lessons=lessons,
                    )
                )
            courses.append(
                CourseArtifact(
                    title=planned_course.title,
                    description=planned_course.description,
                    level=planned_course.level,
                    tags=[
                        "generated",
                        "cefr",
                        planned_course.level.value,
                    ],
                    units=units,
                )
            )
        return courses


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


_PAIR_UI_TYPES = frozenset({"match_word_to_meaning", "categorization", "cognitive_fluidity"})


def _repair_pairs(raw_exercise: dict) -> str | None:
    """Make a pair item grader-shaped in place; return why it cannot be, or None."""
    # Mirrors the pair rule of exercise_shape_problems (backend app/models/course.py),
    # which refuses the whole artifact at apply. The model repeats the key inside
    # its value ("market: a place to buy food"), so that prefix is stripped first.
    options = [str(option).strip() for option in raw_exercise.get("options") or []]
    if len(options) < 4 or len(options) % 2:
        return "pair options must be every key then every value"
    half = len(options) // 2
    keys = options[:half]

    def bare(value: str) -> str:
        head, separator, tail = value.partition(":")
        return tail.strip() if separator and head.strip() in keys else value.strip()

    values = [bare(value) for value in options[half:]]
    pairs = [pair.split(":", 1) for pair in str(raw_exercise.get("correct_answer") or "").split(",")]
    if len(pairs) != half or any(len(pair) != 2 for pair in pairs):
        return "pair answer is not one key:value per key (a comma inside a value breaks it)"
    answer = [(key.strip(), bare(value)) for key, value in pairs]
    if {key for key, _ in answer} != set(keys) or any(value not in values for _, value in answer):
        return "pair answer does not match its options"
    raw_exercise["options"] = keys + values
    raw_exercise["correct_answer"] = ", ".join(f"{key}:{value}" for key, value in answer)
    return None


# The model thinking aloud inside a field ("Wait, 'visit' a cake is incorrect...").
# Learners see the explanation, and in production every item that carried such a
# note was itself wrong (a pair "polite:rude", "can I visit this cake?").
_DELIBERATION = re.compile(
    r"\blet's (?:refine|adjust|change|fix|rewrite|re-write|make it|use clear)\b"
    r"|\bactually,|\bwait,|\bon second thought\b|\bhmm\b"
    r"|\bthe (?:rule|schema|prompt|instructions?) (?:says|said|requires)\b",
    re.I,
)


# A quoted span, not an apostrophe inside a word ("didn't", "essay's"); the app's
# extractQuotedWord took "s introduction: " out of "a model essay's introduction: '...'".
_QUOTED = re.compile(
    r"(?<![A-Za-z])'((?:[^']|(?<=[A-Za-z])'(?=[A-Za-z])){3,}?)'(?![A-Za-z])"
    r'|"([^"]{3,})"|[\u2018\u201c]([^\u2019\u201d]{3,})[\u2019\u201d]'
)


def _words(text: str) -> list[str]:
    # Quote marks around a word ("'I / usually...'") are not part of it; "don't" keeps its own.
    return [w for w in (t.strip("'") for t in re.findall(r"[a-z0-9']+", text.lower())) if w]


def _gives_away_order(raw_exercise: dict) -> bool:
    answer = _words(str(raw_exercise.get("correct_answer") or ""))
    question = _words(str(raw_exercise.get("question") or ""))
    span = len(answer)
    return span > 1 and any(question[i : i + span] == answer for i in range(len(question) - span + 1))


def _unusable_exercise(raw_exercise: dict) -> str | None:
    fields = [raw_exercise.get(key) for key in ("question", "correct_answer", "explanation")]
    fields += [option for option in raw_exercise.get("options") or [] if isinstance(option, str)]
    if any(_DELIBERATION.search(str(field or "")) for field in fields):
        return "the model's own deliberation leaked into the item"
    ui_type = raw_exercise.get("ui_type")
    if ui_type not in GENERATED_UI_TYPES:
        # Unknown types render through a generic widget; image_based_choice has no image.
        return f"ui_type {ui_type!r} is not one the generator may use"
    if ui_type in _PAIR_UI_TYPES:
        return _repair_pairs(raw_exercise)
    if ui_type == "true_or_false" and "{blank}" in str(raw_exercise.get("question") or ""):
        return "true_or_false with an unfilled {blank}"
    if ui_type == "arrange_the_sentence" and _gives_away_order(raw_exercise):
        return "arrange_the_sentence question already shows the sentence in order"
    question = str(raw_exercise.get("question") or "")
    if ui_type == "grammar_correction" and not _QUOTED.search(question):
        # The widget prints the quoted part as "Incorrect sentence"; without one it
        # printed the whole instruction there, gap and all.
        return "grammar_correction quotes no sentence to correct"
    return _widget_misfit(ui_type, question, raw_exercise)


# What each widget shows (flutter-app/lib/features/learning/presentation/widgets/
# exercises/); an item shaped for another widget lost its question on screen.
_QUESTION_LIKE = re.compile(r"\?\s*$|^\s*(which|select|choose|true or false|identify)\b", re.I)


def _widget_misfit(ui_type: str, question: str, raw_exercise: dict) -> str | None:
    if ui_type in {"speaking_repeat", "pronunciation_practice"} and (
        raw_exercise.get("options") or _QUESTION_LIKE.search(question)
    ):
        return f"{ui_type} shows only the answer to read aloud, so a question or options never appear"
    if ui_type == "vocabulary_flashcard":
        word = _QUOTED.search(question)
        shown = next((g for g in word.groups() if g), "") if word else ""
        if not shown or len(shown.split()) > 3:
            return "vocabulary_flashcard must quote the one word whose meaning it asks"
    if ui_type == "reading_comprehension" and ("{blank}" in question or not question.rstrip().endswith("?")):
        return "reading_comprehension needs a passage that ends in a question, with no {blank}"
    if ui_type == "dialogue_completion" and not re.search(r"\bA:.*\bB:", question, re.S):
        return "dialogue_completion needs 'A: ...' and 'B: ...' lines"
    return None


MISSION_PROMPT_VERSION = "mission-v1"


def _mission_prompt(
    planned_lesson: PlannedLesson,
    level: object,
    request: GenerationRequest,
) -> str:
    words = ", ".join(
        f"{record.word} ({record.translation_vi})" if record.translation_vi else record.word or ""
        for record in planned_lesson.vocabulary
        if record.word
    )
    situation = planned_lesson.topic.replace("_", " ")
    production_list = ", ".join(sorted(PRODUCTION_UI_TYPES))
    ui_type_list = ", ".join(sorted(GENERATED_UI_TYPES))
    grammar_list = ", ".join(sorted(grammar_concept_slugs())) or "any snake_case point"
    return f"""
    Design one Task-Based Language Teaching (TBLT) mission lesson for an English learning app.

    Context:
    - CEFR Level: {level.value}
    - Situation/theme: {situation}
    - Target vocabulary to weave in naturally: {words}
    - Total exercises required: exactly {request.exercises_per_lesson}

    A "mission" is a real-world task the learner completes using English (e.g. ordering food,
    booking a hotel room, writing a short apology email) — not a bare grammar drill. Follow the
    TBLT 3-phase structure:
    1. pre_task — 1 exercise that introduces the situation/vocabulary (recognition is fine here).
    2. task_cycle — the majority of exercises: the learner produces language to progress through
       the situation.
    3. language_focus — 1-2 exercises at the end that isolate a grammar/vocabulary point that came
       up during the task.

    Rules:
    1. Return a JSON object with keys "title", "outcome", "exercises".
    2. "title" is a short mission title (not a grammar topic name), e.g. "Book a hotel room by phone".
    3. "outcome" is one can-do sentence starting with "You can...", describing what the learner will
       be able to do after this mission.
    4. "exercises" is a list of exactly {request.exercises_per_lesson} objects, each matching:
       {{
         "ui_type": exactly one of these {len(GENERATED_UI_TYPES)} values — any other value is
           rejected: {ui_type_list},
         "phase": "pre_task" | "task_cycle" | "language_focus",
         "concept_id": "...", // stable slug for the single grammar point or vocabulary word this
           exercise tests, e.g. "grammar:past_simple", "grammar:present_perfect", "vocab:hotel".
           Use "grammar:<point>" with a point from this list when the exercise tests a grammar
           structure: {grammar_list}; or "vocab:<word_lowercase>" when it is purely testing recall
           of one target word. Any other id is discarded.
         "question": "...", // use the literal string '{{blank}}' for any gap-fill/dictation/dialogue exercise
         "options": [...],  // only for choice/matching-type exercises
         "correct_answer": "...",
         "explanation": "..." // optional, brief
       }}
    5. At least ONE exercise must use a production ui_type from this list: {production_list}.
       Recognition-only (pure multiple-choice) missions are not acceptable.
    6. Exercises must stay connected to the single situation/theme above — do not generate
       unrelated single-sentence grammar drills.
    7. Difficulty must match {level.value} CEFR level.
    8. Shape rules the app enforces when rendering and grading:
       - match_word_to_meaning / categorization / cognitive_fluidity: "options" lists every key
         first and then every value in the same order, and "correct_answer" is
         "key1:value1, key2:value2" (comma-separated, never any other separator).
       - arrange_the_sentence: "options" is the words of the sentence in shuffled order (one word
         per item, each word exactly once, same capitalisation, no extra words) and
         "correct_answer" is the full sentence made of exactly those words.
       - true_or_false: "options" is exactly ["True", "False"], "correct_answer" is "True" or "False",
         and the question is a complete statement (no '{{blank}}').
       - fill_in_the_blank / dialogue_completion / dictation: the question contains '{{blank}}' and
         "correct_answer" is the text that replaces it; never put '{{blank}}' in "correct_answer".
       - multiple_choice / reading_comprehension / vocabulary_flashcard / collocation_choice /
         listen_and_choose / translation_choice: "options" has 3 or 4 items.
       - every other type with "options": "correct_answer" must repeat one option verbatim.
       - There are no pictures: never ask the learner to look at a picture, image or photo.
       - Each ui_type has its own screen; write for it:
         speaking_repeat / pronunciation_practice: "correct_answer" is the sentence to say aloud,
           no "options", and the question is not a quiz question.
         vocabulary_flashcard: the question quotes one target word ('kitchen'); the options are
           meanings and "correct_answer" is the right meaning.
         reading_comprehension: a short passage followed by one question ending in "?".
         dialogue_completion: two lines "A: ..." and "B: ...", one of them holding '{{blank}}'.
         grammar_correction: the question quotes the wrong sentence ('She go to work.') and
           "correct_answer" is the corrected sentence.
    9. Write each "question" around this mission's own content. Never reuse a generic
       instruction such as "Match the words with their meanings" — name what is being
       matched, completed or said.
    """


class LLMMissionGenerator:
    """Mission-based generator: one LLM call per lesson, TBLT-shaped output.

    Falls back to the deterministic generator per-lesson on any error (missing
    API key, network failure, malformed response) so a job never fails outright
    because of a single bad LLM call.
    """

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

    async def generate_courses(
        self,
        plan: CurriculumPlan,
        request: GenerationRequest,
    ) -> list[CourseArtifact]:
        self.warnings = []
        if not self._api_key:
            self.warnings.append("template fallback for every lesson: no API key")
            return await DeterministicCourseGenerator().generate_courses(plan, request)

        courses: list[CourseArtifact] = []
        async with httpx.AsyncClient() as client:
            for planned_course in plan.courses:
                units: list[UnitArtifact] = []
                for planned_unit in planned_course.units:
                    lessons: list[LessonArtifact] = []
                    for planned_lesson in planned_unit.lessons:
                        lessons.append(
                            await self._generate_lesson(
                                client, planned_lesson, planned_course.level, request
                            )
                        )
                    units.append(
                        UnitArtifact(
                            title=planned_unit.title,
                            description=(
                                f"Topic-based {planned_course.level.value} practice."
                            ),
                            order_index=planned_unit.order_index,
                            lessons=lessons,
                        )
                    )
                courses.append(
                    CourseArtifact(
                        title=planned_course.title,
                        description=planned_course.description,
                        level=planned_course.level,
                        tags=["generated", "mission", planned_course.level.value],
                        units=units,
                    )
                )
        return courses

    async def _generate_lesson(
        self,
        client: httpx.AsyncClient,
        planned_lesson: PlannedLesson,
        level: object,
        request: GenerationRequest,
    ) -> LessonArtifact:
        try:
            raw = await self._call_model(client, planned_lesson, level, request)
            lesson = self._to_lesson_artifact(raw, planned_lesson, level, request)

            async def call(prompt: str) -> dict:
                return await self._call_json(client, prompt, temperature=0)

            kept, stats = await verify_exercises(
                lesson.exercises, level=level.value, lesson_title=lesson.title, call=call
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
            return lesson.model_copy(update={"exercises": kept, "verification": stats})
        except (
            httpx.HTTPError,
            ValueError,
            ValidationError,
            KeyError,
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

    async def _call_model(
        self,
        client: httpx.AsyncClient,
        planned_lesson: PlannedLesson,
        level: object,
        request: GenerationRequest,
    ) -> dict:
        return await self._call_json(
            client, _mission_prompt(planned_lesson, level, request)
        )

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

    def _to_lesson_artifact(
        self,
        raw: dict,
        planned_lesson: PlannedLesson,
        level: object,
        request: GenerationRequest,
    ) -> LessonArtifact:
        lesson_key = (
            level.value,
            planned_lesson.topic,
            planned_lesson.order_index,
            ",".join(record.record_id for record in planned_lesson.vocabulary),
        )
        exercises: list[ExerciseArtifact] = []
        dropped: list[str] = []
        for index, raw_exercise in enumerate(raw["exercises"]):
            # One unusable item used to send the whole lesson to the template
            # fallback (a single "listening_and_choose" did), or reach apply and
            # be refused there. Drop that item; the lesson goes on if enough is left.
            problem = _unusable_exercise(raw_exercise)
            if problem:
                dropped.append(f"#{index + 1} {problem}")
                continue
            exercises.append(
                ExerciseArtifact(
                    id=_stable_id(*lesson_key, index),
                    type=UI_TYPE_TO_TYPE[raw_exercise["ui_type"]],
                    ui_type=raw_exercise["ui_type"],
                    phase=raw_exercise.get("phase", "task_cycle"),
                    concept_id=checked_concept_id(raw_exercise.get("concept_id")),
                    question=raw_exercise["question"],
                    options=raw_exercise.get("options"),
                    correct_answer=raw_exercise["correct_answer"],
                    explanation=raw_exercise.get("explanation"),
                )
            )
        title = raw.get("title") or planned_lesson.title
        if dropped:
            self.warnings.append(
                f'dropped {len(dropped)} unusable exercises in lesson "{title}": '
                + "; ".join(dropped)
            )
        if not lesson_survives_verification(exercises):
            raise ValueError(
                f"only {len(exercises)} usable exercises ({'; '.join(dropped) or 'none dropped'})"
            )
        return LessonArtifact(
            title=title,
            description=(
                f"Mission: {planned_lesson.topic.replace('_', ' ')} ({level.value})."
            ),
            outcome=raw.get("outcome"),
            order_index=planned_lesson.order_index,
            vocabulary=_deterministic_vocabulary(planned_lesson, level),
            exercises=exercises,
            estimated_minutes=max(10, request.exercises_per_lesson * 2),
            xp_reward=request.exercises_per_lesson * 2,
            generation_mode="llm",
            model=self.model_name,
            prompt_version=MISSION_PROMPT_VERSION,
        )


_GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"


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
            # This is the fifth caller that posts to Groq with a raw client, so
            # it has to spread the override in by hand. Without it qwen writes
            # <think> prose, Groq's JSON validator answers 400, and every job
            # degrades to the deterministic template with nothing but a warning.
            **_qwen_reasoning_overrides(self._model),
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
                response = await client.post(
                    _GROQ_URL,
                    json=payload,
                    headers={"Authorization": f"Bearer {api_key}"},
                    timeout=self._timeout_seconds,
                )
            except httpx.HTTPError as exc:
                last_error = exc
                if attempt < self._max_attempts - 1:
                    await self._backoff(attempt)
                continue

            if response.status_code == 200:
                content = response.json()["choices"][0]["message"]["content"]
                return json.loads(content)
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
