"""Reading lessons from a pinned passage: every item is answerable from, and quotes, the excerpt."""
import re
import argparse
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import generate_reading_lessons as grl  # noqa: E402

from app.models.course import Course, Lesson, exercise_shape_problems  # noqa: E402
from app.services import reading_lessons as rl  # noqa: E402
from app.services.passage_source import PassageRefused  # noqa: E402

PARAGRAPHS = [
    "A penguin is a seabird that cannot fly. Penguins use their flippers to swim underwater. "
    "They live in the southern half of the world and eat fish and small sea animals.",
    "Most penguins have black backs and white fronts. This colour helps them hide from animals in the water. "
    "Many penguins live in large groups called colonies.",
]
PASSAGE = rl.excerpt(PARAGRAPHS, "B1")
MCQ = {
    "type": "mcq",
    "question": "What do penguins use to swim?",
    "options": ["Their flippers", "Their wings", "Their feet"],
    "answer": "Their flippers",
    "evidence": "Penguins use their flippers to swim underwater",
}
TF = {"type": "true_false", "statement": "Penguins can fly.", "answer": "False", "evidence": "A penguin is a seabird that cannot fly"}
COLONY = {
    "type": "mcq",
    "question": "What is a large group of penguins called?",
    "options": ["A colony", "A school", "A herd"],
    "answer": "A colony",
    "evidence": "Many penguins live in large groups called colonies",
}
FOOD = {
    "type": "mcq",
    "question": "What do penguins eat?",
    "options": ["Fish and small sea animals", "Grass", "Bread"],
    "answer": "Fish and small sea animals",
    "evidence": "They live in the southern half of the world and eat fish and small sea animals",
}
COLOUR = {
    "type": "mcq",
    "question": "What colour are the backs of most penguins?",
    "options": ["Black", "White", "Grey"],
    "answer": "Black",
    "evidence": "Most penguins have black backs and white fronts",
}


class FakeChat:
    def __init__(self, items, flip=(), also=None):
        self.items, self.flip, self.also, self.calls = items, set(flip), also or {}, []

    async def complete_json(self, *, system, user, label):
        self.calls.append(label)
        if label.endswith("write"):
            return {"items": self.items}
        results = []
        for item in rl.clean_items(self.items, PASSAGE):
            answer = "wrong" if item["answer"] in self.flip else item["answer"]
            supported = self.also.get(item["answer"], [item["answer"]]) if item["type"] == "mcq" else None
            results.append({"id": item["id"], "answer": answer, "supported": supported, "evidence": item["evidence"]})
        return {"results": results}


SOURCE = grl.load_manifest()[0]


@pytest.fixture(autouse=True)
def item_lint(monkeypatch):
    """Never reach the ai-service from a test: CLI runs get a lint that passes everything."""
    async def fine(level, exercises):
        return [{"blocking": [], "warnings": []} for _ in exercises]

    monkeypatch.setattr(grl.ce, "gate_item_lint", fine)


def test_the_excerpt_is_whole_sentences_under_the_level_limit():
    assert rl.count_words(PASSAGE) <= rl.MAX_EXCERPT_WORDS["B1"] - rl.QUESTION_ROOM
    assert PASSAGE.endswith(".")
    with pytest.raises(PassageRefused):
        rl.excerpt(["Too short."], "B1")
    with pytest.raises(PassageRefused):
        rl.excerpt(PARAGRAPHS, "C2")


def test_negated_questions_and_second_questions_on_one_fact_are_dropped():
    negated = {**COLONY, "question": "What is NOT called a colony?"}
    same_fact = {**MCQ, "question": "Which body part helps penguins swim?"}
    kept = rl.clean_items([negated, MCQ, same_fact, TF], PASSAGE)
    assert [i["question"] if i["type"] == "mcq" else i["statement"] for i in kept] == [MCQ["question"], TF["statement"]]


def test_items_without_real_evidence_or_a_valid_shape_are_dropped():
    bad = [
        {**MCQ, "evidence": "Penguins swim using their rockets"},
        {**MCQ, "question": "Statement, not a question."},
        {**MCQ, "options": ["Their flippers", "Their flippers", "Wings"]},
        {**MCQ, "answer": "Not an option"},
        {**MCQ, "options": ["Their flippers", "None of the above", "Wings"]},
        {**TF, "answer": "Maybe"},
        {"type": "essay"},
        "nonsense",
    ]
    assert rl.clean_items([*bad, MCQ, TF, MCQ], PASSAGE) == rl.clean_items([MCQ, TF], PASSAGE)
    assert len(rl.clean_items([MCQ, TF, MCQ], PASSAGE)) == 2


@pytest.mark.asyncio
async def test_a_lesson_keeps_only_questions_a_blind_model_answers_the_same_way():
    chat = FakeChat([MCQ, TF, COLONY, COLOUR, FOOD], flip={"Black"})

    built = await rl.build_lesson(chat, SOURCE, PARAGRAPHS, "B1")

    kinds = [e["ui_type"] for e in built["exercises"]]
    assert kinds.count("reading_comprehension") == 3 and kinds.count("true_or_false") == 1
    assert kinds[-1] == "fill_in_the_blank"
    assert all(not exercise_shape_problems(e) for e in built["exercises"])
    assert all(e["question"].startswith(PASSAGE) for e in built["exercises"][:-1])
    assert built["exercises"][0]["explanation"] == f'The text says: "{MCQ["evidence"]}"'
    assert "Black" not in [e["correct_answer"] for e in built["exercises"]]
    marks = built["verification"]["exercises"]
    assert list(marks.values()).count("verified") == 4 and list(marks.values()).count("unverifiable") == 1


@pytest.mark.asyncio
async def test_too_few_surviving_questions_refuse_the_lesson():
    with pytest.raises(PassageRefused, match="survived"):
        await rl.build_lesson(FakeChat([MCQ, TF]), SOURCE, PARAGRAPHS, "B1")


def test_the_typed_gap_blanks_one_word_of_the_passage_and_shows_its_first_letter():
    gap = rl.gap_exercise(PASSAGE)
    assert gap and gap["question"].count("{blank}") == 1 and 'starts with "' in gap["question"]
    assert gap["correct_answer"] in PASSAGE and not exercise_shape_problems(gap)
    assert rl.gap_exercise("Short one.") is None
    assert re.search(r'starts with "[a-z]{2}"', gap["question"])  # one letter let "towards" pass for "through"


def test_a_gap_is_never_a_name():
    gap = rl.gap_exercise("A potato is a vegetable, the Solanum tuberosum, with Andean roots and big green leaves.")
    assert gap and gap["correct_answer"] not in {"Solanum", "Andean"} and gap["correct_answer"].islower()


def test_the_manifest_holds_only_pinned_simple_english_revisions():
    sources = grl.load_manifest()
    assert sources and all(s.site == "simple.wikipedia.org" and s.revision and s.license_id == "CC-BY-SA-4.0" for s in sources)
    assert sources[0].source_url.startswith("https://simple.wikipedia.org/wiki/") and "oldid=" in sources[0].source_url
    assert "Simple English Wikipedia" in sources[0].attribution


def _args(**over):
    base = dict(level="B1", passages="swp-penguin", write=False, replace=False, concurrency=1, delay=0)
    return argparse.Namespace(**{**base, **over})


async def _fetch(client, source):
    return PARAGRAPHS, "2026-12-18T00:00:00Z"


@pytest.mark.asyncio
async def test_nothing_is_saved_without_write_and_a_refused_passage_is_reported():
    with patch.object(grl, "fetch_paragraphs", _fetch):
        done = await grl.run(_args(), chat_factory=lambda *a: FakeChat([MCQ, TF, COLONY, COLOUR]))
        refused = await grl.run(_args(), chat_factory=lambda *a: FakeChat([MCQ]))
    assert done["lessons"] == 1 and done["course"] is None
    assert refused["lessons"] == 0 and "swp-penguin" in refused["refused"]
    with pytest.raises(PassageRefused):
        await grl.run(_args(passages="nope"))


@pytest.mark.asyncio
async def test_write_adds_unreviewed_lessons_with_their_source_to_a_draft_course_once(db_session: AsyncSession):
    with patch.object(grl, "fetch_paragraphs", _fetch):
        for _ in range(2):
            result = await grl.run(
                _args(write=True), chat_factory=lambda *a: FakeChat([MCQ, TF, COLONY, COLOUR]), db=db_session
            )
    course = (await db_session.execute(select(Course).where(Course.title == "Reading from open sources - B1"))).scalar_one()
    lesson = (await db_session.execute(select(Lesson).where(Lesson.course_id == course.id))).scalar_one()
    assert course.is_published is False and course.skill == "reading"
    assert result["added"] == 0  # second run found the lesson already there
    assert lesson.review_status == "needs_review" and lesson.skill == "reading"
    assert lesson.outcome.startswith("You can ") and "CC BY-SA 4.0" in lesson.description
    assert lesson.content["provenance"]["origin"] == "ai_batch"
    assert lesson.content["provenance"]["verification"]["status"] == "verified"
    assert lesson.content["source"]["license_id"] == "CC-BY-SA-4.0"

    course.is_published = True
    await db_session.commit()
    with patch.object(grl, "fetch_paragraphs", _fetch), pytest.raises(PassageRefused, match="published"):
        await grl.run(_args(write=True), chat_factory=lambda *a: FakeChat([MCQ, TF, COLONY, COLOUR]), db=db_session)


class FakeLint:
    """Blocks a question over `max_words` words or one asking about colonies; warns on 'swim'."""

    def __init__(self, max_words=10_000):
        self.max_words = max_words

    async def __call__(self, level, exercises):
        out = []
        for e in exercises:
            ask = e["question"].rsplit("?", 1)[0].rsplit(".", 1)[-1] if "?" in e["question"] else ""
            blocking = []
            if rl.count_words(e["question"]) > self.max_words:
                blocking.append("the question has too many words; 7 words above A2")
            if "colon" in ask:
                blocking.append("some other rule")
            out.append({"blocking": blocking, "warnings": ["off topic"] if "swim" in ask else []})
        return out


@pytest.mark.asyncio
async def test_the_excerpt_is_shortened_a_sentence_at_a_time_until_the_rules_pass():
    full = await rl.fit_excerpt(PARAGRAPHS, "B1", None)
    short = await rl.fit_excerpt(PARAGRAPHS, "B1", FakeLint(max_words=rl.count_words(full) + 10))
    assert short == full  # fits already
    shorter = await rl.fit_excerpt(PARAGRAPHS, "B1", FakeLint(max_words=rl.count_words(full) - 8))
    assert full.startswith(shorter) and len(shorter) < len(full)
    with pytest.raises(PassageRefused):
        await rl.fit_excerpt(PARAGRAPHS, "B1", FakeLint(max_words=5))
    assert await rl.fit_excerpt(PARAGRAPHS, "B1", _CannotAnswer()) == full


class _CannotAnswer:
    async def __call__(self, level, exercises):
        return None


@pytest.mark.asyncio
async def test_lint_drops_blocked_questions_and_turns_warnings_into_review_flags():
    chat = FakeChat([MCQ, TF, COLONY, COLOUR, FOOD])
    built = await rl.build_lesson(chat, SOURCE, PARAGRAPHS, "B1", lint=FakeLint())

    questions = [e["question"] for e in built["exercises"]]
    assert not any("colon" in q.rsplit("?", 1)[0].rsplit(".", 1)[-1] for q in questions[:-1])
    flagged = built["verification"]["flags"]
    assert list(flagged.values()) == [["off topic"]]
    assert set(flagged) <= {e["id"] for e in built["exercises"]}

    class BlockAll(FakeLint):
        async def __call__(self, level, exercises):
            return [{"blocking": ["no"], "warnings": []} for _ in exercises]

    with pytest.raises(PassageRefused, match="item rules"):
        await rl.build_lesson(FakeChat([MCQ, TF, COLONY, COLOUR]), SOURCE, PARAGRAPHS, "B1", lint=BlockAll())


@pytest.mark.asyncio
async def test_replace_redoes_only_this_generators_unreviewed_drafts(db_session: AsyncSession):
    def run(**over):
        return grl.run(_args(write=True, replace=True, **over), chat_factory=lambda *a: FakeChat([MCQ, TF, COLONY, COLOUR]), db=db_session)

    with patch.object(grl, "fetch_paragraphs", _fetch), patch.object(grl.ce, "gate_item_lint", FakeLint()):
        await run()
        course = (await db_session.execute(select(Course).where(Course.title == "Reading from open sources - B1"))).scalar_one()
        first = (await db_session.execute(select(Lesson).where(Lesson.course_id == course.id))).scalar_one()
        await run()
        second = (await db_session.execute(select(Lesson).where(Lesson.course_id == course.id))).scalar_one()
        assert second.id != first.id  # redone

        second.review_status = "approved"
        await db_session.commit()
        result = await run()
        kept = (await db_session.execute(select(Lesson).where(Lesson.course_id == course.id))).scalar_one()
        assert kept.id == second.id and result["added"] == 0  # an approved lesson is never replaced


@pytest.mark.asyncio
async def test_unanswered_lint_refuses_the_lesson_instead_of_keeping_it_unchecked():
    with pytest.raises(PassageRefused, match="could not be checked"):
        await rl.build_lesson(FakeChat([MCQ, TF, COLONY, COLOUR]), SOURCE, PARAGRAPHS, "B1", lint=_CannotAnswer())


@pytest.mark.asyncio
async def test_replace_leaves_hand_edited_and_foreign_lessons_and_keeps_order_unique(db_session: AsyncSession):
    def run():
        return grl.run(_args(write=True, replace=True), chat_factory=lambda *a: FakeChat([MCQ, TF, COLONY, COLOUR]), db=db_session)

    with patch.object(grl, "fetch_paragraphs", _fetch), patch.object(grl.ce, "gate_item_lint", FakeLint()):
        await run()
        course = (await db_session.execute(select(Course).where(Course.title == "Reading from open sources - B1"))).scalar_one()
        lesson = (await db_session.execute(select(Lesson).where(Lesson.course_id == course.id))).scalar_one()
        other = Lesson(course_id=course.id, unit_id=lesson.unit_id, title="Hand written", order_index=5, lesson_type="lesson",
                       content={"exercises": []})
        db_session.add(other)
        lesson.content = {**lesson.content, "provenance": {**lesson.content["provenance"], "human_edited": True}}
        await db_session.commit()
        original = lesson.id

        result = await run()

        titles = {t: i for t, i in (await db_session.execute(select(Lesson.title, Lesson.id).where(Lesson.course_id == course.id))).all()}
        assert titles["Reading: Penguin"] == original and result["added"] == 0  # edited by hand: kept
        assert "Hand written" in titles
        orders = (await db_session.execute(select(Lesson.order_index).where(Lesson.course_id == course.id))).scalars().all()
        assert len(orders) == len(set(orders))


@pytest.mark.asyncio
async def test_a_second_supported_option_or_a_negation_flip_removes_the_question():
    only_one = FakeChat([MCQ, TF, COLONY, COLOUR, FOOD], also={"Black": ["Black", "Grey"]})
    built = await rl.build_lesson(only_one, SOURCE, PARAGRAPHS, "B1")
    assert "Black" not in [e["correct_answer"] for e in built["exercises"]]

    flip = {**TF, "statement": "Penguins can swim.", "answer": "False", "evidence": "Penguins do not fly in the air at all"}
    assert rl.clean_items([{**flip, "evidence": "A penguin is a seabird that cannot fly"}], PASSAGE) != []  # no 'not' in it
    negated = {**TF, "answer": "False", "evidence": "They live in the southern half of the world and do not eat grass"}
    assert rl.clean_items([negated], "They live in the southern half of the world and do not eat grass.") == []


def test_the_typed_gap_shows_first_letter_and_length_and_avoids_long_technical_words():
    gap = rl.gap_exercise("The water cycle is also called the hydrological cycle because water moves around the Earth.")
    assert 'starts with "' in gap["question"] and f'{len(gap["correct_answer"])} letters' in gap["question"]
    assert gap["correct_answer"] != "hydrological" and 5 <= len(gap["correct_answer"]) <= 9
