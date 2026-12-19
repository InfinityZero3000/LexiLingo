import json

import httpx
import pytest

from api.models.content_agent import ExerciseArtifact, GenerationRequest
from api.services.content_agent.adapters import normalize_source_records
from api.services.content_agent.generator import (
    LLMMissionGenerator,
    _base_exercises,
    _configured_exercises,
)
from api.services.content_agent.item_rules import (
    item_problems,
    lesson_problems,
    public_reason,
)
from api.services.content_agent.planner import plan_curriculum
from api.services.content_agent.verification import verify_exercises

TARGETS = ["kitchen", "cook", "dinner"]
GOOD = {
    "ui_type": "collocation_choice",
    "question": "I {blank} dinner in the kitchen.",
    "options": ["cook", "read", "sleep"],
    "correct_answer": "cook",
}


def _problems(level: str = "A1", **change) -> tuple[list[str], list[str]]:
    return item_problems({**GOOD, **change}, level=level, targets=TARGETS)


def test_a_sound_item_raises_nothing():
    assert _problems() == ([], [])


@pytest.mark.parametrize(
    "change, reason",
    [
        ({"options": ["cook", "read"]}, "3 or 4 options"),
        ({"options": ["cook", "Cook.", "read"]}, "two options are the same"),
        ({"options": ["cook", "co ok", "read"]}, "two options are the same"),
        ({"options": ["read", "sleep", "run"]}, "exactly one option"),
        ({"options": ["cook", "read", "All of the above"]}, "all/none of the above"),
        ({"question": "We cook. I {blank} dinner."}, "already written"),
        ({"question": "I eat an {blank} for dinner.", "options": ["apple", "banana", "pear"],
          "correct_answer": "apple"}, "first letter"),
        ({"question": "I {blank} " + "and we eat " * 10 + "dinner."}, "A1 allows 20"),
        ({"question": "I {blank} it.", "options": ["see", "read", "like"], "correct_answer": "see"},
         "none of the lesson's words"),
        ({"question": "The bureaucratic committee will evaluate the dinner I {blank}."}, "words above A1"),
        ({"ui_type": "short_writing_answer", "question": "Say what you {blank} for dinner.",
          "options": [], "correct_answer": "I cook rice."}, "no {blank}"),
        ({"question": "I {blank} dinner in the {doc}."}, "only {blank}"),
        ({"ui_type": "short_writing_answer", "question": "Write what you cook for dinner.",
          "options": [], "correct_answer": "I cook rice."}, 'must say "in English"'),
    ],
)
def test_each_blocking_rule_names_its_fault(change, reason):
    assert any(reason in problem for problem in _problems(**change)[0])


@pytest.mark.parametrize(
    "change, note",
    [
        ({"correct_answer": "cook a very big and nice meal", "options":
          ["cook a very big and nice meal", "read", "sleep"]}, "much longer"),
        ({"options": ["cook", "never read", "sleep"]}, "always"),
        ({"question": "Which is NOT done in a kitchen at dinner?"}, "negative question"),
    ],
)
def test_each_warning_keeps_the_item(change, note):
    blocking, warnings = _problems(**change)
    assert not blocking
    assert any(note in warning for warning in warnings)


def test_a_passage_may_hold_its_own_answer_and_vietnamese_is_not_judged():
    passage = {
        "ui_type": "reading_comprehension",
        "question": "Tom is in the kitchen. He has rice. Where is Tom?",
        "options": ["In the kitchen", "In the car", "In the park"],
        "correct_answer": "In the kitchen",
    }
    assert item_problems(passage, level="A1", targets=TARGETS)[0] == []
    translation = {
        "ui_type": "translation_choice",
        "question": "Translate: kitchen",
        "options": ["nhà bếp", "phòng ngủ", "phòng khách"],
        "correct_answer": "nhà bếp",
    }
    assert item_problems(translation, level="A1", targets=TARGETS) == ([], [])


def test_reasons_that_leave_the_service_name_no_word_with_its_level():
    reason = "needs 3 or 4 options; 3 words above A1: bureaucratic, committee, evaluate"
    assert public_reason(reason) == "needs 3 or 4 options; 3 words above A1"


def _item(ui_type: str, question: str, answer: str, options=None, id_: str = "x") -> ExerciseArtifact:
    kinds = {"match_word_to_meaning": "matching", "arrange_the_sentence": "reorder"}
    return ExerciseArtifact(
        id=id_, type=kinds.get(ui_type, "fill_blank"), ui_type=ui_type,
        question=question, correct_answer=answer, options=options,
    )


def test_a_lesson_that_practises_few_words_one_way_is_reported_with_counts_only():
    problems = lesson_problems([_item("collocation_choice", "I {blank}.", "cook")], TARGETS)

    assert "only 1 of 3 lesson words are practised" in problems
    assert any("exercise types" in p for p in problems)
    assert any("produce language" in p for p in problems)


def _records(count: int = 10):
    return normalize_source_records(
        [
            {
                "record_id": f"upload:{index}",
                "word": f"word{index:02d}",
                "part_of_speech": "noun",
                "declared_cefr": "A1",
                "declared_topic": "daily_life",
                "definition": f"Meaning number {index}",
                "example": f"I like word{index:02d} very much.",
            }
            for index in range(count)
        ],
        source_name="admin_upload",
    )


def _planned(**request_fields):
    request = GenerationRequest(levels=["A1"], units_per_course=1, lessons_per_unit=1, **request_fields)
    plan = plan_curriculum(_records(), request)
    return plan.courses[0].units[0].lessons[0], request


def test_a_long_lesson_never_repeats_a_code_built_exercise():
    lesson, request = _planned(exercises_per_lesson=20, exercise_mix={"speaking": 6, "listening": 6})

    exercises = _configured_exercises(lesson, request)

    assert len(exercises) == 20
    assert len({(e.ui_type, e.question, e.correct_answer) for e in exercises}) == 20


def test_the_code_built_gap_gives_the_first_letter_and_skips_a_word_used_twice():
    lesson, _ = _planned()
    cloze = next(e for e in _base_exercises(lesson) if e and e.ui_type == "fill_in_the_blank")
    assert "{blank}" in cloze.question and cloze.question.endswith("(It starts with 'wo'.)")

    twice = lesson.vocabulary[6].model_copy(update={"example": "My word06 is a word06."})
    words = (*lesson.vocabulary[:6], twice, *lesson.vocabulary[7:])
    built = _base_exercises(type(lesson)(**{**lesson.__dict__, "vocabulary": words}))
    assert not any(e and e.ui_type == "fill_in_the_blank" for e in built)


def _gemini(body: dict) -> httpx.Response:
    return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": json.dumps(body)}]}}]})


async def _write(replies: list[list[dict]], *, used: set[str] = frozenset()):
    prompts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        prompts.append(json.loads(request.content)["contents"][0]["parts"][0]["text"])
        return _gemini({"title": "T", "exercises": replies[min(len(prompts), len(replies)) - 1]})

    lesson, _ = _planned()
    generator = LLMMissionGenerator(api_key="k", max_attempts=1)
    generator._url = "https://gemini.test/generate"
    generator.used_stems = set(used)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        _, _, written, _ = await generator._write_items(client, lesson, lesson.level, 1)
    return generator, prompts, written


def _collocation(question: str, options: list[str]) -> dict:
    return {"ui_type": "collocation_choice", "question": question, "options": options,
            "correct_answer": options[0]}


@pytest.mark.asyncio
async def test_a_rejected_item_is_rewritten_with_its_reason():
    bad = _collocation("I like {blank}.", ["word00", "word01"])
    good = _collocation("I like {blank} very much.", ["word00", "word01", "word02"])

    generator, prompts, written = await _write([[bad], [good]])

    assert [e.question for e in written] == [good["question"]]
    assert len(prompts) == 2 and "needs 3 or 4 options" in prompts[1]
    assert any(w.startswith("rejected 1 model items") for w in generator.warnings)


@pytest.mark.asyncio
async def test_a_question_the_course_already_asks_is_not_written_again():
    first = _collocation("I like {blank} very much.", ["word00", "word01", "word02"])
    second = _collocation("We see the {blank} now.", ["word00", "word01", "word02"])

    _, _, written = await _write([[first], [second]], used={"i like blank very much"})

    assert [e.question for e in written] == [second["question"]]


@pytest.mark.asyncio
async def test_rewrites_stop_after_two_tries():
    bad = _collocation("I like {blank}.", ["word00", "word01"])

    with pytest.raises(ValueError, match="no model-written item passed"):
        await _write([[bad]])


async def _judge(exercise: ExerciseArtifact, reply: dict):
    async def call(prompt: str) -> dict:
        return {"answers": [{"n": 0, **reply}]}

    return await verify_exercises([exercise], level="A1", lesson_title="L", call=call)


def _shown(exercise: ExerciseArtifact) -> dict:
    from api.services.content_agent.verification import _shown as shown

    return shown(0, exercise)


@pytest.mark.asyncio
async def test_matching_is_kept_only_when_the_judge_pairs_it_the_same_way():
    pairs = _item(
        "match_word_to_meaning", "Pair them.", "cat:an animal, car:a machine",
        ["cat", "car", "an animal", "a machine"],
    )
    assert _shown(pairs)["meanings"] != ["an animal", "a machine"]

    kept, _ = await _judge(pairs, {"pairs": [["car", "a machine"], ["cat", "an animal"]]})
    assert kept == [pairs]
    kept, stats = await _judge(pairs, {"pairs": [["cat", "a machine"], ["car", "an animal"]]})
    assert kept == [] and stats["dropped"] == ["x"]


@pytest.mark.asyncio
async def test_a_sentence_with_a_second_natural_order_is_dropped():
    arrange = _item(
        "arrange_the_sentence", "Order.", "Today I work.", ["Today", "I", "work"],
    )
    assert _shown(arrange)["words"] != ["Today", "I", "work"]

    kept, _ = await _judge(arrange, {"sentence": "today I work"})
    assert kept == [arrange]
    kept, _ = await _judge(arrange, {"sentence": "I work today."})
    assert kept == []


@pytest.mark.asyncio
async def test_the_judge_s_opinion_is_a_note_never_a_rejection():
    choice = _item("collocation_choice", "I {blank} dinner.", "cook", ["cook", "read", "sleep"])

    kept, stats = await _judge(choice, {"index": 0, "issues": ["unnatural", "made-up"]})

    assert kept == [choice]
    assert stats["flags"] == {"x": ["the second reading finds the English unnatural"]}


@pytest.mark.asyncio
async def test_an_item_the_judge_skipped_is_asked_again_before_it_is_judged():
    items = [
        _item("collocation_choice", f"Q{n} {{blank}}?", "a", ["a", "b", "c"], id_=str(n))
        for n in range(2)
    ]
    prompts: list[str] = []

    async def call(prompt: str) -> dict:
        prompts.append(prompt)
        return {"answers": [{"n": len(prompts) - 1, "index": 0}]}

    kept, stats = await verify_exercises(items, level="A1", lesson_title="L", call=call)

    assert kept == items and stats["agreed"] == 2
    assert "Q0" not in prompts[1] and "Q1" in prompts[1]


TYPED_FIX = {
    "ui_type": "grammar_correction",
    "question": "Correct the error: 'She go to work.' -> '{blank}'",
    "options": [],
    "correct_answer": "She goes to work.",
}


def _lint(**change):
    from api.services.content_agent.item_rules import lint_item

    return lint_item({**TYPED_FIX, **change}, level="B1", targets=[])


def test_a_typed_correction_must_say_what_to_change():
    blocking, _ = _lint()
    assert any("which word or tense" in problem for problem in blocking)


@pytest.mark.parametrize(
    "question",
    [
        "Change 'go' to the correct form. Correct the error: 'She go to work.' -> '{blank}'",
        "Use the present simple. Correct the error: 'She go to work.' -> '{blank}'",
        "Remove one word. Correct the error: 'She do go to work.' -> '{blank}'",
    ],
)
def test_a_scoped_typed_correction_passes(question):
    assert not any("which word or tense" in problem for problem in _lint(question=question)[0])


def test_words_inside_the_quoted_sentence_do_not_count_as_a_scope():
    blocking, _ = _lint(question="Correct the error: 'Change the word to go.' -> '{blank}'")
    assert any("which word or tense" in problem for problem in blocking)


def test_a_correction_with_options_is_not_asked_for_a_scope():
    item = {**TYPED_FIX, "options": ["She goes to work.", "She go to work.", "She going to work."]}
    from api.services.content_agent.item_rules import lint_item

    blocking, _ = lint_item(item, level="B1", targets=[])
    assert not any("which word or tense" in problem for problem in blocking)
