"""Groq-powered insights for Ranking Agent job previews."""

from __future__ import annotations

import logging
from typing import Any, Optional

from api.services.trace_cag.llm_client import groq_chat

logger = logging.getLogger(__name__)

_VALID_JOB_TYPES = frozenset({"xp_event", "achievement_batch"})

# Hard limits to prevent huge prompts or oversized API payloads
_MAX_SLUGS_IN_PROMPT = 5     # max achievement slugs
_MAX_FIELD_STR_LEN = 120     # max chars for any single string field


def _trunc(value: object, max_len: int = _MAX_FIELD_STR_LEN) -> str:
    s = str(value)
    return s if len(s) <= max_len else s[:max_len] + "…"


def _build_prompt(job_type: str, artifact: dict[str, Any]) -> str:
    if job_type == "xp_event":
        count = artifact.get("target_user_count", 0)
        multiplier = artifact.get("multiplier", 1.0)
        hours = artifact.get("duration_hours", 0)
        delta = _trunc(artifact.get("estimated_total_xp_delta", ""))
        return (
            f"/no_think\n"
            f"You are a gamification analyst for LexiLingo.\n"
            f"An XP boost event preview: {count} users targeted, {multiplier}× multiplier for {hours}h, "
            f"estimated XP delta={delta}.\n"
            f"Write a 2-sentence admin insight: assess the expected engagement impact and flag any risk "
            f"(e.g. event too short, too few users). Be concise."
        )

    if job_type == "achievement_batch":
        total_affected = artifact.get("total_users_affected", 0)
        total_xp = artifact.get("total_xp_to_award", 0)
        achievements = artifact.get("achievements", [])
        slugs = ", ".join(
            _trunc(a.get("slug", ""), 40)
            for a in achievements[:_MAX_SLUGS_IN_PROMPT]
        )
        return (
            f"/no_think\n"
            f"You are a gamification analyst for LexiLingo.\n"
            f"An achievement batch preview: {total_affected} users will receive achievements "
            f"({slugs}), total XP to award={total_xp}.\n"
            f"Write a 2-sentence admin insight: comment on whether the batch size looks healthy "
            f"and what retention effect this might have. Be concise."
        )

    # Should never reach here because job_type is validated before calling
    raise ValueError(f"Unknown job_type: {job_type!r}")


async def get_ranking_insights(job_type: str, artifact: dict[str, Any]) -> Optional[str]:
    """A short insight for a ranking agent preview, or None when Groq has nothing to give."""
    if job_type not in _VALID_JOB_TYPES:
        logger.warning("ranking_agent_insights: unknown job_type=%r, skipping", job_type)
        return None
    return await groq_chat(
        [{"role": "user", "content": _build_prompt(job_type, artifact)}],
        max_tokens=200,
        temperature=0.3,
        timeout=20.0,
    )
