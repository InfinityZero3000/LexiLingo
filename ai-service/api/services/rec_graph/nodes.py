"""RecGraph nodes. I/O and model calls live here; the maths lives in scoring."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
from typing import Any, Dict, List, Optional, TypedDict

from api.core.redis_client import get_redis
from api.services.model_gateway import get_model_gateway
from api.services.rec_graph import scoring, scoring_v2

logger = logging.getLogger(__name__)

CACHE_TTL_SECONDS = 300
_LEGACY_CACHE_TTL_SECONDS = 900
_MAX_CANDIDATES = 400
# The shared Redis client retries 10 times with backoff (~40s) before giving
# up. That is right for a chat turn and fatal here: a cache lookup must never
# cost more than the work it saves, so cap it and move on.
_CACHE_TIMEOUT_SECONDS = 0.25
# Leave time for two cache operations and HTTP within the backend's 4s budget.
_EMBED_TIMEOUT_SECONDS = 2.5
_SURFACE_TYPES = {
    "home": {"course", "lesson", "vocab", "video"},
    "course": {"course"},
    "practice": {"lesson"},
    "vocab": {"vocab"},
    "video": {"video"},
}


class RecState(TypedDict, total=False):
    user_id: str
    surface: str
    k: int
    profile: Dict[str, Any]
    candidates: List[Dict[str, Any]]
    cache_key: str
    cache_hit: bool
    embedding_degraded: bool
    scored: List[Dict[str, Any]]
    recommendations: List[Dict[str, Any]]
    latency_ms: int


def _v2(profile: dict) -> bool:
    return str(profile.get("strategy_version")) == "2"


def _eligible(state: RecState) -> list[dict]:
    candidates = state.get("candidates") or []
    profile = state.get("profile") or {}
    if not _v2(profile):
        return candidates[:_MAX_CANDIDATES]
    surface = state.get("surface", "home")
    allowed = _SURFACE_TYPES.get(surface, set())
    pool = {}
    for candidate in candidates:
        kind, uid = candidate.get("item_type"), candidate.get("item_id")
        if kind not in allowed or not uid:
            continue
        if surface == "vocab" and scoring_v2.is_due(candidate, profile):
            continue
        pool.setdefault((kind, uid), candidate)
        if len(pool) == _MAX_CANDIDATES:
            break
    return list(pool.values())


def build_cache_key(state: RecState) -> str:
    """Fingerprint every ranking input, including pool order (ties and due queue)."""
    inputs = {
        "user_id": state.get("user_id"),
        "surface": state.get("surface", "home"),
        "k": state.get("k", 10),
        "profile": state.get("profile") or {},
        "candidates": state.get("candidates") or [],
    }
    encoded = json.dumps(inputs, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return "rec:v2:" + hashlib.sha256(encoded.encode()).hexdigest()


def _valid_hit(items: Any, pool: list[dict], k: int) -> bool:
    if not isinstance(items, list) or not items or len(items) != min(len(pool), k):
        return False
    allowed = {(item["item_type"], item["item_id"]) for item in pool}
    for item in items:
        if not isinstance(item, dict):
            return False
        key = (item.get("item_type"), item.get("item_id"))
        score = item.get("score")
        if (
            key not in allowed
            or not isinstance(score, (float, int))
            or not math.isfinite(score)
        ):
            return False
        allowed.remove(key)
    return True


async def cache_gate_node(state: RecState) -> RecState:
    pool = _eligible(state)
    key = build_cache_key({**state, "candidates": pool})
    result: RecState = {"cache_key": key, "cache_hit": False, "candidates": pool}
    if not pool:
        return result
    try:
        cached = await asyncio.wait_for(_cache_get(key), timeout=_CACHE_TIMEOUT_SECONDS)
        if cached:
            items = json.loads(cached)
            if _valid_hit(items, pool, state.get("k", 10)):
                return {**result, "cache_hit": True, "recommendations": items}
    except Exception as exc:
        logger.warning("rec_graph cache read failed: %s", exc)
    return result


async def embed_node(state: RecState) -> RecState:
    """Attach a content-embedding similarity to every candidate.

    This is the cold-start path: it needs no interaction history at all, only
    the learner's stated level, weak skills and topic affinity.

    Embedding goes through ModelGateway's `minilm` rather than a local
    SentenceTransformer so this shares one loaded model with TraceCAG retrieval
    and stays inside the gateway's memory accounting and idle-unload.
    """
    candidates = state.get("candidates") or []
    if not candidates:
        return {"candidates": []}

    profile_text = _profile_text(state.get("profile") or {})
    item_texts = [_item_text(item) for item in candidates]

    try:
        gateway = get_model_gateway()
        # Call `similarity` directly, not the handler's own `invoke` — the
        # gateway already wraps the return in {"success", "data"}, so going
        # through invoke() nests the payload twice.
        result = await asyncio.wait_for(
            gateway.invoke(
                "minilm",
                "similarity",
                {"query": profile_text, "candidates": item_texts},
            ),
            timeout=_EMBED_TIMEOUT_SECONDS,
        )
        if not result.get("success"):
            raise RuntimeError("MiniLM failed")
        scores = {row["text"]: float(row["score"]) for row in result.get("data") or []}
        if not all(math.isfinite(scores[text]) for text in item_texts):
            raise ValueError("Non-finite similarity")
    except Exception as exc:
        logger.warning("rec_graph embedding unavailable: %s", type(exc).__name__)
        return {"candidates": candidates, "embedding_degraded": True}

    return {
        "candidates": [
            {**item, "similarity": max(0.0, min(1.0, scores[text]))}
            for item, text in zip(candidates, item_texts)
        ]
    }


async def score_node(state: RecState) -> RecState:
    profile = state.get("profile") or {}
    if _v2(profile):
        return {
            "scored": [
                scoring_v2.score_candidate(
                    item, profile, similarity=item.get("similarity")
                )
                for item in state.get("candidates") or []
            ]
        }
    weights = profile.get("weights") or None
    scored = [
        scoring.score_candidate(
            item,
            profile,
            weights=weights,
            similarity=item.get("similarity", 0.0),
            sequential=item.get("sequential", 0.0),
        )
        for item in state.get("candidates") or []
    ]
    return {"scored": scored}


async def rerank_node(state: RecState) -> RecState:
    scored = state.get("scored") or []
    k = int(state.get("k", 10))
    profile = state.get("profile") or {}
    v2 = _v2(profile)
    home = state.get("surface", "home") == "home"
    # The backend supplies overdue words in scheduler order. Reserve one slot
    # without letting a low CEFR fit hide a review that was deliberately saved.
    first_due = (
        next(
            (
                item
                for item in scored
                if item["item_type"] == "vocab" and item["features"]["due"]
            ),
            None,
        )
        if v2 and home
        else None
    )
    if first_due:
        others = [item for item in scored if item is not first_due]
        ranked = [first_due, *scoring.mmr_rerank(others, k - 1)]
    else:
        ranked = scoring.mmr_rerank(scored, k)
    if home or not v2:
        required = profile.get("required_types") or []
        ranked = scoring.enforce_type_quota(ranked, scored, required, preserve_order=v2)
    return {"recommendations": ranked}


async def explain_node(state: RecState) -> RecState:
    """Attach a reason (code + args for the client to localize, Vietnamese text as
    fallback) and persist the result.

    ponytail: templates, not an LLM call — the reason is a restatement of
    features we already computed, and an LLM here would add ~1s to every
    request. Swap in generate.py's client if the copy ever needs to vary.
    """
    profile = state.get("profile") or {}
    explained = []
    for item in state.get("recommendations") or []:
        code, args = _reason_parts(item, profile)
        explained.append(
            {
                **item,
                "reason": _reason_text(code, args, profile),
                "reason_code": code,
                "reason_args": args,
            }
        )

    key = state.get("cache_key")
    if key and explained and not state.get("embedding_degraded"):
        try:
            await asyncio.wait_for(
                _cache_set(
                    key,
                    json.dumps(explained),
                    CACHE_TTL_SECONDS if _v2(profile) else _LEGACY_CACHE_TTL_SECONDS,
                ),
                timeout=_CACHE_TIMEOUT_SECONDS,
            )
        except Exception as exc:
            logger.warning("rec_graph cache write failed: %s", exc)

    return {"recommendations": explained}


def _reason_parts(
    item: Dict[str, Any], profile: Dict[str, Any]
) -> tuple[str, Dict[str, str]]:
    features = item.get("features") or {}
    topic = item.get("topic")
    if features.get("due", 0) >= 0.5:
        return "due", {}
    if features.get("goal_fit", 0) >= 0.5 and profile.get("goal"):
        return "goal", {"goal": str(profile["goal"])}
    if features.get("skill_fit", 0) >= 0.5:
        weak = {str(value).casefold() for value in profile.get("weak_skills") or []}
        for skill in [item.get("skill"), *(item.get("tags") or [])]:
            if skill and (not weak or skill.casefold() in weak):
                return "skill", {"skill": skill}
    if features.get("progress_fit", 0) >= 0.5:
        return "progress", {}
    if features.get("topic", 0) >= 0.5:
        if _v2(profile):
            interests = {
                str(value).casefold() for value in profile.get("interests") or []
            }
            affinity = profile.get("topic_affinity") or {}
            for label in [topic, *(item.get("tags") or [])]:
                if label and (
                    label.casefold() in interests
                    or affinity.get(label.casefold(), 0) >= 0.5
                ):
                    return "topic", {"topic": label}
        elif topic:
            return "topic", {"topic": str(topic)}
    if features.get("mastery_gap", 0) >= 0.6:
        return "gap", {}
    if features.get("cefr_fit", 0) >= 1.0:
        return "level", {"level": str(profile.get("level", ""))}
    if features.get("similarity", 0) >= 0.4:
        return "similar", {}
    return "default", {}


_REASON_TEXT_VI = {
    "due": "Đã đến hạn ôn lại phần này",
    "goal": "Phù hợp với mục tiêu {goal}",
    "skill": "Giúp bạn luyện thêm kỹ năng {skill}",
    "progress": "Phù hợp với tiến độ học của bạn",
    "topic": "Bạn học nhiều về chủ đề {topic}",
    "gap": "Phần này bạn chưa nắm vững",
    "level": "Vừa sức với trình độ {level}",
    "similar": "Gần với nội dung bạn đang học",
    "default": "Gợi ý cho bạn",
}


def _reason_text(code: str, args: dict[str, str], profile: dict) -> str:
    if code == "topic" and _v2(profile):
        return "Phù hợp với sở thích của bạn về {topic}".format(**args)
    return _REASON_TEXT_VI[code].format(**args).strip()


def _reason_for(item: Dict[str, Any], profile: Dict[str, Any]) -> str:
    code, args = _reason_parts(item, profile)
    return _reason_text(code, args, profile)


async def _cache_get(key: str) -> Optional[str]:
    client = await get_redis()
    return await client.get(key)


async def _cache_set(key: str, value: str, ttl_seconds: int) -> None:
    client = await get_redis()
    await client.setex(key, ttl_seconds, value)


def _profile_text(profile: Dict[str, Any]) -> str:
    affinity = profile.get("topic_affinity") or {}
    top_topics = sorted(affinity, key=lambda key: (-affinity[key], key))[:5]
    if _v2(profile):
        top_topics = list(
            dict.fromkeys([*(profile.get("interests") or []), *top_topics])
        )[:8]
    weak = profile.get("weak_skills") or []
    goal = profile.get("goal") or ""
    return " ".join(
        filter(
            None,
            [
                f"CEFR level {profile.get('level', 'A1')}",
                "topics: " + ", ".join(top_topics) if top_topics else "",
                "needs practice in: " + ", ".join(weak) if weak else "",
                f"goal: {goal}" if goal else "",
            ],
        )
    )


def _item_text(item: Dict[str, Any]) -> str:
    return " ".join(
        filter(
            None,
            [
                item.get("title") or "",
                item.get("description") or "",
                item.get("topic") or "",
                " ".join(item.get("tags") or []),
                item.get("skill") or "",
                item.get("level") or "",
            ],
        )
    ).strip() or (item.get("item_id") or "")
