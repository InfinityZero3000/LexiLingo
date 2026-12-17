"""Topic word choice, the admin word list, and the checks on model-written entries."""

import json

import pytest

from api.models.content_agent import GenerationRequest
from api.services.content_agent.adapters import normalize_source_records
from api.services.content_agent.planner import (
    InsufficientVocabularyError,
    plan_curriculum,
    plan_from_dict,
    plan_to_dict,
)
from api.services.content_agent.word_sheet import (
    complete_vocabulary,
    definition_problems,
    example_problems,
)

WORDS = ["apple", "bank", "chair", "dog", "egg", "fish", "garden", "house",
         "interview", "job", "key", "lamp", "manager", "nose", "office", "pen"]
WORK = {"interview": 0.9, "job": 0.8, "manager": 0.7, "office": 0.6}


def _records(words=WORDS, level="A1", **extra):
    return normalize_source_records(
        [
            {
                "record_id": f"upload:{word}",
                "word": word,
                "part_of_speech": "noun",
                "declared_cefr": level,
                "definition": f"The meaning of entry {index}",
                **extra,
            }
            for index, word in enumerate(words)
        ],
        source_name="admin_upload",
    )


def _request(**extra):
    return GenerationRequest(
        levels=["A1"], units_per_course=1, lessons_per_unit=1, words_per_lesson=8, **extra
    )


def _scorer(topic, words):
    return [WORK.get(word, 0.1) for word in words]


def _words(plan):
    return [r.word for r in plan.courses[0].units[0].lessons[0].vocabulary]


def test_topic_words_come_first_by_similarity_not_alphabet():
    plan = plan_curriculum(_records(), _request(topic_focus=["job interview"]), _scorer)

    assert _words(plan)[:4] == ["interview", "job", "manager", "office"]
    assert {r.word for r in plan.spares}.isdisjoint(_words(plan))


def test_function_words_are_not_ranked_into_a_topic_lesson():
    records = [
        *_records(),
        *normalize_source_records(
            [{"record_id": "upload:she", "word": "she", "part_of_speech": "pronoun",
              "declared_cefr": "A1", "definition": "A female person"}],
            source_name="admin_upload",
        ),
    ]

    plan = plan_curriculum(records, _request(topic_focus=["work"]), lambda t, w: [1.0] * len(w))

    assert "she" not in _words(plan) + [r.word for r in plan.spares]


@pytest.mark.parametrize("topic", ["phỏng vấn", "travel đi"])
def test_a_topic_not_written_in_english_is_refused(topic):
    with pytest.raises(ValueError, match="English"):
        _request(topic_focus=[topic])


def test_the_admin_word_list_is_taught_in_order():
    chosen = ["pen", "office", "nose", "manager", "lamp", "key", "job", "interview", "house"]

    plan = plan_curriculum(_records(), _request(word_list=chosen))

    assert _words(plan) == chosen[:8]
    assert [r.word for r in plan.spares] == ["house"]


def test_a_listed_word_missing_from_the_sources_is_named():
    with pytest.raises(InsufficientVocabularyError, match="zebra"):
        plan_curriculum(_records(), _request(word_list=[*WORDS[:8], "zebra"]))


def test_a_short_word_list_is_refused():
    with pytest.raises(InsufficientVocabularyError, match="8 are required"):
        plan_curriculum(_records(), _request(word_list=WORDS[:5]))


def test_a_plan_survives_the_json_round_trip():
    plan = plan_curriculum(_records(), _request())

    assert plan_from_dict(json.loads(json.dumps(plan_to_dict(plan)))) == plan


@pytest.mark.parametrize(
    "example,problem",
    [
        ("I have a job interview today.", None),
        ("We had two interviews last week.", None),
        ("I like my new house.", "does not use"),
        ("Interview.", "words; write"),
        ("The interview was a bureaucratic evaluation procedure.", "above A1"),
    ],
)
def test_example_rules(example, problem):
    found = example_problems(example, "interview", "A1")

    assert (not found) if problem is None else any(problem in item for item in found)


@pytest.mark.parametrize(
    "definition,problem",
    [
        ("A talk with a person who may give you work.", None),
        ("An interview with a person.", "repeats"),
        ("A talk", "characters"),
        ("A bureaucratic evaluation procedure for prospective personnel.", "above A1"),
    ],
)
def test_definition_rules(definition, problem):
    found = definition_problems(definition, "interview", "A1")

    assert (not found) if problem is None else any(problem in item for item in found)


def _lesson(words=WORDS[:8], **extra):
    plan = plan_curriculum(_records(words, **extra), _request())
    return plan.courses[0].units[0].lessons[0]


@pytest.mark.asyncio
async def test_a_bad_model_example_is_retried_with_reasons_then_the_word_is_replaced():
    lesson = _lesson()
    spare = _records(["zoo"], example="We go to the zoo.")
    prompts = []

    async def call(prompt):
        prompts.append(prompt)
        rows = json.loads(prompt.split("WORDS (JSON): ")[1])
        return {"words": [
            {"word": row["word"],
             # "apple" never gets a sentence that uses it.
             "example": "I like this." if row["word"] == "apple" else f"I like my {row['word']}."}
            for row in rows
        ]}

    done, notes = await complete_vocabulary(lesson, list(spare), call=call, model="m")

    assert [r.word for r in done.vocabulary][0] == "zoo"
    assert "does not use 'apple'" in prompts[1]
    assert notes == ["replaced 'apple' with 'zoo': no usable definition or example"]
    written = done.vocabulary[1]
    assert written.example == f"I like my {written.word}."
    assert written.lineage["generated"] == {"fields": ["example"], "model": "m"}


@pytest.mark.asyncio
async def test_a_model_outage_with_definitions_still_missing_fails_the_step():
    lesson = _lesson()
    broken = [r.model_copy(update={"definition": None}) for r in lesson.vocabulary]
    lesson = lesson.__class__(**{**lesson.__dict__, "vocabulary": tuple(broken)})

    async def call(prompt):
        raise RuntimeError("all keys rate limited")

    with pytest.raises(RuntimeError, match="word definitions unavailable"):
        await complete_vocabulary(lesson, [], call=call)
