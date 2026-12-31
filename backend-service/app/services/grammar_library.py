"""Grammar lessons learners read. Reading is not evidence: nothing here records progress."""

import hashlib
import json
from pathlib import Path
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cefr import CEFR_LEVELS
from app.core.refusal import refusal
from app.models.content import GrammarItem
from app.services.admin_audit import build_audit_log

MIN_CONTENT_CHARS = 200
MIN_EXAMPLES = 3
DRAFTS = Path(__file__).resolve().parents[2] / "content" / "grammar" / "lessons.json"
PLACEHOLDER = "Explanation and guided examples for "

_READABLE = (GrammarItem.is_published.is_(True), GrammarItem.is_active.is_(True))


def publish_problems(item: GrammarItem) -> list[str]:
    """Why this lesson is not ready for learners; twelve seeded rows were one placeholder sentence each."""
    problems = []
    if item.is_active is False:
        problems.append("switch the lesson on")
    if not (item.summary or "").strip():
        problems.append("add a summary")
    if len((item.content or "").strip()) < MIN_CONTENT_CHARS:
        problems.append(f"write at least {MIN_CONTENT_CHARS} characters of explanation")
    if len([e for e in item.examples or [] if str(e).strip()]) < MIN_EXAMPLES:
        problems.append(f"add at least {MIN_EXAMPLES} examples")
    return problems


def ensure_publishable(item: GrammarItem) -> None:
    problems = publish_problems(item) if item.is_published else []
    if problems:
        raise refusal(
            422, f"This lesson cannot be published yet: {'; '.join(problems)}.",
            {"reason": "grammar_not_ready", "problems": problems},
        )


async def list_lessons(
    db: AsyncSession, *, level: str | None, query: str, limit: int, offset: int
) -> tuple[list[GrammarItem], int]:
    """By level, then teaching order."""
    where = list(_READABLE)
    if level:
        where.append(GrammarItem.level == level)
    if text := query.strip():
        where.append(
            or_(*(c.icontains(text, autoescape=True) for c in (
                GrammarItem.title, GrammarItem.topic, GrammarItem.summary, GrammarItem.summary_vi,
            )))
        )
    total = await db.scalar(select(func.count()).select_from(GrammarItem).where(*where))
    rows = await db.scalars(
        select(GrammarItem).where(*where)
        .order_by(GrammarItem.level, GrammarItem.order_index.nulls_last(), GrammarItem.title, GrammarItem.id)
        .limit(limit).offset(offset)
    )
    return list(rows), total or 0


async def read_lesson(db: AsyncSession, lesson_id: UUID) -> GrammarItem:
    lesson = await db.scalar(select(GrammarItem).where(GrammarItem.id == lesson_id, *_READABLE))
    if lesson is None:
        raise refusal(404, "Grammar lesson not found", {"reason": "grammar_not_found"})
    return lesson


async def levels_with_lessons(db: AsyncSession) -> list[str]:
    found = set(await db.scalars(select(GrammarItem.level).where(*_READABLE).distinct()))
    return [level for level in CEFR_LEVELS if level in found]


def load_drafts() -> list[dict]:
    """In the order they are taught."""
    return [
        {**lesson, "order_index": position}
        for position, lesson in enumerate(json.loads(DRAFTS.read_text(encoding="utf-8")), start=1)
    ]


async def fill_drafts(db: AsyncSession) -> dict[str, list[str]]:
    """Add the written lessons as unpublished drafts and give seeded placeholders their text.

    Matched on level and title; a lesson somebody wrote or published is never touched. Does not commit.
    """
    known = {(row.level, row.title): row for row in await db.scalars(select(GrammarItem))}
    done: dict[str, list[str]] = {"added": [], "filled": [], "kept": []}
    for draft in load_drafts():
        row = known.get((draft["level"], draft["title"]))
        name = f"{draft['level']} {draft['title']}"
        if row is None:
            db.add(GrammarItem(**draft, is_published=False))
            done["added"].append(name)
        elif row.content.startswith(PLACEHOLDER) and not row.is_published:
            for field in ("summary", "summary_vi", "content", "examples", "tags", "order_index"):
                setattr(row, field, draft.get(field))
            # Older seeds switched placeholders off, and the admin form has no control for it.
            row.is_active = True
            done["filled"].append(name)
        else:
            done["kept"].append(name)
    await db.flush()
    return done


async def add_vietnamese(db: AsyncSession, review: str) -> list[str]:
    """Give lessons their Vietnamese summary, published ones too. Does not commit.

    Skips a lesson that has one already, or whose English is no longer the text it was written from.
    """
    known = {(row.level, row.title): row for row in await db.scalars(select(GrammarItem))}
    done = []
    for draft in load_drafts():
        row = known.get((draft["level"], draft["title"]))
        text = draft.get("summary_vi")
        if not text or row is None or row.summary_vi or row.content != draft["content"]:
            continue
        row.summary_vi = text
        db.add(build_audit_log(
            actor_id=None, action="grammar_summary_vi", resource_type="grammar", resource_id=str(row.id),
            details={"review": review, "summary_sha256": hashlib.sha256(text.encode()).hexdigest()}, request=None,
        ))
        done.append(f"{row.level} {row.title}")
    await db.flush()
    return done


async def publish_reviewed(db: AsyncSession, review: str) -> list[str]:
    """Publish the lessons whose text is still exactly the reviewed file's. Does not commit.

    No account is named as the reader: `review` says who read them, and the audit row keeps it.
    """
    known = {(row.level, row.title): row for row in await db.scalars(select(GrammarItem))}
    published = []
    for draft in load_drafts():
        row = known.get((draft["level"], draft["title"]))
        reviewed = {name: draft.get(name) for name in ("summary", "summary_vi", "content", "examples")}
        if row is None or row.is_published or {name: getattr(row, name) for name in reviewed} != reviewed:
            continue
        row.is_published = True
        ensure_publishable(row)
        digest = hashlib.sha256(json.dumps(reviewed, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        db.add(build_audit_log(
            actor_id=None, action="grammar_publish", resource_type="grammar", resource_id=str(row.id),
            details={"review": review, "content_sha256": digest}, request=None,
        ))
        published.append(f"{row.level} {row.title}")
    await db.flush()
    return published
