"""Create or refresh mistake notebook entries; the caller commits."""

import hashlib
import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.mistake import MistakeNotebookEntry
from app.schemas.mistakes import MistakeNotebookEntryCreate


def question_hash(question: str) -> str:
    normalized = " ".join(question.lower().split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


async def find_existing_entry(
    db: AsyncSession,
    user_id: uuid.UUID,
    payload: MistakeNotebookEntryCreate,
) -> MistakeNotebookEntry | None:
    if payload.id:
        result = await db.execute(
            select(MistakeNotebookEntry).where(
                MistakeNotebookEntry.user_id == user_id,
                MistakeNotebookEntry.client_id == payload.id,
            )
        )
        existing = result.scalar_one_or_none()
        if existing:
            return existing

    result = await db.execute(
        select(MistakeNotebookEntry).where(
            MistakeNotebookEntry.user_id == user_id,
            MistakeNotebookEntry.source_type == payload.source_type,
            MistakeNotebookEntry.source_id == payload.source_id,
            MistakeNotebookEntry.question_hash == question_hash(payload.question),
        ).order_by(MistakeNotebookEntry.last_seen_at.desc()).limit(1)
    )
    # Not unique: re-pointing a client id at another question can leave two rows for one.
    return result.scalar_one_or_none()


def refresh_existing_entry(
    entry: MistakeNotebookEntry,
    payload: MistakeNotebookEntryCreate,
    now: datetime,
) -> None:
    entry.client_id = payload.id or entry.client_id
    entry.source_type = payload.source_type
    entry.source_id = payload.source_id
    entry.source_title = payload.source_title
    entry.question = payload.question
    entry.question_hash = question_hash(payload.question)
    entry.selected_answer = payload.selected_answer
    entry.correct_answer = payload.correct_answer
    entry.explanation = payload.explanation
    entry.skill = payload.skill or entry.skill
    entry.extra_data = payload.metadata if payload.metadata is not None else entry.extra_data
    entry.status = "open"
    entry.reviewed_at = None
    entry.attempt_count += 1
    entry.last_seen_at = now
    entry.updated_at = now


async def upsert_mistake(
    db: AsyncSession,
    user_id: uuid.UUID,
    payload: MistakeNotebookEntryCreate,
    now: datetime,
) -> MistakeNotebookEntry:
    """Reopen the entry for the same question, or add one. Flushes, never commits."""
    existing = await find_existing_entry(db, user_id, payload)
    if existing:
        refresh_existing_entry(existing, payload, now)
        await db.flush()
        return existing

    entry = MistakeNotebookEntry(
        user_id=user_id,
        client_id=payload.id or None,
        source_type=payload.source_type,
        source_id=payload.source_id,
        source_title=payload.source_title,
        question=payload.question,
        question_hash=question_hash(payload.question),
        selected_answer=payload.selected_answer,
        correct_answer=payload.correct_answer,
        explanation=payload.explanation,
        skill=payload.skill or "general",
        status="open",
        review_count=0,
        attempt_count=1,
        extra_data=payload.metadata,
        created_at=now,
        updated_at=now,
        reviewed_at=None,
        last_seen_at=now,
    )
    db.add(entry)
    await db.flush()
    return entry


GAME_MISTAKE_SOURCES = {"fill_blank": "game_fill_blank", "grammar_quiz": "game_grammar_quiz"}


def game_mistake_entry(
    game_type: str,
    expected: dict,
    submitted_answer: str,
    session_id: str,
) -> MistakeNotebookEntryCreate | None:
    """A notebook entry for one wrong, server-graded game answer; None when it has no question to show.

    ``source_id`` is the game, not the session, so missing the same question again
    reopens its entry instead of adding one per round.
    """
    source_type = GAME_MISTAKE_SOURCES.get(game_type)
    prompt = str(expected.get("prompt") or "").strip()
    if source_type is None or not prompt:
        return None
    reveal = expected.get("reveal") or {}
    topic = str(expected.get("topic") or "").strip()
    title = f"{source_type}:{topic.replace('_', ' ').title()}" if topic else source_type
    return MistakeNotebookEntryCreate(
        source_type=source_type,
        source_id=source_type,
        source_title=title,
        question=prompt,
        selected_answer=str(submitted_answer or ""),
        correct_answer=str(expected.get("answer") or ""),
        explanation=str(reveal.get("explanation") or reveal.get("grammar_tip") or ""),
        skill="grammar",
        metadata={"game_type": game_type, "session_id": session_id},
    )


def lesson_mistake_entry(
    exercise: dict, *, lesson_id: uuid.UUID, lesson_title: str, submitted_answer: object
) -> MistakeNotebookEntryCreate | None:
    """A notebook entry for one wrong, server-graded lesson answer; None when it has no question to show.

    The source is the question, not the attempt: missing it again reopens its entry.
    """
    question = str(exercise.get("question") or "").replace("{blank}", "____").strip()
    if not question:
        return None
    if isinstance(submitted_answer, dict):
        submitted_answer = ", ".join(f"{k}: {v}" for k, v in submitted_answer.items())
    return MistakeNotebookEntryCreate(
        source_type="lesson",
        source_id=f"{lesson_id}:{exercise['id']}"[:255],
        source_title=(lesson_title or "")[:500],
        question=question[:5000],
        selected_answer=str(submitted_answer or "")[:5000],
        correct_answer=str(exercise.get("correct_answer") or "")[:5000],
        explanation=str(exercise.get("explanation") or "")[:5000],
        skill=str(exercise.get("skill") or "general")[:80],
        metadata={"lesson_id": str(lesson_id), "question_id": exercise["id"], "ui_type": exercise.get("ui_type")},
    )
