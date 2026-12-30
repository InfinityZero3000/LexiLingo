"""Game API routes.

The monolithic router remains the registered implementation. Game constants,
content endpoints, and scoring endpoints intentionally live here together.
"""

import logging
import random
import uuid
from typing import Annotated, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cefr import CEFR_LEVEL_SET
from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.core.game_banks import FILL_BLANK_BANK, GAME_WORDS_SEED, GRAMMAR_QUIZ_BANK
from app.crud.games import (
    create_game_session,
)
from app.models.games import GameWord
from app.models.user import User
from app.services import game_play_service as game_play
from app.services import unit_milestones

logger = logging.getLogger(__name__)


router = APIRouter(prefix="/games", tags=["Games"])

def _session_id(session) -> str:
    return str(session.id)

# ── CEFR Timer / XP Config ────────────────────────────────────────────────────

# Content difficulty for the current round, independent of the learner profile.
TIMER_BY_LEVEL = {"A1": 90, "A2": 80, "B1": 70, "B2": 60, "C1": 50, "C2": 45}
MATCH_SECONDS = {"A1": 60, "A2": 55, "B1": 50, "B2": 45, "C1": 40, "C2": 35}
BLANK_SECONDS = {"A1": 20, "A2": 19, "B1": 18, "B2": 17, "C1": 16, "C2": 15}
QUIZ_SECONDS = {"A1": 18, "A2": 17, "B1": 16, "B2": 15, "C1": 14, "C2": 13}

XP_BY_LEVEL = {
    "A1": 10, "A2": 10,
    "B1": 15, "B2": 20,
    "C1": 25, "C2": 30,
}

# ── Embedded Seed Words ───────────────────────────────────────────────────────
# Used to auto-seed the DB and supplement sparse levels in all four word games.


# ── Fill in the Blank Question Bank ───────────────────────────────────────────
# Completely separate from the grammar quiz bank.
# Topics per level:
#   A1 → present simple, to be, possessives
#   A2 → past simple, going to
#   B1 → present perfect, modals
#   B2 → passive, conditionals
#
# Each entry: sentence (with '___'), options (4), correct_answer (str),
#             grammar_tip, cefr_level


# ── Grammar Quiz Question Bank ────────────────────────────────────────────────
# Separate from FILL_BLANK_BANK. Organized by CEFR level and grammar topic.
# Topics per level:
#   A1 → present_simple, to_be
#   A2 → past_simple, future
#   B1 → present_perfect, modals
#   B2 → passive, conditional
#
# Each entry: question (str), options (4), correct_answer (str),
#             explanation, topic, cefr_level


# ── Auto-seed helper ───────────────────────────────────────────────────────────

_seed_done = False  # In-process flag to avoid re-seeding on every request


def _game_hint(w: GameWord) -> str:
    # rows seeded by the crawl script carry "Category: x" as their hint, which says nothing about the word
    if w.hint and not w.hint.startswith("Category:"):
        return w.hint
    return f"Starts with \"{w.word[0].upper()}\", {len(w.word)} letters"


async def _ensure_seeded(db: AsyncSession) -> None:
    """Seed the game_words table if it is empty (runs at most once per process)."""
    global _seed_done
    if _seed_done:
        return

    count_result = await db.execute(select(func.count()).select_from(GameWord))
    count = count_result.scalar() or 0
    if count > 0:
        _seed_done = True
        return

    logger.info("game_words table is empty — seeding initial word set...")
    await _insert_seed_words(db, GAME_WORDS_SEED)
    await db.commit()
    logger.info(f"Seeded {len(GAME_WORDS_SEED)} game words.")
    _seed_done = True


async def _insert_seed_words(db: AsyncSession, entries: list[dict]) -> list[GameWord]:
    rows = [
        {
            **entry,
            "id": uuid.uuid5(
                uuid.NAMESPACE_URL,
                f"lexilingo:game-word:{entry['cefr_level']}:{entry['word']}",
            ),
        }
        for entry in entries
    ]
    insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else pg_insert
    statement = insert(GameWord).on_conflict_do_nothing(index_elements=["id"])
    await db.execute(statement, rows)
    return [GameWord(**row) for row in rows]


def _game_level(level: str) -> str:
    level = level.strip().upper()
    if level not in CEFR_LEVEL_SET:
        raise HTTPException(status_code=422, detail="Choose a game level from A1 to C2.")
    return level


async def _words_at_level(
    db: AsyncSession, level: str, count: int, *, max_letters: int | None = None
) -> list[GameWord]:
    """Top up a sparse pool only from its own level. Letter games require A-Z."""
    await _ensure_seeded(db)
    result = await db.execute(
        select(GameWord).where(GameWord.cefr_level == level).order_by(GameWord.id)
    )
    words: dict[str, GameWord] = {}
    for word in result.scalars():
        if max_letters is not None and not (
            word.word.isascii() and word.word.isalpha() and len(word.word) <= max_letters
        ):
            continue
        words.setdefault(word.word.lower(), word)

    if len(words) < count:
        missing = [
            entry for entry in GAME_WORDS_SEED
            if entry["cefr_level"] == level
            and entry["word"] not in words
            and (max_letters is None or len(entry["word"]) <= max_letters)
        ]
        if missing:
            for word in await _insert_seed_words(db, missing):
                words[word.word] = word

    if not words:
        raise HTTPException(status_code=503, detail="No words available at this game level.")
    return list(words.values())


# Answers stay on the server (POST /sessions/{id}/attempt). Protocol 1, which
# sent the key and graded on the device, is gone: a client without protocol=2 gets a 422.
Protocol = Annotated[int, Query(ge=2, le=2)]


def _reveal(item: dict, *keys: str) -> dict:
    """What a protocol-2 client sees once the item is resolved."""
    return {key: item.get(key) for key in keys}


def _for_client(items: list[dict]) -> list[dict]:
    return [game_play.public(item) for item in items]


def _hangman_for_client(payload: dict, protocol: int) -> dict:
    word = payload["word"]
    public = {k: v for k, v in payload.items()
              if k not in {"word", "definition", "vietnamese_translation"}}
    public["hints"] = {k: v for k, v in payload["hints"].items() if k != "hint2_definition"}
    # Letters are blanks; spaces and hyphens show, as on paper.
    public["pattern"] = "".join("_" if c.isalpha() else c for c in word)
    public["protocol"] = protocol
    return public


# ============================================================================
# Game 1: Word Scramble
# ============================================================================

@router.get("/word-scramble")
async def get_word_scramble(
    protocol: Protocol,
    unit_id: uuid.UUID | None = None,
    level: str = Query("A1", description="CEFR level (A1-C2)"),
    count: int = Query(10, ge=3, le=20, description="Number of words to return"),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    """
    Get scrambled words for the Word Scramble game.

    Queries game_words filtered by CEFR level. Each word's letters are randomly
    shuffled so the player must reorder them to spell the correct word.

    Returns words with word_id, shuffled_letters, hint, definition, xp_value,
    and cefr_level.
    """
    if unit_id is not None:
        level = await unit_milestones.challenge_level(db, current_user.id, unit_id)
        count = unit_milestones.ROUND_SIZE
    level = _game_level(level)
    max_letters = {"A1": 6, "A2": 8}.get(level, 100)
    words = await _words_at_level(db, level, count, max_letters=max_letters)
    selected = random.sample(words, min(count, len(words)))

    items: List[dict] = []
    for w in selected:
        letters = list(w.word.upper())
        shuffled = letters.copy()
        # Guarantee letters are reordered (up to 20 attempts)
        attempts = 0
        while shuffled == letters and len(letters) > 1 and attempts < 20:
            random.shuffle(shuffled)
            attempts += 1

        items.append({
            "word_id": str(w.id),
            "word": w.word,
            "shuffled_letters": shuffled,
            "hint": _game_hint(w),
            "category": w.category,
            "definition": w.definition,
            "xp_value": w.xp_value,
            "cefr_level": w.cefr_level,
            "ipa_pronunciation": w.ipa_pronunciation,
            "example_sentence": w.example_sentence,
            "vietnamese_translation": w.vietnamese_translation,
        })

    session = await create_game_session(
        db,
        user_id=current_user.id,
        game_type="word_scramble",
        cefr_level=level,
        expected_items=[
            {
                "id": item["word_id"],
                "answer": item["word"],
                "xp_value": item["xp_value"],
                "reveal": _reveal(item, "word", "ipa_pronunciation", "definition",
                                  "example_sentence", "vietnamese_translation"),
            }
            for item in items
        ],
        session_metadata={
            "protocol": protocol,
            **({"unit_id": str(unit_id)} if unit_id is not None else {}),
        },
    )

    return {
        "session_id": _session_id(session),
        "game": "word_scramble",
        "protocol": protocol,
        "cefr_level": level,
        "timer_seconds": TIMER_BY_LEVEL[level],
        "base_xp_per_word": XP_BY_LEVEL.get(level, 10),
        "streak_bonus_threshold": 3,
        "words": _for_client(items),
        "total": len(items),
    }


# ============================================================================
# Game 2: Matching
# ============================================================================

@router.get("/matching")
async def get_matching_game(
    protocol: Protocol,
    level: str = Query("A1", description="CEFR level (A1-C2)"),
    count: int = Query(6, description="Number of pairs: 4, 6, or 8"),
    variant: str = Query("definition", description="Match type: definition | synonym | vietnamese"),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    """
    Get word pairs for the Matching game.

    The player connects words in the left column to their matching
    definition / synonym / Vietnamese translation in the right column.

    Both columns are shuffled independently. Only the server knows the pairings.
    """
    level = _game_level(level)
    if count not in (4, 6, 8):
        count = 6
    words = await _words_at_level(db, level, count)
    selected = random.sample(words, min(count, len(words)))

    pairs: List[dict] = []
    for w in selected:
        if variant == "synonym" and w.synonyms and len(w.synonyms) > 0:
            match_text = w.synonyms[0]
        elif variant == "vietnamese" and w.vietnamese_translation:
            match_text = w.vietnamese_translation
        else:
            match_text = w.definition

        pairs.append({
            "word_id": str(w.id),
            "word": w.word,
            "match_text": match_text,
            "variant": variant,
        })

    # Shuffle both columns independently
    words_column = [p["word"] for p in pairs]
    definitions_column = [p["match_text"] for p in pairs]
    random.shuffle(words_column)
    random.shuffle(definitions_column)

    session = await create_game_session(
        db,
        user_id=current_user.id,
        game_type="matching",
        cefr_level=level,
        expected_items=[
            {
                "id": pair["word_id"],
                "answer": pair["match_text"],
                "xp_value": next(
                    w.xp_value for w in selected if str(w.id) == pair["word_id"]
                ),
                "reveal": _reveal(pair, "word", "match_text"),
            }
            for pair in pairs
        ],
        session_metadata={"variant": variant, "protocol": protocol},
    )
    left = [{"word_id": p["word_id"], "word": p["word"]} for p in pairs]
    random.shuffle(left)

    return {
        "session_id": _session_id(session),
        "game": "matching",
        "protocol": protocol,
        "cefr_level": level,
        "variant": variant,
        "timer_seconds": MATCH_SECONDS[level],
        "time_bonus_threshold": 0.5,
        "base_xp": sum(w.xp_value for w in selected),
        "words": left,
        "words_column": words_column,
        "definitions_column": definitions_column,
        "total_pairs": len(pairs),
    }


# ============================================================================
# Game 3: Spelling Bee
# ============================================================================

@router.get("/spelling-bee")
async def get_spelling_bee(
    protocol: Protocol,
    level: str = Query("A1", description="CEFR level (A1-C2)"),
    count: int = Query(8, ge=3, le=15, description="Number of words"),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    """
    Get words for the Spelling Bee game.

    The player hears the word spoken (TTS is handled client-side or via the
    separate AI service) and must type the correct spelling.

    audio_url is always null — TTS pronunciation is generated at the client
    or via the AI service's /tts endpoint directly.

    Returns word_id, word, ipa_pronunciation, definition, example_sentence,
    xp_value, and audio_url.
    """
    level = _game_level(level)
    words = await _words_at_level(db, level, count)
    selected = random.sample(words, min(count, len(words)))

    items: List[dict] = []
    for w in selected:
        items.append({
            "word_id": str(w.id),
            "word": w.word,
            "ipa_pronunciation": w.ipa_pronunciation,
            "definition": w.definition,
            "example_sentence": w.example_sentence,
            "xp_value": w.xp_value,
            "audio_url": None,
            "vietnamese_translation": w.vietnamese_translation,
        })

    session = await create_game_session(
        db,
        user_id=current_user.id,
        game_type="spelling_bee",
        cefr_level=level,
        expected_items=[
            {
                "id": item["word_id"],
                "answer": item["word"],
                "xp_value": item["xp_value"],
                "reveal": _reveal(item, "word", "ipa_pronunciation", "definition",
                                  "example_sentence", "vietnamese_translation"),
            }
            for item in items
        ],
        session_metadata={"protocol": protocol},
    )
    # The word is what is heard, so its audio is made here.
    for item in items:
        item["audio_url"] = f"/games/sessions/{session.id}/items/{item['word_id']}/audio"

    return {
        "session_id": _session_id(session),
        "game": "spelling_bee",
        "protocol": protocol,
        "cefr_level": level,
        "timer_seconds": TIMER_BY_LEVEL[level],
        "words": _for_client(items),
        "total": len(items),
    }


# ============================================================================
# Game 4: Hangman
# ============================================================================

@router.get("/hangman")
async def get_hangman_word(
    protocol: Protocol,
    level: str = Query("A1", description="CEFR level (A1-C2)"),
    category: Optional[str] = Query(None, description="Optional category filter"),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    """
    Get a single random word for the Hangman game.

    Queries game_words filtered by CEFR level (and optionally category).
    If the category is empty, relax the category only, never the level.
    """
    level = _game_level(level)
    words = await _words_at_level(db, level, 8, max_letters=100)
    if category:
        words = [word for word in words if word.category == category] or words
    word_obj = random.choice(words)
    hint2_cost = max(1, word_obj.xp_value // 4)
    hint3_cost = max(1, word_obj.xp_value // 3)
    session = await create_game_session(
        db,
        user_id=current_user.id,
        game_type="hangman",
        cefr_level=word_obj.cefr_level,
        category=word_obj.category,
        expected_items=[
            {
                "id": str(word_obj.id),
                "answer": word_obj.word,
                "xp_value": word_obj.xp_value,
                "reveal": {
                    "word": word_obj.word,
                    "definition": word_obj.definition or "",
                    "vietnamese_translation": word_obj.vietnamese_translation,
                },
            }
        ],
        session_metadata={
            "hint_costs": [hint2_cost, hint3_cost],
            "max_lives": 6,
            "protocol": protocol,
        },
    )
    return _hangman_for_client({
        "session_id": _session_id(session),
        "word_id": str(word_obj.id),
        "word": word_obj.word,
        "category": word_obj.category,
        "hint": _game_hint(word_obj),
        "definition": word_obj.definition,
        "letter_count": word_obj.letter_count,
        "xp_value": word_obj.xp_value,
        "base_xp": word_obj.xp_value,
        "max_lives": 6,
        "vietnamese_translation": word_obj.vietnamese_translation,
        "hints": {
            "hint1_free": _game_hint(word_obj),
            "hint2_xp_cost": hint2_cost,
            "hint2_definition": word_obj.definition or "",
            "hint3_xp_cost": hint3_cost,
        },
        "cefr_level": word_obj.cefr_level,
    }, protocol)


# ============================================================================
# Game 5: Fill in the Blank
# ============================================================================

@router.get("/fill-blank")
async def get_fill_blank(
    protocol: Protocol,
    level: str = Query("A1", description="CEFR level (A1-C2)"),
    count: int = Query(8, ge=3, le=15, description="Number of questions"),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    """
    Get fill-in-the-blank questions from the hardcoded grammar question bank.

    Questions are organized by CEFR level:
      A1 → present simple, to be, possessives
      A2 → past simple, going to
      B1 → present perfect, modals
      B2 → passive, conditionals
      C1–C2 → inversion, idioms, formal structures

    Each question has a sentence with a '___' placeholder, four shuffled
    answer choices, the correct answer as a string, and a grammar tip.

    The server stores the answer key with the session.
    """
    level = _game_level(level)
    pool = FILL_BLANK_BANK[level]

    selected = random.sample(pool, min(count, len(pool)))

    questions: List[dict] = []
    for i, q in enumerate(selected, start=1):
        shuffled_options = q["options"].copy()
        random.shuffle(shuffled_options)

        questions.append({
            "id": i,
            "sentence": q["sentence"],
            "options": shuffled_options,
            "correct_answer": q["correct_answer"],
            "grammar_tip": q["grammar_tip"],
            "cefr_level": q["cefr_level"],
        })

    session = await create_game_session(
        db,
        user_id=current_user.id,
        game_type="fill_blank",
        cefr_level=level,
        expected_items=[
            {
                "id": str(question["id"]),
                "answer": question["correct_answer"],
                "xp_value": XP_BY_LEVEL[level],
                "options": question["options"],
                "reveal": _reveal(question, "correct_answer", "grammar_tip"),
                "prompt": question["sentence"],
            }
            for question in questions
        ],
        session_metadata={"protocol": protocol},
    )

    return {
        "session_id": _session_id(session),
        "game": "fill_blank",
        "protocol": protocol,
        "cefr_level": level,
        "timer_seconds_per_question": BLANK_SECONDS[level],
        "total_xp": len(questions) * XP_BY_LEVEL[level],
        "questions": _for_client(questions),
        "total": len(questions),
    }


# ============================================================================
# Game 6: Grammar Quiz
# ============================================================================

@router.get("/grammar-quiz")
async def get_grammar_quiz(
    protocol: Protocol,
    level: str = Query("A1", description="CEFR level (A1-C2)"),
    topic: Optional[str] = Query(None, description="Grammar topic filter (optional)"),
    count: int = Query(10, ge=3, le=15, description="Number of questions"),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    """
    Get grammar quiz questions from the hardcoded question bank.

    Questions are organized by CEFR level and grammar topic:
      A1 → present_simple, to_be
      A2 → past_simple, future
      B1 → present_perfect, modals
      B2 → passive, conditional
      C1–C2 → inversion, ellipsis, complex clauses

    When topic is provided, only questions matching that topic are returned.
    Options are shuffled independently on each request.
    The answer is revealed after the player submits a choice.

    The server stores the answer key with the session.
    """
    level = _game_level(level)
    pool = GRAMMAR_QUIZ_BANK[level]

    # Filter by topic; fall back to full pool if topic produces no results
    if topic:
        filtered = [q for q in pool if q.get("topic") == topic]
        if filtered:
            pool = filtered

    selected = random.sample(pool, min(count, len(pool)))

    questions: List[dict] = []
    for i, q in enumerate(selected, start=1):
        shuffled_options = q["options"].copy()
        random.shuffle(shuffled_options)

        questions.append({
            "id": i,
            "question": q["question"],
            "options": shuffled_options,
            "correct_answer": q["correct_answer"],
            "explanation": q["explanation"],
            "topic": q["topic"],
            "cefr_level": q["cefr_level"],
        })

    session = await create_game_session(
        db,
        user_id=current_user.id,
        game_type="grammar_quiz",
        cefr_level=level,
        expected_items=[
            {
                "id": str(question["id"]),
                "answer": question["correct_answer"],
                "xp_value": XP_BY_LEVEL[level],
                "topic": question["topic"],
                "options": question["options"],
                "reveal": _reveal(question, "correct_answer", "explanation"),
                "prompt": question["question"],
            }
            for question in questions
        ],
        session_metadata={"topic": topic or "mixed", "protocol": protocol},
    )

    return {
        "session_id": _session_id(session),
        "game": "grammar_quiz",
        "protocol": protocol,
        "cefr_level": level,
        "topic": topic or "mixed",
        "timer_seconds_per_question": QUIZ_SECONDS[level],
        "total_xp": len(questions) * XP_BY_LEVEL[level],
        "questions": _for_client(questions),
        "total": len(questions),
    }


# ============================================================================
# Protocol 2: one attempt at a time, graded here
# ============================================================================


# ============================================================================
# Game Session Completion
# ============================================================================


# ============================================================================
# Game Categories Metadata
# ============================================================================

@router.get("/categories")
async def get_game_categories(
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user),
):
    """Get distinct word categories and their word counts from the game_words table."""
    await _ensure_seeded(db)

    result = await db.execute(
        select(GameWord.category, func.count(GameWord.id).label("count"))
        .group_by(GameWord.category)
    )
    rows = result.all()

    return {
        "categories": [
            {
                "id": row.category,
                "label": row.category.replace("_", " ").title(),
                "count": row.count,
            }
            for row in rows
        ]
    }
