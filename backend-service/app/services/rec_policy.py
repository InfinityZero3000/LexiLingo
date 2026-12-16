"""Shared eligibility, rollout and allocation rules. Never delegate access decisions to AI."""

from __future__ import annotations

import hashlib
from uuid import UUID

from app.core.config import settings
from app.services.cefr_level_service import CEFR_LEVELS, level_index, normalise_level

VERSION = "2"
SURFACES = {"course": "course", "practice": "lesson", "vocab": "vocab", "video": "video"}


def enabled(user_id: UUID) -> bool:
    bucket = int.from_bytes(hashlib.sha256(user_id.bytes).digest()[:4], "big") % 100
    return bucket < settings.RECSYS_ROLLOUT_PERCENT


def working_level(assessed, selected) -> str:
    return normalise_level(assessed) or normalise_level(selected) or "A1"


def allowed_levels(profile: dict) -> tuple[str, ...]:
    i = level_index(profile["level"])
    return tuple(CEFR_LEVELS[n] for n in (i, i - 1, i + 1) if 0 <= n < len(CEFR_LEVELS))


def quotas(profile: dict, limit: int) -> dict[str, int]:
    """Largest remainders, with missing bands folded into the working level."""
    i = level_index(profile["level"])
    weights = {"easier": (6, 3, 1), "harder": (6, 1, 3)}.get(profile.get("adaptive"), (6, 2, 2))
    shares = {level: 0 for level in allowed_levels(profile)}
    for index, weight in zip((i, i - 1, i + 1), weights, strict=True):
        shares[CEFR_LEVELS[index if 0 <= index < len(CEFR_LEVELS) else i]] += weight
    result = {level: weight * limit // 10 for level, weight in shares.items()}
    priority = sorted(shares, key=lambda key: shares[key] * limit % 10, reverse=True)
    for level in priority[: limit - sum(result.values())]:
        result[level] += 1
    if profile.get("allow_stretch") and i + 2 < len(CEFR_LEVELS) and limit >= 10:
        count = min(limit // 10, result[CEFR_LEVELS[i + 1]])
        result[CEFR_LEVELS[i + 1]] -= count
        result[CEFR_LEVELS[i + 2]] = count
    return result


def select_words(ranked: list[dict], profile: dict, limit: int) -> list[dict]:
    remaining = quotas(profile, limit)
    selected = set()
    for index, item in enumerate(ranked):
        level = item["level"]
        if remaining.get(level, 0):
            selected.add(index)
            remaining[level] -= 1
    # A shortage may be filled only from the three regular bands.
    for level in allowed_levels(profile):
        for index, item in enumerate(ranked):
            if len(selected) == limit:
                break
            if item["level"] == level:
                selected.add(index)
    return [ranked[i] for i in sorted(selected)]


def difficulty_band(item: dict, profile: dict) -> str:
    if item.get("payload", {}).get("is_due"):
        return "review"
    delta = level_index(item.get("level")) - level_index(profile["level"])
    return "foundation" if delta < 0 else {0: "current", 1: "challenge"}.get(delta, "stretch")


_GOAL_TAGS = {
    "ielts": {"ielts"},
    "exam": {"test-prep", "ielts"},
    "test_prep": {"test-prep", "ielts"},
    "career": {"business", "professional", "workplace"},
    "work": {"workplace", "business"},
    "business": {"business", "professional"},
    "travel": {"travel", "conversation"},
    "communication": {"conversation", "speaking"},
    "academic": {"academic", "writing"},
}


def signals(profile: dict, tags: list[str], skill: str | None) -> dict:
    labels = set(tags)
    if skill:
        labels.add(skill)
    goal = profile.get("goal")
    result = {}
    if goal:
        result["goal_fit"] = float(bool(labels & _GOAL_TAGS.get(goal, {goal})))
    if profile.get("weak_skills"):
        result["skill_fit"] = float(bool(labels.intersection(profile["weak_skills"])))
    return result
