"""concept_id coverage: the pure counter and the audit report built on it."""
import sys
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

from audit_course_content import report_concept_coverage
from app.models.course import Course, Lesson, Unit
from app.services.concept_ids import concept_coverage


def ex(ui_type="multiple_choice", **extra):
    return {"id": uuid.uuid4().hex[:6], "ui_type": ui_type, **extra}


def test_counts_ids_canonical_form_and_withheld_free_form():
    lessons = [
        {"exercises": [ex(concept_id="grammar:past_simple"), ex(concept_id="concept:grammar.past_simple"), ex()]},
        {"exercises": [ex("short_writing_answer", concept_id="grammar:x"), ex("Short_Writing_Answer")]},
    ]
    assert concept_coverage(lessons) == {
        "lessons": 2,
        "exercises": 5,
        "free_form": 2,
        "with_concept_id": 2,
        "canonical": 1,
        "coverage_pct": 66.7,
    }


def test_free_form_is_left_out_of_both_sides_even_with_an_id():
    result = concept_coverage([{"exercises": [ex("short_writing_answer", concept_id="vocab:cat")]}])
    assert result["with_concept_id"] == 0 and result["coverage_pct"] is None


@pytest.mark.parametrize("content", [None, {}, {"exercises": None}, {"exercises": ["junk", 3]}, "text"])
def test_malformed_content_counts_a_lesson_and_no_exercises(content):
    result = concept_coverage([content])
    assert result["lessons"] == 1 and result["exercises"] == 0 and result["coverage_pct"] is None


def test_blank_or_non_string_concept_id_is_not_coverage():
    result = concept_coverage([{"exercises": [ex(concept_id=" "), ex(concept_id=7), ex(concept_id=None)]}])
    assert result["with_concept_id"] == 0 and result["coverage_pct"] == 0.0


@pytest.mark.asyncio
async def test_report_lists_published_and_draft_courses(db_session, capsys):
    for published, exercises in ((True, [ex(concept_id="vocab:cat"), ex()]), (False, [ex("short_writing_answer")])):
        course = Course(title=f"C {uuid.uuid4().hex[:6]}", language="en", level="A1", is_published=published)
        db_session.add(course)
        await db_session.flush()
        unit = Unit(course_id=course.id, title="U", order_index=0)
        db_session.add(unit)
        await db_session.flush()
        db_session.add(
            Lesson(course_id=course.id, unit_id=unit.id, title="L", order_index=0, lesson_type="lesson",
                   content={"exercises": exercises})
        )
    await db_session.commit()

    totals = await report_concept_coverage(db_session)
    out = capsys.readouterr().out

    assert "| published |" in out and "| draft |" in out
    assert "membership in the knowledge graph is NOT checked" in out
    assert (totals["lessons"], totals["exercises"], totals["free_form"], totals["with_concept_id"]) == (2, 3, 1, 1)
    assert totals["coverage_pct"] == 50.0
    assert "coverage 50.0%" in out
