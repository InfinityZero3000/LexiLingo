"""What completing a game session writes besides the XP award: misses and the repeat decay.

The route keeps the order of operations (lock, grade, misses, rescues, decay,
award, commit); the rules each step applies live here.
"""

from __future__ import annotations

import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Iterable, Mapping

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.games import GameSession
from app.services import game_play_service as game_play
from app.services.game_fsrs_service import record_game_grammar_lapse, record_game_vocab_lapse
from app.services.learner_error_service import record_learner_error
from app.services.mistake_notebook_service import game_mistake_entry, upsert_mistake

# The same word or question pays xp, xp/2, xp/4 ... within this window.
REWARD_DECAY_WINDOW = timedelta(hours=24)
# ponytail: reads the last 500 paid sessions; a person plays far fewer in a
# day. Move to a (user, key, day) counter table if anything ever plays more.
DECAY_SESSION_SCAN = 500
VOCAB_GAMES = frozenset({"word_scramble", "spelling_bee", "matching", "hangman"})


@dataclass(frozen=True)
class RepeatDecay:
    base_xp: int
    paid_keys: list[str]
    lost_xp: int


async def overlaps_a_paid_session(
    db: AsyncSession,
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    started_at: datetime,
    completed_at: datetime,
) -> bool:
    """Whether another session that earned XP was played during this one."""
    return await db.scalar(
        select(GameSession.id).where(
            GameSession.user_id == user_id,
            GameSession.id != session_id,
            GameSession.xp_earned > 0,
            GameSession.completed_at > started_at,
            GameSession.started_at < completed_at,
        ).limit(1)
    ) is not None


async def reward_keys_paid_since(
    db: AsyncSession, user_id: uuid.UUID, since: datetime
) -> Counter:
    """How often each word or question was paid in completed sessions since `since`."""
    rows = await db.scalars(
        select(GameSession.session_data)
        .where(
            GameSession.user_id == user_id,
            GameSession.xp_earned > 0,
            GameSession.completed_at >= since,
        )
        .order_by(GameSession.completed_at.desc())
        .limit(DECAY_SESSION_SCAN)
    )
    return Counter(
        key
        for data in rows
        for key in ((data or {}).get("score_result") or {}).get("paid_keys") or []
    )


async def apply_repeat_decay(
    db: AsyncSession,
    user_id: uuid.UUID,
    *,
    expected_items: list[dict[str, Any]],
    xp_by_id: Mapping[str, int],
    paid_ids: Iterable[str],
    base_xp: int,
    completed_at: datetime,
) -> RepeatDecay:
    """Pay each item xp, xp/2, xp/4 ... by how often its reward key paid in the window.

    `reward_key` hashes a question's `prompt` with its answer and options: an item
    without its prompt would share a key with every question that has the same
    answer and options, and decay them together.
    """
    items_by_id = {str(item["id"]).strip(): item for item in expected_items}
    times_paid = await reward_keys_paid_since(db, user_id, completed_at - REWARD_DECAY_WINDOW)
    lost = 0
    paid_keys: list[str] = []
    for item_id in paid_ids:
        key = game_play.reward_key(items_by_id[item_id])
        paid = game_play.decayed_xp(xp_by_id[item_id], times_paid[key])
        lost += xp_by_id[item_id] - paid
        if paid > 0:
            # Only real payouts count; a zero must not keep a word at zero.
            times_paid[key] += 1
            paid_keys.append(key)
    return RepeatDecay(base_xp=max(0, base_xp - lost), paid_keys=paid_keys, lost_xp=lost)


async def record_game_misses(
    db: AsyncSession,
    user_id: uuid.UUID,
    session: GameSession,
    *,
    expected_items: list[dict[str, Any]],
    incorrect_ids: set[str],
    answered: set[str],
    submitted_by_id: Mapping[str, str],
    course_round: bool,
    completed_at: datetime,
) -> None:
    """Log answered misses, updating review schedules only for course rounds."""
    for expected in expected_items:
        item_id = str(expected["id"]).strip()
        if item_id not in incorrect_ids or item_id not in answered:
            continue
        submitted_answer = submitted_by_id[item_id]
        await record_learner_error(
            db,
            user_id=user_id,
            source="game",
            is_correct=False,
            submitted_answer=submitted_answer,
            correct_answer=str(expected["answer"] or ""),
            context={"game_type": session.game_type, "session_id": str(session.id)},
        )
        mistake = game_mistake_entry(session.game_type, expected, submitted_answer, str(session.id))
        if mistake is not None:
            await upsert_mistake(db, user_id, mistake, completed_at)
        if not course_round:
            continue
        if session.game_type in VOCAB_GAMES:
            await record_game_vocab_lapse(db, user_id=user_id, game_word_id=str(expected["id"]))
        elif session.game_type == "grammar_quiz" and expected.get("topic"):
            await record_game_grammar_lapse(db, user_id=user_id, topic=expected["topic"])
