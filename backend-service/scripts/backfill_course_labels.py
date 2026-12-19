"""
Backfill lesson skill, can-do outcome and vocabulary concept ids on existing courses
=====================================================================================
Courses written before the learner model existed carry none of these, so their
exercises never reach the review schedule (concept coverage 2% on prod, 2026-12-18).

Only what can be said with certainty is filled, and nothing is overwritten:

* `Lesson.skill`  <- the skill most of the lesson's exercises measure (`resolve_exercise_skill`).
* `exercise.concept_id` <- `vocab:<word>` when the exercise is *about a word*: a flashcard,
  translation or collocation item, or a "what does X mean" multiple choice, whose answer is
  a word of `vocabulary_items`. Grammar, free writing, speech and pairs are left alone.
* `Lesson.outcome` <- only with `--outcomes`, a "You can ..." sentence proposed by the model
  and checked here (`valid_outcome`); read the report before writing it.

Review status is never touched: legacy lessons stay legacy.

    cd backend-service
    venv/bin/python3 -m scripts.backfill_course_labels                       # report only
    venv/bin/python3 -m scripts.backfill_course_labels --course "Everyday"   # one course
    venv/bin/python3 -m scripts.backfill_course_labels --outcomes            # also ask for outcomes
    venv/bin/python3 -m scripts.backfill_course_labels --write --i-understand
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import re
import sys
from collections import Counter
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy import select
from sqlalchemy.orm.attributes import flag_modified

from app.core.content_hash import exercises_of
from app.models.course import Course, Lesson
from app.models.vocabulary import VocabularyItem
from app.services.skill_attribution import resolve_exercise_skill

WORD_UI_TYPES = frozenset({"vocabulary_flashcard", "translation_choice", "collocation_choice"})
MEANING_QUESTION = re.compile(r"\b(mean|means|meaning|synonym|opposite|definition|closest)\b", re.I)
WORD_ANSWER = re.compile(r"^[a-z]+(?:[ '-][a-z]+){0,2}$")
OutcomeProposer = Callable[[str, str, list[str]], Awaitable[str | None]]
PAUSE_SECONDS = 3.0


def valid_outcome(text: object) -> str | None:
    value = " ".join(str(text or "").split()).strip().strip('"')
    if value.lower().startswith("you can ") and 15 <= len(value) <= 140 and "\n" not in value:
        return value[0].upper() + value[1:]
    return None


def vocab_concept(exercise: dict, words: frozenset[str]) -> str | None:
    ui_type = str(exercise.get("ui_type") or "")
    if exercise.get("concept_id") or exercise.get("audio_url"):
        return None
    about_a_word = ui_type in WORD_UI_TYPES or (
        ui_type == "multiple_choice" and MEANING_QUESTION.search(str(exercise.get("question") or ""))
    )
    answer = str(exercise.get("correct_answer") or "").strip().lower().rstrip(".")
    if not about_a_word or not WORD_ANSWER.match(answer) or answer not in words:
        return None
    return "vocab:" + "_".join(answer.split())


def dominant_skill(exercises: list, course_skill: str | None = None) -> str | None:
    """The skill most exercises measure; the course's own label wins when the lesson measures it
    about as much (a grammar lesson full of quizzes on one verb form is still a grammar lesson)."""
    counts = Counter(
        skill.value
        for e in exercises
        if isinstance(e, dict) and e.get("ui_type")
        for skill in [resolve_exercise_skill(e["ui_type"], has_audio=bool(e.get("audio_url")))]
        if skill is not None
    )
    if not counts:
        return None
    top, top_count = counts.most_common(1)[0]
    if course_skill and counts.get(course_skill, 0) * 2 >= top_count:
        return course_skill
    return top


async def plan_lesson(
    lesson: Lesson,
    words: frozenset[str],
    propose: OutcomeProposer | None,
    course_title: str,
    level: str,
    course_skill: str | None = None,
) -> dict:
    exercises = exercises_of(lesson.content)
    concepts = {
        index: concept
        for index, exercise in enumerate(exercises)
        if isinstance(exercise, dict) and (concept := vocab_concept(exercise, words))
    }
    skill = None if lesson.skill else dominant_skill(exercises, course_skill)
    outcome = None
    if propose and not (lesson.outcome or "").strip():
        stems = [str(e.get("question") or "")[:90] for e in exercises[:6] if isinstance(e, dict)]
        outcome = valid_outcome(await propose(f"{course_title} ({level})", lesson.title, stems))
    return {"skill": skill, "outcome": outcome, "concepts": concepts}


def _without_concepts(exercises: list) -> list:
    return [{k: v for k, v in e.items() if k != "concept_id"} if isinstance(e, dict) else e for e in exercises]


def apply_plan(lesson: Lesson, plan: dict) -> None:
    if plan["skill"] and not lesson.skill:
        lesson.skill = plan["skill"]
    if plan["outcome"] and not (lesson.outcome or "").strip():
        lesson.outcome = plan["outcome"]
    if not plan["concepts"]:
        return
    old = exercises_of(lesson.content)
    content = dict(lesson.content)
    content["exercises"] = [{**e, "concept_id": plan["concepts"][i]} if i in plan["concepts"] else e for i, e in enumerate(old)]
    # The model resets a legacy or approved lesson to needs_review on any content change. A concept
    # id changes nothing a learner sees, so only that case keeps the review state; anything else
    # in the exercises would be a different edit and must go through review.
    assert _without_concepts(content["exercises"]) == _without_concepts(old)
    kept = (lesson.review_status, lesson.reviewed_by, lesson.reviewed_at, lesson.reviewed_content_hash)
    lesson.content = content
    lesson.review_status, lesson.reviewed_by, lesson.reviewed_at, lesson.reviewed_content_hash = kept
    flag_modified(lesson, "content")


async def groq_outcome(course: str, lesson: str, stems: list[str]) -> str | None:
    import httpx

    from app.services.exercise_generation import GROQ_MODEL, GROQ_URL
    from app.services.vocabulary_translation import groq_keys

    keys = groq_keys()
    if not keys:
        raise SystemExit("--outcomes needs a Groq key (GROQ_API_KEYS)")
    prompt = (
        f"Course: {course}\nLesson: {lesson}\nSample exercises:\n- " + "\n- ".join(stems)
        + '\n\nWrite ONE CEFR can-do statement for this lesson: a single sentence starting "You can", '
        "under 20 words, about what the learner can do with English afterwards. Answer with the sentence only."
    )
    async with httpx.AsyncClient(timeout=60) as client:
        # Free-tier pacing (docs: --concurrency 2 --delay 6 held for 93 lessons); a 429 waits and tries the next key.
        for attempt in range(len(keys) * 2):
            await asyncio.sleep(PAUSE_SECONDS)
            response = await client.post(
                GROQ_URL,
                headers={"Authorization": f"Bearer {keys[attempt % len(keys)]}"},
                json={
                    "model": GROQ_MODEL,
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0,
                    "max_tokens": 80,
                    "reasoning_effort": "none",
                },
            )
            if response.status_code == 200:
                return response.json()["choices"][0]["message"]["content"]
            if response.status_code != 429:
                return None
            await asyncio.sleep(10)
    return None


async def run(
    db, *, course_filter: str | None, write: bool, propose: OutcomeProposer | None, backup_dir: Path, report: Path | None
) -> dict:
    words = frozenset(
        w for (w,) in (await db.execute(select(VocabularyItem.normalized_word).where(VocabularyItem.content_status != "user")))
        if w
    )
    rows = (await db.execute(select(Course).order_by(Course.title))).scalars().all()
    totals = Counter()
    report_rows, backup = [], []
    for course in rows:
        if course_filter and course_filter.lower() not in course.title.lower():
            continue
        lessons = (
            await db.execute(select(Lesson).where(Lesson.course_id == course.id).order_by(Lesson.order_index))
        ).scalars().all()
        for lesson in lessons:
            if lesson.review_status == "approved":
                # An approval is bound to the content hash; changing it is a re-review, not a backfill.
                totals["approved_skipped"] += 1
                continue
            plan = await plan_lesson(
                lesson, words, propose, course.title, str(getattr(course.level, "value", course.level)),
                str(getattr(course.skill, "value", course.skill) or "") or None,
            )
            totals["lessons"] += 1
            totals["exercises"] += len(exercises_of(lesson.content))
            totals["skill"] += bool(plan["skill"])
            totals["outcome"] += bool(plan["outcome"])
            totals["outcome_missing"] += bool(propose and not plan["outcome"] and not (lesson.outcome or "").strip())
            totals["concepts"] += len(plan["concepts"])
            report_rows.append(
                [course.title, lesson.title, plan["skill"] or "", plan["outcome"] or "", len(plan["concepts"])]
            )
            if write and (plan["skill"] or plan["outcome"] or plan["concepts"]):
                backup.append(
                    {"id": str(lesson.id), "skill": lesson.skill, "outcome": lesson.outcome, "content": lesson.content}
                )
                apply_plan(lesson, plan)
    if report:
        with report.open("w", newline="") as handle:
            csv.writer(handle).writerows(
                [["course", "lesson", "skill", "outcome", "concept_ids"], *report_rows]
            )
    if write and backup:
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        # The backup is written before the commit, so a failed commit leaves it as a harmless extra.
        (backup_dir / f"lessons-label-backfill-{stamp}.json").write_text(json.dumps(backup, default=str))
        await db.commit()
    return dict(totals)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--course", help="only courses whose title contains this text")
    parser.add_argument("--outcomes", action="store_true", help="also propose can-do outcomes with the model")
    parser.add_argument("--report", type=Path, help="write a per-lesson CSV")
    parser.add_argument("--backup-dir", type=Path, default=Path(".deploy"))
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--i-understand", action="store_true", help="required with --write")
    args = parser.parse_args()
    if args.write and not args.i_understand:
        raise SystemExit("--write changes lesson rows; add --i-understand to confirm")

    async def go() -> None:
        from app.core.database import AsyncSessionLocal

        async with AsyncSessionLocal() as db:
            totals = await run(
                db,
                course_filter=args.course,
                write=args.write,
                propose=groq_outcome if args.outcomes else None,
                backup_dir=args.backup_dir,
                report=args.report,
            )
        mode = "written" if args.write else "dry run, nothing written"
        print(f"{mode}: {totals}")

    asyncio.run(go())


if __name__ == "__main__":
    main()
