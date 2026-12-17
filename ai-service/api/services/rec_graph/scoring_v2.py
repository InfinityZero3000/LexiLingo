"""Pure ranking functions. Backend owns CEFR eligibility and mix quotas."""

from __future__ import annotations

import math
from typing import Any, Sequence

from api.services.rec_graph.scoring import CEFR_ORDER, recency_penalty

VOCAB_WEIGHTS = {
    "cefr_fit": 0.25,
    "mastery_gap": 0.25,
    "topic": 0.15,
    "goal_fit": 0.10,
    "skill_fit": 0.10,
    "similarity": 0.10,
    "novelty": 0.05,
}
COURSE_WEIGHTS = {
    "cefr_fit": 0.25,
    "mastery_gap": 0.15,
    "topic": 0.10,
    "goal_fit": 0.20,
    "skill_fit": 0.15,
    "similarity": 0.05,
    "progress_fit": 0.10,
}


def _unit(value: Any) -> float | None:
    """A measured zero counts in the denominator. Missing evidence does not."""
    if (
        isinstance(value, bool)
        or not isinstance(value, (float, int))
        or not math.isfinite(value)
    ):
        return None
    return min(1.0, max(0.0, value))


def _label(value: Any) -> str:
    return str(value or "").strip().casefold()


def cefr_fit(
    user_level: str | None, item_level: str | None, preference: float = 0
) -> float | None:
    user = CEFR_ORDER.get(_label(user_level).upper())
    item = CEFR_ORDER.get(_label(item_level).upper())
    if user is None or item is None:
        return None
    delta = item - user
    if abs(delta) == 1:
        return 0.75 + 0.1 * delta * min(1.0, max(-1.0, preference))
    return {0: 1.0, 2: 0.35}.get(abs(delta), 0.0)


def mastery_gap(concept_ids: Sequence[str], mastery: dict[str, float]) -> float | None:
    observed = [_unit(mastery.get(cid)) for cid in concept_ids]
    gaps = [1.0 - value for value in observed if value is not None]
    return sum(gaps) / len(gaps) if gaps else None


def is_due(item: dict[str, Any], profile: dict[str, Any]) -> bool:
    """Explicit queue membership takes precedence over older concept history."""
    flag = (item.get("payload") or {}).get("is_due")
    if isinstance(flag, bool):
        return flag
    return not set(item.get("concept_ids") or ()).isdisjoint(
        profile.get("due_concepts") or ()
    )


def _affinity(labels: set[str], values: dict[str, float]) -> float | None:
    if not labels or not values:
        return None
    return max((_unit(values.get(label)) or 0.0 for label in labels), default=0.0)


def score_candidate(
    candidate: dict[str, Any],
    profile: dict[str, Any],
    *,
    similarity: float | None = None,
) -> dict[str, Any]:
    """Use only available evidence. Due reviews are scheduled separately."""
    payload = candidate.get("payload") or {}
    labels = {
        _label(value)
        for value in [candidate.get("topic"), *(candidate.get("tags") or [])]
        if value
    }
    skill = _label(candidate.get("skill"))
    weights = VOCAB_WEIGHTS if candidate.get("item_type") == "vocab" else COURSE_WEIGHTS
    topic = _affinity(labels, profile.get("topic_affinity") or {})
    interests = profile.get("interests") or []
    if labels and interests:
        topic = max(topic or 0.0, float(not labels.isdisjoint(map(_label, interests))))

    gap = mastery_gap(candidate.get("concept_ids") or (), profile.get("mastery") or {})
    if gap is None and candidate.get("item_type") == "vocab":
        # The weakness map only includes observed problems. An absent topic
        # there is unknown, not evidence that the learner has mastered it.
        observed = profile.get("vocabulary_weakness") or {}
        gap = _affinity(labels.intersection(observed), observed)

    goal = _unit(payload.get("goal_fit"))
    if goal is None and profile.get("goal") and labels:
        goal = float(_label(profile["goal"]) in labels)
    weakness = _unit(payload.get("skill_fit"))
    if weakness is None and skill and profile.get("weak_skills"):
        weakness = float(skill in map(_label, profile["weak_skills"]))

    signals = {
        "cefr_fit": cefr_fit(
            profile.get("level"),
            candidate.get("level"),
            profile.get("difficulty_preference") or 0.0,
        ),
        "mastery_gap": gap,
        "topic": topic,
        "goal_fit": goal,
        "skill_fit": weakness,
        "similarity": _unit(similarity),
        # The backend labels unseen discovery items explicitly via is_due.
        "novelty": recency_penalty(candidate.get("seen_hours_ago"))
        if candidate.get("seen_hours_ago") is not None or payload.get("is_due") is False
        else None,
        "progress_fit": _unit(payload.get("progress_fit")),
    }
    active = {name: signals[name] for name in weights if signals[name] is not None}
    denominator = sum(weights[name] for name in active)
    score = (
        sum(weights[name] * value for name, value in active.items()) / denominator
        if denominator
        else 0.0
    )
    return {
        **candidate,
        "score": round(score, 6),
        "features": {
            **{name: round(value, 4) for name, value in active.items()},
            "due": float(is_due(candidate, profile)),
        },
    }
