"""Move exercises to the widget their content needs (dry run unless --apply).

    venv/bin/python -m scripts.fix_template_misuse            # report
    venv/bin/python -m scripts.fix_template_misuse --apply    # write
"""

from __future__ import annotations

import argparse
import asyncio
import copy

from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.models.course import Course, Lesson, Unit
from app.services.template_fit import retyped


async def run(apply: bool) -> int:
    changed = 0
    async with AsyncSessionLocal() as db:
        rows = (
            await db.execute(
                select(Lesson, Course.title, Course.is_published)
                .join(Unit, Unit.id == Lesson.unit_id)
                .join(Course, Course.id == Unit.course_id)
                .order_by(Course.title, Unit.order_index, Lesson.order_index)
            )
        ).all()
        for lesson, course_title, published in rows:
            content = lesson.content if isinstance(lesson.content, dict) else None
            exercises = (content or {}).get("exercises") or []
            new_exercises, notes = [], []
            for index, exercise in enumerate(exercises):
                fix = retyped(exercise) if isinstance(exercise, dict) else None
                if fix is None:
                    new_exercises.append(exercise)
                    continue
                fixed, reason = fix
                new_exercises.append(fixed)
                notes.append(
                    f"  #{index + 1} {exercise.get('ui_type')} -> {fixed['ui_type']}: {reason}\n"
                    f"      Q: {str(exercise.get('question'))[:110]!r}"
                )
            if not notes:
                continue
            changed += len(notes)
            state = "published" if published else "draft"
            print(f"{course_title} [{state}] / {lesson.title} ({lesson.id})")
            print("\n".join(notes))
            if apply:
                new_content = copy.deepcopy(content)
                new_content["exercises"] = new_exercises
                lesson.content = new_content
        if apply:
            await db.commit()
    print(f"\n{changed} exercises {'moved' if apply else 'would move'}" + ("" if apply else " (dry run)"))
    return changed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="write the changes")
    asyncio.run(run(parser.parse_args().apply))


if __name__ == "__main__":
    main()
