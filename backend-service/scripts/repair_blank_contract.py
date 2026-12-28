"""TEMPORARY — repair stored questions whose answer does not fit their gap.

Delete this file once the report is clean on every environment; the rule itself
lives in app/core/blank_contract.py and is enforced at write time.

    cd backend-service
    venv/bin/python3 -m scripts.repair_blank_contract                  # report only
    venv/bin/python3 -m scripts.repair_blank_contract --json out.json  # + machine-readable
    venv/bin/python3 -m scripts.repair_blank_contract --write          # apply auto-fixes

Dry-run is the default. `--write` first saves every row it will touch to
`--backup` (default blank_contract_backup_<utc>.json) and fixes only what is
unambiguous: `___` -> `{blank}`, the answer found once inside the question,
the sentence around the gap trimmed off the answer. Everything else is listed
for a person; nothing is guessed. Game banks (code) are checked, not edited.
"""

from __future__ import annotations

import argparse
import asyncio
import copy
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy import select
from sqlalchemy.orm.attributes import flag_modified

from app.core.blank_contract import (
    BLANK,
    GAP_UI_TYPES,
    blank_problems,
    count_gaps,
    normalize_gap_markers,
    question_bank_problems,
)
from app.core.database import AsyncSessionLocal
from app.models.content import QuestionItem
from app.models.course import Lesson, exercise_shape_problems, option_text

_WORD = re.compile(r"[\w']+", re.UNICODE)
_MARKER = re.compile(re.escape(BLANK) + r"|_{2,}")


def _blank_only(exercise: dict) -> list[str]:
    ui_type = str(exercise.get("ui_type") or "")
    options = [option_text(o).strip() for o in exercise.get("options") or []]
    return blank_problems(
        ui_type,
        str(exercise.get("question") or "").strip(),
        str(exercise.get("correct_answer") or "").strip(),
        options,
    )


def _trim_echo(question: str, answer: str) -> str | None:
    """The answer minus the sentence around the one gap, when that is unambiguous."""
    parts = _MARKER.split(question)
    if len(parts) != 2:
        return None
    before = [w.casefold() for w in _WORD.findall(parts[0])]
    after = [w.casefold() for w in _WORD.findall(parts[1])]
    tokens = list(_WORD.finditer(answer))
    words = [t.group(0).casefold() for t in tokens]
    lo, hi = 0, len(words)
    for n in range(min(len(before), len(words)), 0, -1):
        if words[:n] == before[-n:]:
            lo = n
            break
    for n in range(min(len(after), hi - lo), 0, -1):
        if words[hi - n : hi] == after[:n]:
            hi -= n
            break
    if (lo, hi) == (0, len(words)) or lo >= hi:
        return None
    return answer[tokens[lo].start() : tokens[hi - 1].end()]


def repaired(exercise: dict) -> dict | None:
    """A fixed copy when every blank problem has one safe fix, else None."""
    fixed = copy.deepcopy(exercise)
    ui_type = str(fixed.get("ui_type") or "")
    if ui_type not in GAP_UI_TYPES:
        return None
    question = str(fixed.get("question") or "")
    answer = str(fixed.get("correct_answer") or "").strip()

    if count_gaps(question) == 1 and "_" in question:
        question = normalize_gap_markers(question)
    elif count_gaps(question) == 0 and ui_type == "fill_in_the_blank" and answer:
        hits = list(re.finditer(rf"(?<!\w){re.escape(answer)}(?!\w)", question, re.I))
        if len(hits) != 1:
            return None
        h = hits[0]
        question = question[: h.start()] + BLANK + question[h.end() :]
    fixed["question"] = question

    if count_gaps(question) == 1:
        trimmed = _trim_echo(question, answer)
        if trimmed:
            answer = trimmed
        after = _MARKER.split(question)[1].lstrip()[:1]
        if after and after in ".?!,;:" and answer[-1:] in ".?!":
            answer = answer.rstrip(".?!").rstrip()
    fixed["correct_answer"] = answer
    return fixed if not exercise_shape_problems(fixed) else None


async def scan_lessons(session, write: bool, report: list, backup: list) -> None:
    lessons = (await session.execute(select(Lesson))).scalars().all()
    for lesson in lessons:
        content = lesson.content if isinstance(lesson.content, dict) else {}
        exercises = content.get("exercises")
        if not isinstance(exercises, list):
            continue
        new_exercises, touched = [], False
        for number, ex in enumerate(exercises, start=1):
            problems = _blank_only(ex) if isinstance(ex, dict) else []
            if not problems:
                new_exercises.append(ex)
                continue
            fix = repaired(ex)
            report.append({
                "table": "lessons", "id": str(lesson.id), "lesson": lesson.title,
                "exercise": number, "ui_type": ex.get("ui_type"),
                "question": ex.get("question"), "answer": ex.get("correct_answer"),
                "problems": problems, "auto_fix": bool(fix),
                "fixed_question": fix and fix["question"],
                "fixed_answer": fix and fix["correct_answer"],
            })
            new_exercises.append(fix or ex)
            touched = touched or bool(fix)
        if write and touched:
            backup.append({"table": "lessons", "id": str(lesson.id), "content": content})
            lesson.content = {**content, "exercises": new_exercises}
            flag_modified(lesson, "content")


async def scan_question_bank(session, report: list) -> None:
    for q in (await session.execute(select(QuestionItem))).scalars().all():
        problems = question_bank_problems(q.prompt, q.question_type, q.options, q.answer)
        if problems:
            report.append({
                "table": "question_bank", "id": str(q.id), "question": q.prompt,
                "answer": q.answer, "problems": problems, "auto_fix": False,
            })


def scan_game_banks(report: list) -> None:
    from app.core.game_banks import FILL_BLANK_BANK

    for level, rows in FILL_BLANK_BANK.items():
        for row in rows:
            options = [str(o) for o in row.get("options", [])]
            problems = []
            if count_gaps(row["sentence"]) != 1:
                problems.append(f"sentence has {count_gaps(row['sentence'])} gaps")
            if row["correct_answer"] not in options:
                problems.append("correct_answer is not one of the options")
            if problems:
                report.append({
                    "table": "FILL_BLANK_BANK", "id": level, "question": row["sentence"],
                    "answer": row["correct_answer"], "problems": problems, "auto_fix": False,
                })


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="apply the safe auto-fixes")
    parser.add_argument("--json", help="also write the full report here")
    parser.add_argument("--backup", help="where --write saves the rows it changes")
    args = parser.parse_args()

    report: list[dict] = []
    backup: list[dict] = []
    async with AsyncSessionLocal() as session:
        await scan_lessons(session, args.write, report, backup)
        await scan_question_bank(session, report)
        scan_game_banks(report)
        if args.write and backup:
            path = Path(args.backup or f"blank_contract_backup_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.json")
            path.write_text(json.dumps(backup, ensure_ascii=False, default=str))
            print(f"backup of {len(backup)} lessons -> {path}")
            await session.commit()

    fixable = [r for r in report if r["auto_fix"]]
    manual = [r for r in report if not r["auto_fix"]]
    for label, rows in (("AUTO-FIXABLE", fixable), ("NEEDS A PERSON", manual)):
        print(f"\n== {label}: {len(rows)}")
        for r in rows[:60]:
            print(f"- [{r['table']}] {r.get('lesson') or r['id']} #{r.get('exercise', '')}: {r['question']!r} -> {r['answer']!r}")
            print(f"    {'; '.join(r['problems'])}")
            if r["auto_fix"]:
                print(f"    => {r['fixed_question']!r} / {r['fixed_answer']!r}")
    print(f"\ntotal flagged: {len(report)} ({len(fixable)} auto-fixable){' — APPLIED' if args.write else ' — dry run, nothing written'}")
    if args.json:
        Path(args.json).write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
