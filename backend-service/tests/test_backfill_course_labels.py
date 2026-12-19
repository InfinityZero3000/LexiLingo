"""Label backfill: fills only what is certain, never rewrites review state."""
import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.course import Course, Lesson, Unit
from app.models.vocabulary import PartOfSpeech, VocabularyItem
from scripts import backfill_course_labels as backfill

WORDS = frozenset({"bread", "grateful"})


def mc(question: str, answer: str, **extra) -> dict:
    return {
        "id": uuid.uuid4().hex[:8],
        "ui_type": extra.pop("ui_type", "multiple_choice"),
        "type": "multiple_choice",
        "question": question,
        "options": [answer, "table", "chair"],
        "correct_answer": answer,
        **extra,
    }


@pytest.mark.parametrize(
    ("exercise", "expected"),
    [
        (mc("What does 'bread' mean?", "bread"), "vocab:bread"),
        (mc("Pick the word", "grateful", ui_type="vocabulary_flashcard"), "vocab:grateful"),
        # a grammar question whose answer happens to be a word is not about that word
        (mc("She ___ to school every day.", "bread"), None),
        (mc("What does 'bread' mean?", "bread", concept_id="vocab:other"), None),
        (mc("What does 'x' mean?", "the stuff you eat"), None),
        (mc("What does 'x' mean?", "unlisted"), None),
        (mc("Listen. What does 'bread' mean?", "bread", audio_url="https://x/y.mp3"), None),
    ],
)
def test_a_concept_id_only_goes_to_an_exercise_that_is_about_a_listed_word(exercise, expected):
    assert backfill.vocab_concept(exercise, WORDS) == expected


def test_outcomes_must_be_short_can_do_sentences():
    assert backfill.valid_outcome(' "you can order food in a cafe." ') == "You can order food in a cafe."
    assert backfill.valid_outcome("Learn about food") is None
    assert backfill.valid_outcome("You can " + "x" * 200) is None


async def make_lesson(db: AsyncSession, exercises: list[dict], review_status: str = "legacy", **fields) -> Lesson:
    course = Course(title=f"Course {uuid.uuid4().hex[:6]}", language="en", level="A1", is_published=True)
    db.add(course)
    await db.flush()
    unit = Unit(course_id=course.id, title="Unit", order_index=0)
    db.add(unit)
    await db.flush()
    lesson = Lesson(
        course_id=course.id, unit_id=unit.id, title="Lesson", order_index=0, lesson_type="lesson",
        content={"exercises": exercises}, review_status=review_status, **fields,
    )
    db.add(lesson)
    await db.commit()
    return lesson


async def propose(course: str, lesson: str, stems: list[str]) -> str:
    return "You can name common foods in English."


async def propose_nothing(course: str, lesson: str, stems: list[str]) -> None:
    return None


@pytest.mark.asyncio
async def test_dry_run_changes_nothing_and_write_fills_gaps_without_touching_review(
    db_session: AsyncSession, tmp_path
):
    db_session.add(VocabularyItem(word="bread", definition="a food", difficulty_level="A1", part_of_speech=PartOfSpeech.NOUN))
    await db_session.commit()
    lesson = await make_lesson(
        db_session,
        [mc("What does 'bread' mean?", "bread"), {**mc("Say it", "x"), "ui_type": "speaking_repeat"}],
        outcome="You can already do this.",
    )
    course_title = (await db_session.get(Course, lesson.course_id)).title
    common = dict(course_filter=course_title, propose=propose, backup_dir=tmp_path, report=None)

    totals = await backfill.run(db_session, write=False, **common)
    await db_session.refresh(lesson)
    assert totals["concepts"] == 1 and totals["skill"] == 1
    assert lesson.skill is None and "concept_id" not in lesson.content["exercises"][0]
    assert not list(tmp_path.iterdir())

    await backfill.run(db_session, write=True, **common)
    await db_session.refresh(lesson)
    assert lesson.content["exercises"][0]["concept_id"] == "vocab:bread"
    assert "concept_id" not in lesson.content["exercises"][1]
    assert lesson.skill
    assert lesson.outcome == "You can already do this."  # never overwritten
    assert lesson.review_status == "legacy"
    assert len(list(tmp_path.glob("lessons-label-backfill-*.json"))) == 1

    again = await backfill.run(db_session, write=True, **common)
    assert again["concepts"] == 0 and again["skill"] == 0


@pytest.mark.asyncio
async def test_an_approved_lesson_is_left_for_re_review(db_session: AsyncSession, tmp_path):
    db_session.add(VocabularyItem(word="bread", definition="a food", difficulty_level="A1", part_of_speech=PartOfSpeech.NOUN))
    await db_session.commit()
    lesson = await make_lesson(db_session, [mc("What does 'bread' mean?", "bread")], review_status="approved")
    title = (await db_session.get(Course, lesson.course_id)).title

    totals = await backfill.run(
        db_session, course_filter=title, write=True, propose=None, backup_dir=tmp_path, report=None
    )

    await db_session.refresh(lesson)
    assert totals == {"approved_skipped": 1}
    assert "concept_id" not in lesson.content["exercises"][0] and lesson.review_status == "approved"


@pytest.mark.asyncio
async def test_lessons_whose_outcome_could_not_be_proposed_are_counted(db_session: AsyncSession, tmp_path):
    lesson = await make_lesson(db_session, [mc("Pick the word", "x")])
    title = (await db_session.get(Course, lesson.course_id)).title

    totals = await backfill.run(
        db_session, course_filter=title, write=False, propose=propose_nothing, backup_dir=tmp_path, report=None
    )

    assert totals["outcome_missing"] == 1 and totals["outcome"] == 0


def test_the_course_label_wins_when_the_lesson_measures_it_about_as_much():
    flashcards = [{"ui_type": "vocabulary_flashcard"}] * 3
    fixes = [{"ui_type": "grammar_correction"}] * 2
    assert backfill.dominant_skill(flashcards + fixes) == "vocabulary"
    assert backfill.dominant_skill(flashcards + fixes, "grammar") == "grammar"
    assert backfill.dominant_skill(flashcards + fixes[:1], "grammar") == "vocabulary"  # 1 of 3 is too little
    assert backfill.dominant_skill(flashcards, "reading") == "vocabulary"  # the lesson does not measure it at all
