import json
import re

import httpx
import pytest

from api.models.content_agent import GenerationRequest
from api.services.content_agent.adapters import normalize_source_records
from api.services.content_agent.generator import (
    _unusable_exercise,
    PRODUCTION_UI_TYPES,
    DeterministicCourseGenerator,
    LLMMissionGenerator,
)
from api.services.content_agent.planner import InsufficientVocabularyError, plan_curriculum


def _records():
    return normalize_source_records(
        [
            {
                "record_id": f"upload:{index}",
                "word": f"word{index:02d}",
                "part_of_speech": "noun",
                "declared_cefr": "A1",
                "declared_topic": "daily_life",
                "definition": f"Owned definition {index}",
                "example": f"Owned example {index}",
            }
            for index in range(10)
        ],
        source_name="admin_upload",
    )


@pytest.mark.asyncio
async def test_generator_produces_default_exercise_mix_with_stable_ids():
    request = GenerationRequest(
        levels=["A1"],
        units_per_course=1,
        lessons_per_unit=1,
    )
    plan = plan_curriculum(_records(), request)
    generator = DeterministicCourseGenerator()

    first = await generator.generate_courses(plan, request)
    second = await generator.generate_courses(plan, request)

    exercises = first[0].units[0].lessons[0].exercises
    assert first == second
    assert len(exercises) == 10
    assert all(item.concept_id and item.concept_id.startswith("vocab:") for item in exercises)
    assert sum(item.ui_type in {"speaking_repeat", "pronunciation_practice"} for item in exercises) == 2
    assert sum(item.ui_type in {"dictation", "listen_and_choose"} for item in exercises) == 2
    assert len({item.id for item in exercises}) == 10
    assert all(item.question and item.correct_answer for item in exercises)

    choice_exercises = [item for item in exercises if item.type == "multiple_choice"]
    assert choice_exercises
    assert all(item.options and item.correct_answer in item.options for item in choice_exercises)


@pytest.mark.asyncio
async def test_generator_never_uses_restricted_metadata_body():
    records = [
        *_records(),
            *normalize_source_records(
                [
                    {
                        "record_id": "wikidata:Q61509",
                        "title": "Travel planning",
                        "declared_cefr": "A1",
                        "declared_topic": "daily_life",
                        "body": "RESTRICTED-SOURCE-BODY-MARKER",
                        "metadata": {"article_body": "RESTRICTED-METADATA-MARKER"},
                    }
                ],
                source_name="wikidata",
            ),
        ]
    request = GenerationRequest(
        levels=["A1"],
        units_per_course=1,
        lessons_per_unit=1,
    )
    plan = plan_curriculum(records, request)

    courses = await DeterministicCourseGenerator().generate_courses(plan, request)
    serialized = courses[0].model_dump_json()

    assert "RESTRICTED-SOURCE-BODY-MARKER" not in serialized
    assert "RESTRICTED-METADATA-MARKER" not in serialized


@pytest.mark.asyncio
async def test_generator_honors_configured_speaking_and_listening_mix():
    request = GenerationRequest(
        levels=["A1"],
        units_per_course=1,
        lessons_per_unit=1,
        exercises_per_lesson=8,
        exercise_mix={"speaking": 1, "listening": 3},
    )
    plan = plan_curriculum(_records(), request)

    courses = await DeterministicCourseGenerator().generate_courses(plan, request)
    exercises = courses[0].units[0].lessons[0].exercises

    assert len(exercises) == 8
    assert (
        sum(
            item.ui_type in {"speaking_repeat", "pronunciation_practice"}
            for item in exercises
        )
        == 1
    )
    assert (
        sum(
            item.ui_type in {"dictation", "listen_and_choose"}
            for item in exercises
        )
        == 3
    )


def _gemini_response(exercises: list[dict], title="Book a hotel room", outcome="You can book a hotel room."):
    body = json.dumps({"title": title, "outcome": outcome, "exercises": exercises})
    return httpx.Response(
        200,
        json={"candidates": [{"content": {"parts": [{"text": body}]}}]},
    )


def _is_blind_pass(request: httpx.Request) -> bool:
    return "QUESTIONS (one JSON" in request.content.decode()


def _gemini_json(body: dict) -> httpx.Response:
    return httpx.Response(
        200,
        json={"candidates": [{"content": {"parts": [{"text": json.dumps(body)}]}}]},
    )


def _shown(request: httpx.Request) -> list[dict]:
    prompt = json.loads(request.content)["contents"][0]["parts"][0]["text"]
    block = prompt.split("QUESTIONS (one JSON object per line):\n")[1].split("\n\n")[0]
    return [json.loads(line) for line in block.splitlines()]


def _answer(shown: dict, keys: dict[str, str], wrong: set[str]) -> dict:
    """A judge that knows the truth about `_rich_records` and the model items given."""
    if "match" in shown:
        pairs = [[w, f"Meaning number {int(w[4:])}"] for w in shown["match"]]
        return {"n": shown["n"], "pairs": pairs}
    if "words" in shown:
        word = next(w for w in shown["words"] if w.startswith("word"))
        return {"n": shown["n"], "sentence": f"I like {word} very much."}
    question = shown["question"]
    if question in keys:
        key = keys[question]
    elif found := re.search(r'means: "Meaning number (\d+)"', question):
        key = f"word{int(found[1]):02d}"
    else:
        found = re.search(r"'word(\d+)' means \"Meaning number (\d+)", question)
        key = "True" if int(found[1]) == int(found[2]) else "False"
    index = shown["options"].index(key)
    if question in wrong:
        index = (index + 1) % len(shown["options"])
    return {"n": shown["n"], "index": index}


def _routed(request: httpx.Request, exercises: list[dict], wrong: set[str] = frozenset()) -> httpx.Response:
    if _is_blind_pass(request):
        keys = {e["question"]: e.get("correct_answer") for e in exercises if "question" in e}
        return _gemini_json({"answers": [_answer(q, keys, wrong) for q in _shown(request)]})
    return _gemini_response(exercises)


def _model(ui_type: str, question: str, answer: str, options: list[str] | None = None, **extra) -> dict:
    return {"ui_type": ui_type, "question": question, "correct_answer": answer,
            **({"options": options} if options else {}), **extra}


_COLLOCATION = "I like {blank} very much."
_DIALOGUE = "A: Do you have the {blank}?\nB: Yes, here it is."
_READING = "Tom has a word03. He likes it. What does Tom have?"


def _llm_lesson() -> list[dict]:
    return [
        _model("collocation_choice", _COLLOCATION, "word00", ["word00", "word01", "word02"],
               phase="pre_task"),
        _model("dialogue_completion", _DIALOGUE, "word01", ["word01", "word05", "word06"],
               concept_id="grammar:modal_can_could"),
        _model("reading_comprehension", _READING, "A word03", ["A word03", "A word04", "A word05"],
               phase="language_focus"),
        _model("short_writing_answer", "In English, write one sentence about your day.", "I like word04."),
    ]


@pytest.mark.asyncio
async def test_llm_lesson_mixes_code_built_and_model_written_exercises():
    generator, lesson = await _run_lesson(lambda r: _routed(r, _llm_lesson()))

    written = [e for e in lesson.exercises if e.question in {i["question"] for i in _llm_lesson()}]
    assert len(lesson.exercises) == 8 and len(written) == 4
    assert [e.phase for e in written] == ["pre_task", "task_cycle", "language_focus", "task_cycle"]
    assert written[1].concept_id == "grammar:modal_can_could"
    assert any(e.ui_type in PRODUCTION_UI_TYPES for e in lesson.exercises)
    assert lesson.title == "Book a hotel room" and lesson.outcome == "You can book a hotel room."
    assert lesson.generation_mode == "llm"
    assert lesson.model == "gemini-2.5-flash" and lesson.prompt_version == "mission-v2"
    assert lesson.verification["method"] == "blind-answer-v2"
    assert lesson.verification["rules"] == "item-rules-v3"
    assert lesson.verification["status"] == "verified" and not lesson.verification["dropped"]
    assert not any("template fallback" in w for w in generator.warnings)


@pytest.mark.asyncio
async def test_llm_mission_generator_falls_back_to_deterministic_on_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="server error")

    request = GenerationRequest(
        levels=["A1"], units_per_course=1, lessons_per_unit=1, exercises_per_lesson=10
    )
    plan = plan_curriculum(_records(), request)
    generator = LLMMissionGenerator(api_key="test-key", max_attempts=1)
    generator._url = "https://gemini.test/generate"

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        lesson = await generator._generate_lesson(
            client, plan.courses[0].units[0].lessons[0], plan.courses[0].level, request
        )

    assert len(lesson.exercises) == 10
    assert lesson.title == plan.courses[0].units[0].lessons[0].title


@pytest.mark.asyncio
async def test_llm_mission_generator_uses_deterministic_when_no_api_key():
    request = GenerationRequest(levels=["A1"], units_per_course=1, lessons_per_unit=1)
    plan = plan_curriculum(_records(), request)
    generator = LLMMissionGenerator(api_key="")

    courses = await generator.generate_courses(plan, request)

    assert len(courses[0].units[0].lessons[0].exercises) == request.exercises_per_lesson


@pytest.mark.asyncio
async def test_groq_mission_generator_falls_back_when_every_key_is_throttled(
    monkeypatch,
):
    """A throttled pool must cost one lesson its mission, not the whole job."""
    from api.services.content_agent import generator as generator_module

    async def no_key(estimated_tokens: int = 600):
        return None

    monkeypatch.setattr(generator_module, "get_available_groq_key", no_key)

    request = GenerationRequest(levels=["A1"], units_per_course=1, lessons_per_unit=1)
    plan = plan_curriculum(_records(), request)

    # max_attempts=1: the retry backoff is 15s a go and buys the test nothing.
    courses = await generator_module.GroqMissionGenerator(
        max_attempts=1
    ).generate_courses(plan, request)

    exercises = courses[0].units[0].lessons[0].exercises
    assert exercises, "expected the deterministic template, not an empty lesson"


def test_groq_mission_generator_does_not_borrow_the_short_call_model(monkeypatch):
    """The short service calls run GROQ_MODEL with reasoning off; generating a
    whole lesson that way would be a silent quality drop."""
    from api.services.content_agent.generator import GroqMissionGenerator

    monkeypatch.setenv("GROQ_MODEL", "some/other-model")
    monkeypatch.delenv("CONTENT_AGENT_GROQ_MODEL", raising=False)

    assert GroqMissionGenerator()._model == "qwen/qwen3.8-27b"

    monkeypatch.setenv("CONTENT_AGENT_GROQ_MODEL", "openai/gpt-oss-20b")
    assert GroqMissionGenerator()._model == "openai/gpt-oss-20b"


@pytest.mark.asyncio
async def test_groq_mission_generator_sends_the_qwen_reasoning_override(monkeypatch):
    """Without it qwen writes <think> prose, Groq answers 400 json_validate_failed
    and every content-agent job silently degrades to the deterministic template."""
    from api.services.content_agent import generator as generator_module
    from api.services.trace_cag import llm_client

    seen: dict = {}

    async def fake_key(estimated_tokens: int = 600):
        return "test-key"

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(
            {"title": "t", "outcome": "You can book.", "exercises": [{
                "type": "fill_blank", "ui_type": "dictation", "phase": "task_cycle",
                "question": "Type {blank}.", "correct_answer": "room"}]})}}]})

    spent: list = []

    async def record(key: str, tokens: int):
        spent.append((key, tokens))

    monkeypatch.setattr(generator_module, "get_available_groq_key", fake_key)
    monkeypatch.setattr(generator_module, "record_groq_key_usage", record)
    gen = generator_module.GroqMissionGenerator(model="qwen/qwen3.8-27b")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        monkeypatch.setattr(llm_client, "_get_httpx_client", lambda _provider: client)
        await gen._call_model(client, "Return JSON.")

    assert spent == [("test-key", 2000)], "the shared key pool must know what a lesson cost"

    assert seen["reasoning_effort"] == "none"
    assert seen["response_format"] == {"type": "json_object"}


def test_non_qwen_generation_model_sends_no_override():
    from api.services.trace_cag.llm_client import _qwen_reasoning_overrides

    assert _qwen_reasoning_overrides("openai/gpt-oss-120b") == {}


def _rich_records(count: int = 10, *, definitions: bool = True, examples: bool = True):
    return normalize_source_records(
        [
            {
                "record_id": f"upload:{index}",
                "word": f"word{index:02d}",
                "part_of_speech": "noun",
                "declared_cefr": "A1",
                "declared_topic": "daily_life",
                **({"definition": f"Meaning number {index}"} if definitions else {}),
                **({"example": f"I like word{index:02d} very much."} if examples else {}),
            }
            for index in range(count)
        ],
        source_name="admin_upload",
    )


def _lesson_exercises(records, *, lessons_per_unit: int = 1):
    request = GenerationRequest(levels=["A1"], units_per_course=1, lessons_per_unit=lessons_per_unit)
    plan = plan_curriculum(records, request)
    return plan, request, plan.courses[0].units[0].lessons


def test_templates_are_marked_and_never_use_the_placeholder_definition():
    from api.services.content_agent.generator import _deterministic_lesson

    plan, request, lessons = _lesson_exercises(_rich_records())
    lesson = _deterministic_lesson(lessons[0], plan.courses[0].level, request)

    assert lesson.generation_mode == "template"
    assert lesson.verification is None
    assert "An original" not in lesson.model_dump_json(exclude={"vocabulary"})


def test_true_or_false_template_is_not_always_true():
    from api.services.content_agent.generator import _base_exercises

    answers = set()
    for order_index in range(12):
        plan, _, lessons = _lesson_exercises(_rich_records())
        lesson = lessons[0].__class__(**{**lessons[0].__dict__, "order_index": order_index})
        item = next(e for e in _base_exercises(lesson) if e and e.ui_type == "true_or_false")
        answers.add(item.correct_answer)
        meaning = item.question.split('means "')[1].rstrip('".')
        target = item.question.split("'")[1]
        owner = next(r for r in lesson.vocabulary if r.word == target)
        assert (meaning == owner.definition) == (item.correct_answer == "True")

    assert answers == {"True", "False"}


def test_matching_template_has_at_least_two_pairs_in_grader_shape():
    from api.services.content_agent.generator import _base_exercises

    _, _, lessons = _lesson_exercises(_rich_records())
    item = next(e for e in _base_exercises(lessons[0]) if e and e.ui_type == "match_word_to_meaning")

    half = len(item.options) // 2
    pairs = [p.split(":", 1) for p in item.correct_answer.split(", ")]
    assert half >= 2 and len(item.options) == half * 2
    assert len(pairs) == half
    assert [k for k, _ in pairs] == item.options[:half]
    assert [v for _, v in pairs] == item.options[half:]


def test_matching_is_dropped_when_pairs_cannot_be_written_safely():
    from api.services.content_agent.generator import _base_exercises

    records = normalize_source_records(
        [
            {
                "record_id": f"upload:{index}",
                "word": f"word{index:02d}",
                "part_of_speech": "noun",
                "declared_cefr": "A1",
                "declared_topic": "daily_life",
                "definition": "a thing, with a comma" if index else "",
            }
            for index in range(10)
        ],
        source_name="admin_upload",
    )
    _, _, lessons = _lesson_exercises(records)

    assert all(not e or e.ui_type != "match_word_to_meaning" for e in _base_exercises(lessons[0]))


def test_exercises_that_need_a_definition_are_dropped_without_one():
    from api.services.content_agent.generator import _base_exercises

    _, _, lessons = _lesson_exercises(_rich_records(definitions=False, examples=False))
    built = [e for e in _base_exercises(lessons[0]) if e]
    ui_types = {e.ui_type for e in built}

    assert not ui_types & {"true_or_false", "match_word_to_meaning", "fill_in_the_blank"}
    assert not ui_types & {"dictation", "arrange_the_sentence"}
    assert "We use" not in json.dumps([e.model_dump() for e in built])
    assert "An original" not in json.dumps([e.model_dump() for e in built])


@pytest.mark.asyncio
async def test_template_job_without_examples_still_has_exercises():
    request = GenerationRequest(levels=["A1"], units_per_course=1, lessons_per_unit=1)
    plan = plan_curriculum(_rich_records(examples=False), request)

    courses = await DeterministicCourseGenerator().generate_courses(plan, request)

    lesson = courses[0].units[0].lessons[0]
    assert lesson.exercises
    assert all(item.example is None for item in lesson.vocabulary)


@pytest.mark.asyncio
async def test_words_without_a_definition_stop_the_job_instead_of_getting_filler():
    request = GenerationRequest(levels=["A1"], units_per_course=1, lessons_per_unit=1)
    plan = plan_curriculum(_rich_records(definitions=False), request)

    with pytest.raises(InsufficientVocabularyError, match="no definition for: word00"):
        await DeterministicCourseGenerator().generate_courses(plan, request)


async def _run_lesson(handler, *, exercises_per_lesson: int = 8):
    # No speaking or listening slots: half the lesson is the model's.
    request = GenerationRequest(
        levels=["A1"], units_per_course=1, lessons_per_unit=1,
        exercises_per_lesson=exercises_per_lesson, exercise_mix={"speaking": 0, "listening": 0},
    )
    plan = plan_curriculum(_rich_records(), request)
    generator = LLMMissionGenerator(api_key="k", max_attempts=1)
    generator._url = "https://gemini.test/generate"
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        lesson = await generator._generate_lesson(
            client, plan.courses[0].units[0].lessons[0], plan.courses[0].level, request
        )
    return generator, lesson


@pytest.mark.asyncio
async def test_blind_pass_drops_the_exercise_whose_key_the_model_disagrees_with():
    generator, lesson = await _run_lesson(lambda r: _routed(r, _llm_lesson(), {_COLLOCATION}))

    assert lesson.generation_mode == "llm"
    assert _COLLOCATION not in [e.question for e in lesson.exercises]
    assert len(lesson.verification["dropped"]) == 1
    assert lesson.verification["agreed"] == lesson.verification["checked"] - 1
    assert any("answer key disagreed" in w for w in generator.warnings)


@pytest.mark.asyncio
async def test_the_base_type_comes_from_ui_type_not_from_the_model():
    # qwen wrote the ui_type into "type" ("dialogue_completion"); the schema refused it
    # and the whole lesson fell back to templates on production.
    exercises = _llm_lesson()
    exercises[1]["type"] = "dialogue_completion"

    generator, lesson = await _run_lesson(lambda r: _routed(r, exercises))

    dialogue = next(e for e in lesson.exercises if e.ui_type == "dialogue_completion")
    assert lesson.generation_mode == "llm" and dialogue.type == "fill_blank"


@pytest.mark.asyncio
async def test_one_unusable_item_is_dropped_and_the_lesson_stays_model_written():
    # Production: one "listening_and_choose" sent the whole lesson to the template.
    exercises = [
        _model("listening_and_choose", "Pick.", "a", ["a", "b", "c"]),
        _model("multiple_choice", "Pick word00.", "a", ["a", "b", "c"]),
        *_llm_lesson(),
    ]

    generator, lesson = await _run_lesson(lambda r: _routed(r, exercises))

    assert lesson.generation_mode == "llm"
    assert len(lesson.exercises) == 8
    assert any(
        w.startswith("rejected 2 model items") and "'listening_and_choose'" in w
        for w in generator.warnings
    )
    assert not any("template fallback" in w for w in generator.warnings)


@pytest.mark.asyncio
async def test_a_lesson_with_no_usable_model_item_falls_back_to_the_template():
    exercises = [_model("listening_and_choose", "Pick.", "a", ["a", "b", "c"])]

    generator, lesson = await _run_lesson(lambda r: _routed(r, exercises))

    assert lesson.generation_mode == "template"
    assert any("no model-written item passed" in w for w in generator.warnings)


@pytest.mark.asyncio
async def test_items_carrying_the_model_s_deliberation_or_no_sentence_to_correct_are_dropped():
    # All three production items with a "Let's refine... Actually..." explanation were wrong.
    leaked = _model("dialogue_completion", "A: Can I {blank} this word00?\nB: Yes.", "see",
                    ["see", "eat", "go"], explanation="Wait, that is incorrect. Let's change the context.")
    nothing_to_correct = _model("grammar_correction", "Correct the mistake about your word00.",
                                "He cooks.", ["He cook.", "He cooks.", "He cooking."])

    generator, lesson = await _run_lesson(
        lambda r: _routed(r, [leaked, nothing_to_correct, *_llm_lesson()])
    )

    warning = next(w for w in generator.warnings if w.startswith("rejected 2 model items"))
    assert "deliberation" in warning and "no sentence to correct" in warning


def test_course_title_does_not_repeat_the_level():
    from api.services.content_agent.planner import _course_title

    assert _course_title("A2 Everyday Vocabulary Starter", "A2") == "A2 Everyday Vocabulary Starter"
    assert _course_title("Everyday Vocabulary", "A2") == "Everyday Vocabulary A2"
    assert _course_title("  ", "B1") == "English B1 Foundations"


@pytest.mark.asyncio
async def test_blind_pass_never_shows_the_key_to_the_model():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        if _is_blind_pass(request):
            seen.append(request.content.decode())
        return _routed(request, _llm_lesson())

    await _run_lesson(handler)

    assert "correct_answer" not in seen[0] and _READING in seen[0]
    assert "Write one sentence" not in seen[0]


@pytest.mark.asyncio
async def test_unreachable_blind_pass_falls_back_to_the_template_with_a_warning():
    def handler(request: httpx.Request) -> httpx.Response:
        if _is_blind_pass(request):
            return httpx.Response(500, text="boom")
        return _gemini_response(_llm_lesson())

    generator, lesson = await _run_lesson(handler)

    assert lesson.generation_mode == "template"
    assert lesson.verification is None
    assert any(w.startswith('template fallback for lesson "') for w in generator.warnings)


@pytest.mark.asyncio
async def test_lesson_left_too_small_by_the_blind_pass_falls_back():
    def handler(request: httpx.Request) -> httpx.Response:
        if _is_blind_pass(request):
            return _gemini_json({"answers": []})
        return _gemini_response(_llm_lesson())

    generator, lesson = await _run_lesson(handler, exercises_per_lesson=4)

    assert lesson.generation_mode == "template"
    assert any("survived verification" in w for w in generator.warnings)


@pytest.mark.asyncio
async def test_fallback_warnings_reach_the_job_artifact(monkeypatch):
    from api.services.content_agent.service import ContentAgentService
    from api.services.content_agent.store import ContentAgentStore

    async def boom(*args, **kwargs):
        raise RuntimeError("provider down")

    generator = LLMMissionGenerator(api_key="k", max_attempts=1)
    monkeypatch.setattr(generator, "_call_model", boom)
    store = ContentAgentStore(ttl_seconds=60, max_records=50)
    service = ContentAgentService(store=store, generator=generator)
    request = GenerationRequest(levels=["A1"], units_per_course=1, lessons_per_unit=1)
    await store.append("job-1", _rich_records())

    artifact = await service.generate("job-1", request)

    assert any(
        w.startswith('template fallback for lesson "') and w.endswith("provider down")
        for w in artifact.quality.warnings
    )
    assert artifact.courses[0].units[0].lessons[0].generation_mode == "template"


def test_generated_concept_ids_meet_the_knowledge_graph_or_are_withheld():
    from api.services.content_agent.generator import checked_concept_id, grammar_concept_slugs

    assert "past_simple" in grammar_concept_slugs()
    assert checked_concept_id("grammar:past_simple") == "grammar:past_simple"
    assert checked_concept_id(" Grammar:Present_Perfect ") == "grammar:present_perfect"
    assert checked_concept_id("grammar:past_simple_tense") is None
    assert checked_concept_id("vocab:hotel") == "vocab:hotel"
    assert checked_concept_id("vocab:hotel room") is None
    assert checked_concept_id("skill:writing") is None
    assert checked_concept_id(None) is None


@pytest.mark.parametrize(
    "item, reason",
    [
        ({"ui_type": "multiple_choice", "question": "Pick.", "correct_answer": "a"}, "may write"),
        ({"ui_type": "reading_comprehension", "question": "Read the message. The {blank} is bad today.",
          "options": ["weather", "bus"], "correct_answer": "weather"}, "ends in a question"),
        ({"ui_type": "dialogue_completion", "question": "Complete: \"Hi Sarah, can I {blank} you?\"",
          "options": ["invite", "see"], "correct_answer": "invite"}, "'A: ...' and 'B: ...'"),
        ({"ui_type": "collocation_choice", "question": "Choose the verb.",
          "options": ["do", "make"], "correct_answer": "do"}, "needs one {blank}"),
        ({"ui_type": "grammar_correction", "question": "We {blank} to school every day.",
          "correct_answer": "go"}, "quotes no sentence"),
    ],
)
def test_items_shaped_for_another_widget_are_refused(item, reason):
    # Production audit 2026-12-02: each of these rendered without its question or with a raw gap.
    assert reason in _unusable_exercise(dict(item))


@pytest.mark.parametrize(
    "item",
    [
        {"ui_type": "reading_comprehension", "question": "Tom takes the bus at 8. When does Tom take the bus?",
         "options": ["At 8", "At 9"], "correct_answer": "At 8"},
        {"ui_type": "dialogue_completion", "question": "A: Can I {blank} you to the market?\nB: Yes, please!",
         "options": ["invite", "see"], "correct_answer": "invite"},
        {"ui_type": "grammar_correction", "question": "Correct this: 'You didn't sent the report.'",
         "correct_answer": "You didn't send the report."},
    ],
)
def test_items_shaped_for_their_widget_pass(item):
    assert _unusable_exercise(dict(item)) is None


def test_deterministic_and_normalized_outcomes_always_start_with_you_can():
    from api.services.content_agent.generator import _deterministic_lesson, _ensure_can_do_outcome

    assert _ensure_can_do_outcome(None, "technical_debt", "C1").startswith("You can ")
    assert _ensure_can_do_outcome("you can refactor legacy code.", "technical_debt", "C1") == (
        "You can refactor legacy code."
    )
    assert _ensure_can_do_outcome("Learners can discuss latency.", "technical_debt", "C1") == (
        "You can discuss latency."
    )
    assert _ensure_can_do_outcome("Master IT terms.", "technical_debt", "C1").startswith("You can ")

    plan, request, lessons = _lesson_exercises(_rich_records())
    lesson = _deterministic_lesson(lessons[0], plan.courses[0].level, request)
    assert lesson.outcome and lesson.outcome.startswith("You can ")


def test_configured_exercises_skip_long_dictionary_glosses_that_fail_publish_lint():
    from api.services.content_agent.generator import _configured_exercises
    from api.services.content_agent.item_rules import lint_item

    records = normalize_source_records(
        [
            {
                "record_id": f"u:{idx}",
                "word": f"item{idx}",
                "part_of_speech": "noun",
                "declared_cefr": "A1",
                "declared_topic": "daily_life",
                "definition": (
                    "a very long technical dictionary gloss with more than twenty words in total "
                    "so an A1 multiple choice stem built directly from it would fail the stem limit"
                    if idx < 4
                    else "a small daily tool"
                ),
                "translation_vi": f"vật {idx}",
            }
            for idx in range(10)
        ],
        source_name="admin_upload",
    )
    _, request, lessons = _lesson_exercises(records)
    targets = [r.word for r in lessons[0].vocabulary if r.word]
    exercises = _configured_exercises(lessons[0], request)

    for ex in exercises:
        blocking, _ = lint_item(ex.model_dump(), level="A1", targets=targets)
        assert not blocking, f"{ex.ui_type} failed lint: {blocking}"


@pytest.mark.asyncio
async def test_exercise_ids_are_unique_across_courses_and_repeated_topic_units():
    records = normalize_source_records(
        [
            {
                "record_id": f"upload:{level}:{index}",
                "word": f"{level.lower()}word{index:02d}",
                "part_of_speech": "noun",
                "declared_cefr": level,
                "declared_topic": "technology",
                "definition": f"Owned definition {index}",
                "example": f"An example about {level.lower()}word{index:02d}.",
            }
            for level in ("A1", "A2")
            for index in range(40)
        ],
        source_name="admin_upload",
    )
    request = GenerationRequest(levels=["A1", "A2"], units_per_course=2, lessons_per_unit=2)
    plan = plan_curriculum(records, request)
    generator = DeterministicCourseGenerator()
    first = await generator.generate_courses(plan, request)
    second = await generator.generate_courses(plan, request)
    exercises = [e for c in first for u in c.units for lesson in u.lessons for e in lesson.exercises]
    assert len(exercises) == 80
    assert len({e.id for e in exercises}) == 80
    assert first == second
    assert all([lesson.order_index for lesson in unit.lessons] == [0, 1] for c in first for unit in c.units)


@pytest.mark.asyncio
async def test_assembly_scopes_resumed_ids_and_preserves_verification_links():
    from dataclasses import replace
    from api.services.content_agent.generator import assemble_courses

    request = GenerationRequest(levels=["A1"], units_per_course=1, lessons_per_unit=1)
    plan = plan_curriculum(_records(), request)
    lesson = await DeterministicCourseGenerator().generate_lesson(
        plan.courses[0].units[0].lessons[0], request, []
    )
    old_id = lesson.exercises[0].id
    lesson.verification = {
        "method": "test",
        "status": "partial",
        "checked": 2,
        "exercises": {old_id: "verified", "dropped-id": "dropped"},
        "flags": {old_id: ["Review this answer"]},
        "dropped": ["dropped-id"],
    }
    before = lesson.model_dump()
    # A persisted lesson can carry the same old IDs as a lesson in another unit.
    unit = plan.courses[0].units[0]
    course = replace(plan.courses[0], units=(unit, replace(unit, order_index=1)))
    plan = replace(plan, courses=(course,))
    first = assemble_courses(plan, [lesson, lesson], "template")
    second = assemble_courses(plan, [lesson, lesson], "template")
    assert first == second
    assert lesson.model_dump() == before
    ids = [e.id for u in first[0].units for item in u.lessons for e in item.exercises]
    assert len(ids) == len(set(ids))
    for unit in first[0].units:
        result = unit.lessons[0]
        new_id = result.exercises[0].id
        assert new_id != old_id
        assert result.verification["exercises"][new_id] == "verified"
        assert result.verification["flags"][new_id] == ["Review this answer"]
        dropped_id = result.verification["dropped"][0]
        assert dropped_id != "dropped-id"
        assert result.verification["exercises"][dropped_id] == "dropped"
        assert result.exercises[0].model_dump(exclude={"id"}) == lesson.exercises[0].model_dump(exclude={"id"})
