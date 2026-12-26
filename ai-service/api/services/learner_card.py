"""Learner card: the CAG half of Lexi's grounding.

The shared corpus (grammar, vocabulary, concepts) is retrieved per turn by
TRACE-CAG — that part is RAG-shaped and has to be, because the query decides
what is relevant. The learner's *own* facts are not a retrieval problem: the
answer to "what level am I" does not depend on the wording of the question.
So they are fetched once as a single aggregate, cached, and preloaded into
the prompt — CAG, one Redis GET on the hot path instead of a cross-service
join per turn.

Two things keep it cheap:
  - the card is only injected when the turn actually asks about the learner
    or about courses (see `detect_learner_intents`), so ordinary tutoring
    turns pay nothing and the tutor prompt stays undiluted;
  - a short TTL replaces an invalidation web. A learner who levels up sees
    the new level within `LEXI_LEARNER_CARD_TTL_SECONDS`.
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from urllib.parse import quote
from typing import Any

import httpx

from api.core.config import settings

logger = logging.getLogger(__name__)

_CACHE_PREFIX = "lexi:learner_card:"
_CACHE_TTL_SECONDS = 120
_FETCH_TIMEOUT_SECONDS = 1.5

# Vietnamese and English, because learners write in both here. Kept as plain
# substrings on a lowercased, accent-preserving haystack — a classifier call
# would cost more than the lookup it is gating.
_IDENTITY_PATTERNS = (
    "tên tôi", "tên mình", "tên em", "tôi tên", "mình tên", "tôi là ai",
    "mình là ai", "biết tôi", "biết mình", "hồ sơ", "thông tin của tôi",
    "thông tin cá nhân", "tài khoản của tôi",
    "my name", "who am i", "about me", "my profile", "my account",
)
_PROGRESS_PATTERNS = (
    "trình độ", "cấp độ", "level của", "tôi đang ở", "mình đang ở", "tiến độ",
    "điểm của tôi", "điểm của mình", "kết quả học", "streak", "chuỗi ngày",
    "xp của", "tôi học được", "mình học được", "tôi giỏi", "tôi yếu",
    "mình yếu", "điểm mạnh", "điểm yếu", "học tới đâu", "học đến đâu",
    "bao nhiêu bài", "bao nhiêu xp", "bao nhiêu điểm", "lên level", "lên trình",
    "tôi tiến bộ", "mình tiến bộ", "tôi đang học gì", "mình đang học gì",
    "my level", "my progress", "my score", "my streak", "my xp", "how am i doing",
    "my strengths", "my weaknesses", "am i improving", "how many lessons",
    "what am i studying", "what am i learning",
)
_COURSE_PATTERNS = (
    "khóa học", "khoá học", "học khóa", "học khoá", "nên học gì", "học gì tiếp",
    "học gì tiếp theo", "lộ trình", "gợi ý khóa", "gợi ý khoá", "phù hợp với tôi",
    "phù hợp với mình", "nên bắt đầu từ đâu", "bắt đầu từ đâu", "học gì bây giờ",
    "nên học cái gì", "khoá nào", "khóa nào",
    "course", "courses", "what should i learn",
    "what should i study", "recommend", "suggestion", "learning path",
    "where should i start", "what to learn next",
)
# A recall question has nothing to look up in the card, but it is exactly where "never invent" has to be in force.
_RECALL_PATTERNS = (
    "what did i tell", "what have i told", "what did i say", "do you remember", "did i mention",
    "last time i", "remember what i", "remember me",
    "nhớ không", "có nhớ", "bạn nhớ", "đã kể", "mình đã nói", "tôi đã nói", "tôi đã kể", "mình đã kể",
)

_SKILL_LABELS = {
    "listening": "listening",
    "speaking": "speaking",
    "reading": "reading",
    "writing": "writing",
    "vocabulary": "vocabulary",
    "grammar": "grammar",
}


def detect_learner_intents(text: str) -> set[str]:
    """Which slices of the learner card this turn needs, if any."""
    if not text:
        return set()
    haystack = re.sub(r"\s+", " ", text.lower())
    intents: set[str] = set()
    if any(pattern in haystack for pattern in _IDENTITY_PATTERNS):
        intents.add("identity")
    if any(pattern in haystack for pattern in _PROGRESS_PATTERNS):
        intents.add("progress")
    if any(pattern in haystack for pattern in _COURSE_PATTERNS):
        intents.add("course")
    if any(pattern in haystack for pattern in _RECALL_PATTERNS):
        intents.add("recall")
    return intents


async def _cache_get(user_id: str) -> dict[str, Any] | None:
    try:
        from api.core.redis_client import RedisClient

        redis = await RedisClient.get_instance()
        raw = await redis.get(f"{_CACHE_PREFIX}{user_id}")
        return json.loads(raw) if raw else None
    except Exception as exc:
        logger.debug("learner_card cache read skipped: %s", exc)
        return None


async def _cache_set(user_id: str, card: dict[str, Any]) -> None:
    try:
        from api.core.redis_client import RedisClient

        redis = await RedisClient.get_instance()
        await redis.set(
            f"{_CACHE_PREFIX}{user_id}", json.dumps(card), ex=_CACHE_TTL_SECONDS
        )
    except Exception as exc:
        logger.debug("learner_card cache write skipped: %s", exc)


async def invalidate(user_id: str) -> None:
    try:
        from api.core.redis_client import RedisClient

        redis = await RedisClient.get_instance()
        await redis.delete(f"{_CACHE_PREFIX}{user_id}")
    except Exception as exc:
        logger.debug("learner_card invalidate skipped: %s", exc)


async def get_learner_card(user_id: str, *, refresh: bool = False) -> dict[str, Any] | None:
    """Cached aggregate of this learner's own facts, or None if unavailable.

    Never raises: a chat turn must still answer when the backend is down, it
    just answers without the personal facts.
    """
    if not user_id or not settings.LEARNER_STATE_INTERNAL_TOKEN:
        return None

    cached = None if refresh else await _cache_get(user_id)
    if cached is not None:
        return cached

    # A miss is the interesting event — steady state should be mostly hits, so
    # a flood of these in production means the cache or the TTL is not working.
    logger.info("learner_card cache miss, fetching from backend")
    base_url = settings.LEARNER_STATE_API_URL.rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=_FETCH_TIMEOUT_SECONDS) as client:
            response = await client.get(
                f"{base_url}/learner-card/{quote(str(user_id), safe='')}",
                headers={
                    "X-LexiLingo-Service-Token": settings.LEARNER_STATE_INTERNAL_TOKEN,
                    "X-LexiLingo-Audience": settings.LEARNER_STATE_INTERNAL_AUDIENCE,
                },
            )
        if response.status_code >= 400:
            logger.warning("learner_card fetch http_%s", response.status_code)
            return None
        card = response.json()
    except Exception as exc:
        logger.warning("learner_card fetch failed (non-fatal): %s", exc)
        return None

    if not isinstance(card, dict):
        return None
    await _cache_set(user_id, card)
    return card


def render_card_facts(card: dict[str, Any], intents: set[str]) -> str:
    """Compact, grounded fact block for the system prompt.

    Only the slices the turn asked for — a course question does not need the
    learner's streak, and every extra line is prompt the tutor persona has to
    compete with.
    """
    if not intents or (not card and intents != {"recall"}):
        return ""
    card = card or {}

    lines: list[str] = []

    if "identity" in intents or "progress" in intents:
        name = _preferred_name(card)
        if name:
            lines.append(f"Name: {name}")
        if card.get("native_language"):
            lines.append(f"Mother tongue: {card['native_language']}")
        if card.get("member_since"):
            lines.append(f"Joined: {card['member_since']}")
        if card.get("goal"):
            lines.append(f"Learning goal: {card['goal']}")
        if card.get("interest"):
            lines.append(f"Interest: {card['interest']}")

    if "progress" in intents:
        level = card.get("assessed_level") or card.get("cefr_level") or "unknown"
        certified = card.get("certified_level")
        if card.get("level_verified") is False and certified:
            # The learner picked this level; a test confirmed only `certified`.
            # Saying "your level is B2" here would state a pick as a result.
            level = (
                f"{level} (chosen by the learner, not yet confirmed by a test; "
                f"certified level {certified})"
            )
        lines.append(
            f"CEFR level: {level} (overall score {card.get('overall_score', 0)}/100)"
        )
        lines.append(
            f"XP: {card.get('total_xp', 0)} · app level {card.get('numeric_level', 1)} · "
            f"rank {card.get('rank') or 'bronze'} · streak {card.get('streak_days', 0)} days"
        )
        lines.append(
            f"Completed: {card.get('lessons_completed', 0)} lessons, "
            f"{card.get('exercises_completed', 0)} exercises"
        )
        skills = card.get("skills") or {}
        scored = [
            (name, data)
            for name, data in skills.items()
            if isinstance(data, dict) and name in _SKILL_LABELS
        ]
        if scored:
            scored.sort(key=lambda item: item[1].get("score", 0))
            rendered = ", ".join(
                f"{_SKILL_LABELS[name]} {data.get('score', 0)}" for name, data in scored
            )
            lines.append(f"Skill scores (weakest first): {rendered}")

    if "course" in intents or "progress" in intents:
        enrolled = card.get("enrolled_courses") or []
        if enrolled:
            rendered = "; ".join(
                f"{item['title']} ({item.get('level', '?')}, {item.get('progress', 0)}% done)"
                for item in enrolled[:5]
            )
            lines.append(f"Enrolled courses: {rendered}")
        else:
            lines.append("Enrolled courses: none yet")

    if "course" in intents:
        suggested = card.get("suggested_courses") or []
        if suggested:
            rendered = "; ".join(
                f"{item['title']} ({item.get('level', '?')})" for item in suggested
            )
            lines.append(f"Courses matching their level: {rendered}")

    if "recall" in intents:
        lines.append(
            "Earlier conversations: the only things on record are the memory notes and "
            "recent messages shown in this prompt; the learner has told you nothing else"
        )

    if not lines:
        return ""

    return (
        "--- Learner Facts (from the app database, authoritative) ---\n"
        + "\n".join(lines)
        + "\nUse these facts when the learner asks about themselves. State them "
        "plainly — never invent a fact that is not listed here, and if they ask "
        "for something not listed (such as their age), say the app does not "
        "have it rather than guessing.\n"
    )


_CEFR = ("A1", "A2", "B1", "B2", "C1", "C2")
_MIN_EXERCISES_FOR_WEAKEST = 3
_MIN_STREAK_TO_MENTION = 3


def card_level(card: dict[str, Any] | None) -> str | None:
    """The learner's CEFR band per the database, or None.

    The app sends a fixed "B1" with every message, so this is the only real
    source of the level on a chat turn.
    """
    for key in ("assessed_level", "cefr_level"):
        level = str((card or {}).get(key) or "").strip().upper()
        if level in _CEFR:
            return level
    return None


_VI_ONLY_CHARS = frozenset("ăâêôơưđĂÂÊÔƠƯĐ")
# "Văn" is left out on purpose: it is a common middle name, not a family name.
_VI_FAMILY_NAMES = frozenset(
    "nguyen tran le pham hoang huynh phan vu vo dang bui do ho ngo duong ly dinh truong lam mai trinh dao cao "
    "luong ta ha to chau quach thai kieu tu".split()
)


def _fold(token: str) -> str:
    plain = unicodedata.normalize("NFD", token.lower().replace("đ", "d"))
    return "".join(c for c in plain if not unicodedata.category(c).startswith("M"))


def _is_vietnamese_name(tokens: list[str], language: str) -> bool:
    return language == "vi" or any(c in _VI_ONLY_CHARS or 0x1EA0 <= ord(c) <= 0x1EF9 for t in tokens for c in t)


def _given_name(tokens: list[str], language: str) -> str:
    """Family name first means Vietnamese order (given name last); family name last means Western order."""
    if len(tokens) == 1:
        return tokens[0]
    if _fold(tokens[0]) in _VI_FAMILY_NAMES:
        return tokens[-1]
    if _fold(tokens[-1]) in _VI_FAMILY_NAMES:
        return tokens[0]
    return tokens[-1] if _is_vietnamese_name(tokens, language) else tokens[0]


def _preferred_name(card: dict[str, Any]) -> str | None:
    """The token to address the learner by."""
    name = unicodedata.normalize("NFC", str(card.get("display_name") or "").strip())
    if not name or "@" in name:
        return None
    tokens = name.split()
    language = str(card.get("native_language") or "").lower().split("-", 1)[0]
    chosen = _given_name(tokens, language)
    if not 1 < len(chosen) <= 30:
        return None
    for char in chosen:
        if char in {"-", "'", "’"}:
            continue
        category = unicodedata.category(char)
        if category.startswith("M"):
            continue
        if not category.startswith("L") or not _name_script_matches(char, language):
            return None
    return chosen


def _name_script_matches(char: str, language: str) -> bool:
    codepoint = ord(char)
    if "LATIN" in unicodedata.name(char, ""):
        return True
    if language == "ja":
        return 0x3040 <= codepoint <= 0x30FF or 0x3400 <= codepoint <= 0x9FFF
    if language == "ko":
        return 0xAC00 <= codepoint <= 0xD7AF or 0x3400 <= codepoint <= 0x9FFF
    if language == "zh":
        return 0x3400 <= codepoint <= 0x9FFF
    return False


def profile_defaults(card: dict[str, Any] | None) -> dict[str, str]:
    """Learner-profile keys the card can fill: level, goal, interest."""
    if not card:
        return {}
    found = {
        "level": card_level(card),
        "goal": str(card.get("goal") or "").strip(),
        "interest": str(card.get("interest") or "").strip(),
    }
    return {key: value for key, value in found.items() if value}


async def backend_profile(user_id: str | None) -> dict[str, str] | None:
    """Learner-profile keys from the backend's learner card, or None without a user or a card."""
    if not user_id:
        return None
    return profile_defaults(await get_learner_card(user_id)) or None


def render_profile_brief(card: dict[str, Any] | None, native_language_name: str) -> str:
    """Who this learner is, for every turn — small enough to always send.

    The intent-gated `render_card_facts` answers "what is my XP"; this is what
    lets an ordinary reply sound like it knows the person. Level, goal and
    interest travel separately (`profile_defaults`) so they are not said twice.
    """
    if not card:
        return ""
    lines: list[str] = []
    name = _preferred_name(card)
    if name:
        lines.append(
            f"Preferred name: {name} (address the learner as exactly \"{name}\", never by another part of their "
            "full name, unless they ask to be called something else)"
        )
    # Background only. The reply language is the request's native_language,
    # which the learner may point at the app language instead of this one;
    # labelling both "native language" left the model two answers to follow.
    if native_language_name:
        lines.append(f"Mother tongue: {native_language_name}")

    enrolled = card.get("enrolled_courses") or []
    if enrolled and isinstance(enrolled[0], dict) and enrolled[0].get("title"):
        current = enrolled[0]
        lines.append(
            f"Currently studying: {current['title']} ({current.get('progress', 0)}% done)"
        )

    skills = [
        (_SKILL_LABELS[skill], data)
        for skill, data in (card.get("skills") or {}).items()
        if skill in _SKILL_LABELS
        and isinstance(data, dict)
        and int(data.get("exercises") or 0) >= _MIN_EXERCISES_FOR_WEAKEST
    ]
    if skills:
        label, data = min(skills, key=lambda item: item[1].get("score", 0))
        lines.append(f"Weakest skill so far: {label}")

    streak = int(card.get("streak_days") or 0)
    if streak >= _MIN_STREAK_TO_MENTION:
        lines.append(f"Practice streak: {streak} days")

    completed = card.get("lessons_completed")
    # Absent or null is unknown, not zero; the prompt carries recent history,
    # so "not already" is what keeps this to once per conversation.
    if isinstance(completed, int) and not isinstance(completed, bool) and completed == 0:
        lines.append(
            "Has not completed any lesson yet: if you have not already suggested "
            "it in this conversation, end your reply with one short invitation to "
            "start their first lesson (Learn tab, then Start). Do not repeat it."
        )

    if not lines:
        return ""
    return (
        "--- About this learner (from their account) ---\n"
        + "\n".join(lines)
        + "\nLet this shape your replies — pick examples they care about, use their "
        "first name now and then, build on what they are studying. Never recite it "
        "or say you looked it up.\n"
    )


def course_suggestions(card: dict[str, Any], intents: set[str]) -> list[dict[str, Any]]:
    """Real course rows to attach to the reply, so the UI renders cards the
    learner can tap instead of course names the model typed out."""
    if not card or "course" not in intents:
        return []
    suggested = card.get("suggested_courses") or []
    return [item for item in suggested if isinstance(item, dict) and item.get("course_id")]
