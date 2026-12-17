"""
Audit Course Content Readiness
==============================
Lists published courses that contain lessons without exercises — those
lessons are unplayable (the learning endpoints reject them with 409) and
are hidden from the roadmap, so the course looks empty or broken in the app.

Run:
    cd backend-service
    venv/bin/python3 scripts/audit_course_content.py
    venv/bin/python3 scripts/audit_course_content.py --unpublish     # demote to draft
    venv/bin/python3 scripts/audit_course_content.py --fix-counters  # repair total_exercises
    venv/bin/python3 scripts/audit_course_content.py --fix-unplayable  # repair broken exercises
    venv/bin/python3 scripts/audit_course_content.py --level-fit       # report: text vs declared CEFR level
    venv/bin/python3 scripts/audit_course_content.py --balance         # report: skills, production, outcomes
    venv/bin/python3 scripts/audit_course_content.py --evidence        # report: review state and AI evidence per course
    venv/bin/python3 scripts/audit_course_content.py --concept-coverage  # report: exercises that carry a concept_id

Fix a reported course by authoring exercises in the admin dashboard or with
`scripts/generate_exercises_ai.py`, then publish it again.
"""

import argparse
import copy
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.crud.course import CourseCRUD
from app.services.concept_ids import COVERAGE_KEYS, concept_coverage
from app.services.cefr_level_fit import (
    TABLE_HEADER,
    course_balance,
    course_level_fit,
    format_row,
    load_course_views,
    load_lexicon,
)
from app.models.course import (
    Course,
    Lesson,
    Unit,
    arrange_bank_matches,
    arrange_tiles,
    base_type_for,
    exercise_shape_problems,
    option_text,
    retype_misused_writing,
)


async def fix_counters(db) -> int:
    """Repair Lesson.total_exercises rows written before the model kept it
    in sync with content."""
    result = await db.execute(select(Lesson))
    fixed = 0
    for lesson in result.scalars().all():
        if lesson.total_exercises != lesson.exercise_count:
            lesson.total_exercises = lesson.exercise_count
            fixed += 1
    if fixed:
        await db.commit()
    return fixed


PAIRED_UI_TYPES = {"match_word_to_meaning", "categorization", "cognitive_fluidity"}

_option_text = option_text


def _repair_exercise(exercise: dict) -> str | None:
    """Make one exercise playable, or return None if it already is.

    Every check runs, so a single pass fixes an exercise that is wrong in more
    than one way; the joined reasons go to the log.
    """
    ui_type = exercise.get("ui_type")
    options = exercise.get("options") or []
    correct_answer = str(exercise.get("correct_answer", ""))
    reasons: list[str] = []

    if ui_type == "arrange_the_sentence" and not arrange_bank_matches(
        options, correct_answer
    ):
        # Checked before the MCQ case below: a one-word sentence has its answer
        # in the bank legitimately, and converting it would make a
        # single-option question that grades itself correct.
        if correct_answer in [_option_text(o) for o in options]:
            # The model wrote candidate sentences, not a word bank — that is an
            # MCQ, and the arrange widget cannot grade it.
            ui_type = exercise["ui_type"] = "multiple_choice"
            reasons.append("arrange -> multiple_choice")
        else:
            tiles = arrange_tiles(correct_answer)
            if tiles:
                exercise["options"] = tiles
                reasons.append("arrange word bank rebuilt")
            # else: nothing to rebuild from; a human has to write this one.

    retyped = retype_misused_writing(exercise)
    if retyped:
        ui_type = exercise["ui_type"]
        reasons.append(retyped)

    if ui_type == "image_based_choice" and not exercise.get("image_url"):
        # No image pipeline exists, so the picture slot renders as a grey
        # placeholder. The options are text anyway.
        ui_type = exercise["ui_type"] = "multiple_choice"
        reasons.append("image_based_choice -> multiple_choice (no image_url)")

    base_type = base_type_for(ui_type)
    if base_type and exercise.get("type") != base_type:
        # A generator that copied ui_type into type ("short_writing_answer")
        # makes the learner endpoint 500 on the whole lesson.
        exercise["type"] = base_type
        reasons.append(f"type -> {base_type}")

    return ", ".join(reasons) or None


async def fix_unplayable_exercises(db) -> int:
    result = await db.execute(select(Lesson))
    fixed = 0
    for lesson in result.scalars().all():
        if not isinstance(lesson.content, dict):
            continue
        content = copy.deepcopy(lesson.content)
        reasons = []
        for exercise in content.get("exercises") or []:
            if not isinstance(exercise, dict):
                continue
            reason = _repair_exercise(exercise)
            if reason:
                reasons.append(reason)
        if reasons:
            lesson.content = content
            fixed += 1
            print(f"  {lesson.title}: {', '.join(reasons)}")
    if fixed:
        await db.commit()
    return fixed


async def fix_matching_options(db) -> int:
    """Rebuild `options` for pair-matching exercises.

    The Flutter widget keeps only each option's text and splits the list in
    half — first half is the left (key) column, second half the right (value)
    column. Content authored as [{id: key, text: value}] therefore rendered
    the values twice and the keys never, making the exercise unanswerable.
    """
    result = await db.execute(select(Lesson))
    fixed = 0
    for lesson in result.scalars().all():
        if not isinstance(lesson.content, dict):
            continue
        # Deep-copy first: mutating the loaded dict in place also mutates the
        # value SQLAlchemy compares against, so the UPDATE is never emitted.
        content = copy.deepcopy(lesson.content)
        changed = False
        for exercise in content.get("exercises") or []:
            if exercise.get("ui_type") not in PAIRED_UI_TYPES:
                continue
            pairs = [
                part.split(":", 1)
                for part in str(exercise.get("correct_answer", "")).split(",")
                if ":" in part
            ]
            if not pairs:
                continue
            wanted = [k.strip() for k, _ in pairs] + [v.strip() for _, v in pairs]
            if [_option_text(o) for o in exercise.get("options") or []] != wanted:
                exercise["options"] = wanted
                changed = True
        if changed:
            # reassign so SQLAlchemy sees the mutation (and re-syncs the counter)
            lesson.content = content
            fixed += 1
    if fixed:
        await db.commit()
    return fixed


async def report_unplayable_shapes(db) -> int:
    """Exercises the admin editor now refuses to save (same rules as
    PUT /admin/lessons) — find them here before an admin hits the 422."""
    result = await db.execute(select(Lesson).order_by(Lesson.title))
    bad = 0
    for lesson in result.scalars().all():
        exercises = lesson.content.get("exercises") if isinstance(lesson.content, dict) else None
        for index, exercise in enumerate(exercises or []):
            problems = exercise_shape_problems(exercise)
            if problems:
                bad += 1
                ui_type = exercise.get("ui_type") if isinstance(exercise, dict) else "?"
                print(f"  {lesson.title} ({lesson.id}) #{index + 1} {ui_type}: {'; '.join(problems)}")
    print(f"{bad} exercise(s) with an unplayable shape.")
    return bad


def _pct(value) -> str:
    return "n/a" if value is None else f"{value}%"


async def report_concept_coverage(db) -> dict:
    """Per course, how many exercises can feed the concept schedule."""
    result = await db.execute(
        select(Course, Lesson.content)
        .join(Unit, Unit.course_id == Course.id)
        .join(Lesson, Lesson.unit_id == Unit.id)
        .order_by(Course.title)
    )
    by_course: dict = {}
    for course, content in result.all():
        by_course.setdefault(course, []).append(content)
    print(
        "Concept coverage = exercises with a concept_id / (exercises - free-form writing, whose id is withheld).\n"
        "'canonical' is a format check only (canonical_concept_id); membership in the knowledge graph is NOT checked.\n"
    )
    print("| course | status | lessons | exercises | free-form | with concept_id | canonical | coverage |")
    print("|---|---|---|---|---|---|---|---|")
    totals = dict.fromkeys(COVERAGE_KEYS, 0)
    for course, contents in by_course.items():
        row = concept_coverage(contents)
        for key in COVERAGE_KEYS:
            totals[key] += row[key]
        print(
            f"| {course.title} | {'published' if course.is_published else 'draft'} | {row['lessons']} "
            f"| {row['exercises']} | {row['free_form']} | {row['with_concept_id']} | {row['canonical']} "
            f"| {_pct(row['coverage_pct'])} |"
        )
    gradable = totals["exercises"] - totals["free_form"]
    totals["coverage_pct"] = round(100 * totals["with_concept_id"] / gradable, 1) if gradable else None
    print(
        f"\nTotal: {len(by_course)} courses, {totals['lessons']} lessons, {totals['exercises']} exercises "
        f"({totals['free_form']} free-form); {totals['with_concept_id']} with concept_id, "
        f"{totals['canonical']} canonical; coverage {_pct(totals['coverage_pct'])}."
    )
    return totals


async def report_level_fit(db) -> None:
    lexicon = await load_lexicon(db)
    print(f"Lexicon: {len(lexicon)} vocabulary words\n\n{TABLE_HEADER}")
    for view in await load_course_views(db):
        print(format_row(view["title"], course_level_fit(view, lexicon)))


async def report_balance(db) -> None:
    for view in await load_course_views(db):
        b = course_balance(view)
        skills = ", ".join(f"{k} {v}" for k, v in sorted(b["skills"].items(), key=lambda kv: -kv[1]))
        print(f"\n[{view['level']}] {view['title']}: {b['lessons']} lessons")
        print(f"  skills: {skills or 'none'} (+{b['unattributed']} unattributed)")
        print(
            f"  declared skill: {b['declared_skill'] or '-'}, dominant: {b['dominant_skill']}"
            + ("  <- MISMATCH" if b["skill_mismatch"] else "")
        )
        print(f"  outcomes: {b['outcome_share'] * 100:.0f}% of lessons, {b['can_do_outcomes']} start with 'You can'/'I can'")
        for unit in b["units_without_production"]:
            print(f"  unit without a production task: {unit}")


async def audit_quality(level_fit: bool, balance: bool) -> None:
    async with AsyncSessionLocal() as db:
        if level_fit:
            await report_level_fit(db)
        if balance:
            await report_balance(db)


async def audit(
    unpublish: bool,
    repair_counters: bool,
    repair_matching: bool = False,
    repair_unplayable: bool = False,
) -> int:
    async with AsyncSessionLocal() as db:
        if repair_matching:
            print(f"Repaired matching options on {await fix_matching_options(db)} lesson(s).")
        if repair_unplayable:
            print(
                f"Repaired unplayable exercises on "
                f"{await fix_unplayable_exercises(db)} lesson(s)."
            )
        if repair_counters:
            print(f"Repaired total_exercises on {await fix_counters(db)} lesson(s).")

        await report_unplayable_shapes(db)

        result = await db.execute(
            select(Course)
            .where(Course.is_published == True)  # noqa: E712
            .order_by(Course.title)
        )
        broken = 0
        for course in result.scalars().all():
            blockers = await CourseCRUD.playability_blockers(db, course.id)
            if not blockers:
                continue
            broken += 1
            print(f"\n[{course.level}] {course.title} ({course.id})")
            for blocker in blockers[:20]:
                print(f"    - {blocker}")
            if len(blockers) > 20:
                print(f"    ... and {len(blockers) - 20} more")
            if unpublish:
                course.is_published = False
                print("  -> unpublished")

        if unpublish and broken:
            await db.commit()

        print(
            f"\n{broken} published course(s) with missing exercises."
            if broken
            else "\nAll published courses are fully playable."
        )
        return broken


async def audit_evidence() -> None:
    from app.services.content_evidence import evidence_summary

    async with AsyncSessionLocal() as db:
        summary = await evidence_summary(db)
    print("| course | live | lessons | legacy | needs_review | approved | AI lessons | AI missing evidence |")
    print("|---|---|---|---|---|---|---|---|")
    for item in summary["courses"]:
        print(
            f"| {item['title']} | {'yes' if item['is_published'] else 'no'} | {item['lessons']} | {item['legacy']} "
            f"| {item['needs_review']} | {item['approved']} | {item['ai_lessons']} | {item['ai_missing_evidence']} |"
        )
    totals = summary["totals"]
    print(
        f"\n{totals['lessons']} lessons: {totals['legacy']} legacy, {totals['needs_review']} need review, "
        f"{totals['approved']} approved; {totals['ai_missing_evidence']} of {totals['ai_lessons']} AI lessons lack evidence."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--unpublish",
        action="store_true",
        help="demote every affected course back to draft",
    )
    parser.add_argument(
        "--fix-counters",
        action="store_true",
        help="rewrite stale Lesson.total_exercises values from content",
    )
    parser.add_argument(
        "--fix-matching",
        action="store_true",
        help="rebuild options for pair-matching exercises so both columns render",
    )
    parser.add_argument(
        "--fix-unplayable",
        action="store_true",
        help=(
            "repair arrange exercises with a broken word bank and demote "
            "image questions that have no image to plain multiple choice"
        ),
    )
    parser.add_argument(
        "--level-fit",
        action="store_true",
        help="report-only: share of each published course's words per CEFR level",
    )
    parser.add_argument(
        "--balance",
        action="store_true",
        help="report-only: skills measured, units without production, lesson outcomes",
    )
    parser.add_argument(
        "--evidence",
        action="store_true",
        help="report-only: lessons per review state and AI lessons missing evidence, per course",
    )
    parser.add_argument(
        "--concept-coverage",
        action="store_true",
        help="report-only: exercises per course that carry a concept_id (published and draft)",
    )
    args = parser.parse_args()
    if args.concept_coverage:
        async def _coverage() -> None:
            async with AsyncSessionLocal() as db:
                await report_concept_coverage(db)

        asyncio.run(_coverage())
        sys.exit(0)
    if args.evidence:
        asyncio.run(audit_evidence())
        sys.exit(0)
    if args.level_fit or args.balance:
        asyncio.run(audit_quality(args.level_fit, args.balance))
        sys.exit(0)
    asyncio.run(
        audit(
            args.unpublish,
            args.fix_counters,
            args.fix_matching,
            args.fix_unplayable,
        )
    )
