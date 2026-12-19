"""Draft reading lessons from openly licensed passages (Simple English Wikipedia at a pinned revision).

Passages come only from `reading_passage_manifest.json`. The model writes questions about a short
excerpt, each with a quoted sentence as evidence; a second blind pass must answer the same way,
and the explanation the learner sees is that quote. Lessons land in an unpublished course
"Reading from open sources - <level>", `needs_review`, with the source and its licence in the
lesson description. Nothing is published and nothing is written without --write.

    venv/bin/python3 scripts/generate_reading_lessons.py --level A2 --passages swp-honey-bee,swp-penguin
    venv/bin/python3 scripts/generate_reading_lessons.py --level A2 --write
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

import httpx
from dotenv import load_dotenv
from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.models.course import Course, Lesson, Unit  # noqa: E402
from app.services import content_deletion, content_evidence as ce  # noqa: E402
from app.services.ielts_paper_builder import ManifestError, PassageSource, parse_manifest  # noqa: E402
from app.services.passage_source import (  # noqa: E402
    USER_AGENT,
    GroqChat,
    PassageRefused,
    RobotsDenied,
    fetch_paragraphs,
    groq_keys,
    log,
)
from app.services.reading_lessons import PROMPT_VERSION, build_lesson  # noqa: E402

load_dotenv()

MANIFEST_PATH = Path(__file__).resolve().parent / "reading_passage_manifest.json"
GROQ_MODEL = os.getenv("READING_GEN_MODEL", "qwen/qwen3.8-27b")
UNIT_TITLE = "Reading from open sources"


def load_manifest(path: Path = MANIFEST_PATH) -> list[PassageSource]:
    return parse_manifest(json.loads(path.read_text(encoding="utf-8")))


def lesson_fields(source: PassageSource, built: dict, retrieved_at: str) -> dict:
    return {
        "title": f"Reading: {source.title}",
        "description": f"{source.attribution}. {source.canonical_url}",
        "outcome": f"You can read a short text about {source.title.lower()} and answer questions about it.",
        "skill": "reading",
        "content": {
            "exercises": built["exercises"],
            "provenance": ce.build_provenance(
                "ai_batch",
                generator="reading-lessons",
                model=GROQ_MODEL,
                prompt_version=PROMPT_VERSION,
                verification=built["verification"],
            ),
            "source": {"id": source.id, "url": source.canonical_url, "license_id": source.license_id, "retrieved_at": retrieved_at},
        },
    }


async def save(db, level: str, lessons: list[dict], replace: bool = False) -> tuple[str, int]:
    """Add the lessons to the level's draft course; a title already there is left as it is,
    unless `replace` and it is still this generator's own unreviewed draft."""
    title = f"Reading from open sources - {level}"
    course = (await db.execute(select(Course).where(Course.title == title))).scalars().first()
    if course is None:
        course = Course(title=title, language="en", level=level, is_published=False, skill="reading")
        db.add(course)
        await db.flush()
    elif course.is_published:
        raise PassageRefused(f"'{title}' is published; unpublish it first or the lessons would go live unreviewed")
    unit = (await db.execute(select(Unit).where(Unit.course_id == course.id, Unit.title == UNIT_TITLE))).scalars().first()
    if unit is None:
        unit = Unit(course_id=course.id, title=UNIT_TITLE, order_index=0)
        db.add(unit)
        await db.flush()
    if replace:
        wanted = {f["title"]: f["content"]["source"]["id"] for f in lessons}
        # Locked, so a concurrent approval cannot slip in between the check and the delete.
        rows = await db.execute(select(Lesson).where(Lesson.course_id == course.id).with_for_update())
        for old in rows.scalars():
            provenance = (old.content or {}).get("provenance", {})
            ours = (
                provenance.get("generator") == "reading-lessons"
                and not provenance.get("human_edited")
                and (old.content or {}).get("source", {}).get("id") == wanted.get(old.title)
            )
            if ours and old.review_status == "needs_review":
                await content_deletion.ensure_lesson_deletable(db, old.id)
                await db.delete(old)
        await db.flush()
    rows = (await db.execute(select(Lesson.title, Lesson.order_index).where(Lesson.course_id == course.id))).all()
    existing = {title for title, _ in rows}
    next_index = max((index for _, index in rows), default=-1) + 1
    added = 0
    for fields in lessons:
        if fields["title"] in existing:
            continue
        db.add(Lesson(course_id=course.id, unit_id=unit.id, order_index=next_index + added, lesson_type="lesson", **fields))
        added += 1
    await db.commit()
    return title, added


async def run(args: argparse.Namespace, chat_factory=None, db=None) -> dict:
    manifest = {s.id: s for s in load_manifest() if s.site == "simple.wikipedia.org"}
    ids = args.passages.split(",") if args.passages else list(manifest)
    unknown = [i for i in ids if i not in manifest]
    if unknown:
        raise PassageRefused(f"not in the manifest: {', '.join(unknown)}")
    lessons: list[dict] = []
    refused: dict[str, str] = {}
    async with httpx.AsyncClient(headers={"User-Agent": USER_AGENT}, follow_redirects=True, timeout=60.0) as client:
        chat = (chat_factory or GroqChat)(client, groq_keys(), GROQ_MODEL, args.concurrency, args.delay)
        for pid in ids:
            log(f"{pid}: fetching")
            try:
                paragraphs, retrieved_at = await fetch_paragraphs(client, manifest[pid])
                built = await build_lesson(chat, manifest[pid], paragraphs, args.level, lint=ce.gate_item_lint)
            except (PassageRefused, RobotsDenied) as exc:
                refused[pid] = str(exc)
                log(f"{pid}: refused: {exc}")
                continue
            lessons.append(lesson_fields(manifest[pid], built, retrieved_at))
    result = {"lessons": len(lessons), "refused": refused, "course": None, "added": 0}
    if args.write and lessons:
        result["course"], result["added"] = await save(db, args.level, lessons, args.replace)
    elif not args.write:
        for fields in lessons:
            exercises = fields["content"]["exercises"]
            log(f"\n{fields['title']} ({len(exercises)} exercises)\n{fields['description']}")
            # Every question repeats the excerpt in front of its own text; show it once.
            lead = os.path.commonprefix([e["question"] for e in exercises[:-1]])
            lead = lead[: lead.rfind(" ") + 1]
            log(f"EXCERPT: {lead.strip()}")
            for e in exercises:
                log(f"  [{e['ui_type']}] {e['question'][len(lead):].strip() if e['question'].startswith(lead) else e['question']}"
                    f" -> {e['correct_answer']}   ({e['explanation']})")
    return result


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--level", required=True, choices=["A1", "A2", "B1", "B2"])
    parser.add_argument("--passages", help="comma-separated ids from the manifest (default: all)")
    parser.add_argument("--write", action="store_true", help="save as draft lessons; default only prints")
    parser.add_argument("--replace", action="store_true", help="with --write, redo lessons that are still unreviewed drafts of this generator")
    parser.add_argument("--concurrency", type=int, default=2)
    parser.add_argument("--delay", type=float, default=6.0)
    return parser.parse_args(argv)


async def main(args: argparse.Namespace) -> int:
    from app.core.database import AsyncSessionLocal

    try:
        async with AsyncSessionLocal() as db:
            result = await run(args, db=db)
    except (PassageRefused, ManifestError) as exc:
        log(f"refused: {exc}")
        return 1
    log(json.dumps(result, indent=2))
    return 0 if result["lessons"] else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main(parse_args())))
