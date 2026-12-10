"""Request-local merge and ranking of shared concepts with sparse learner state."""

from __future__ import annotations

from copy import deepcopy
from datetime import UTC, datetime
from math import isfinite
from typing import Any


def _clip(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
        if not isfinite(number):
            return default
        return max(0.0, min(1.0, number))
    except (TypeError, ValueError):
        return default


MIN_STABILITY_DAYS = 0.25
MAX_STABILITY_DAYS = 3650.0
FORGETTING_DECAY = -0.5
FORGETTING_FACTOR = 19 / 81


def forgetting_risk(elapsed_days: float, stability_days: float) -> float:
    """1 - R(t) on the FSRS power law backend-service schedules by (learner_state._retrievability)."""
    stability = max(MIN_STABILITY_DAYS, min(MAX_STABILITY_DAYS, stability_days))
    return _clip(1.0 - (1.0 + FORGETTING_FACTOR * max(0.0, elapsed_days) / stability) ** FORGETTING_DECAY)


def _as_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    return None


def _chat_error_signal(chat_error: dict | None, *, now: datetime, window_days: float) -> float:
    """Chat-diagnosed errors in the window: more of them and more recent weigh more."""
    if not isinstance(chat_error, dict):
        return 0.0
    last = _as_datetime(chat_error.get("last_error_at"))
    if last is None:
        return 0.0
    try:
        count = float(chat_error.get("count_14d"))
    except (TypeError, ValueError):
        return 0.0
    if not isfinite(count) or count <= 0 or window_days <= 0:
        return 0.0
    normalized_now = now if now.tzinfo is not None else now.replace(tzinfo=UTC)
    last = last if last.tzinfo is not None else last.replace(tzinfo=UTC)
    age = max(0.0, (normalized_now - last).total_seconds() / 86_400.0)
    return min(1.0, count / 3.0) * _clip(1.0 - age / window_days)


def recent_error_signal(
    state: dict | None,
    *,
    now: datetime,
    in_current_turn: bool,
    window_days: float = 14.0,
    chat_error: dict | None = None,
) -> float:
    """Return the current diagnosis signal or the larger of the practice error rate and the chat one."""
    if in_current_turn:
        return 1.0
    chat = _chat_error_signal(chat_error, now=now, window_days=window_days)
    return max(_practice_error_signal(state, now=now, window_days=window_days), chat)


def _practice_error_signal(state: dict | None, *, now: datetime, window_days: float) -> float:
    if not isinstance(state, dict):
        return 0.0
    last_seen = _as_datetime(state.get("last_interacted_at"))
    if last_seen is None:
        return 0.0
    try:
        attempts = float(state.get("attempt_count"))
        errors = float(state.get("error_count"))
        window = float(window_days)
        if not all(isfinite(value) for value in (attempts, errors, window)) or attempts <= 0 or window <= 0:
            return 0.0
    except (TypeError, ValueError, OverflowError):
        return 0.0
    normalized_now = now if now.tzinfo is not None else now.replace(tzinfo=UTC)
    normalized_last_seen = last_seen if last_seen.tzinfo is not None else last_seen.replace(tzinfo=UTC)
    elapsed = max(0.0, (normalized_now - normalized_last_seen).total_seconds() / 86_400.0)
    error_rate = min(attempts, max(0.0, errors)) / attempts
    return error_rate * _clip(1.0 - elapsed / window)


def prerequisite_readiness(
    prerequisites: dict[str, list[str]], learner_states: dict[str, dict[str, Any]]
) -> dict[str, float]:
    """Mean mastery of each concept's measured prerequisites; a concept with none measured is left out (1.0)."""
    readiness: dict[str, float] = {}
    for concept_id, sources in prerequisites.items():
        measured = [
            _clip(learner_states[source].get("mastery_probability"), -1.0)
            for source in sources
            if source in learner_states and learner_states[source].get("mastery_probability") is not None
        ]
        measured = [value for value in measured if value >= 0.0]
        if measured:
            readiness[concept_id] = sum(measured) / len(measured)
    return readiness


def rank_with_learner_overlay(
    candidates: list[dict[str, Any]],
    learner_states: dict[str, dict[str, Any]],
    *,
    now: datetime,
    top_k: int = 60,
    prior_mastery: float = 0.5,
) -> list[dict[str, Any]]:
    """Return a bounded ranked copy; shared candidate input is never mutated."""
    ranked: list[tuple[float, int, str, dict[str, Any]]] = []
    normalized_now = now if now.tzinfo is not None else now.replace(tzinfo=UTC)
    for original_index, candidate in enumerate(candidates[: max(0, top_k * 4)]):
        concept_id = str(candidate.get("concept_id") or candidate.get("id") or "")
        if not concept_id:
            continue
        state = learner_states.get(concept_id)
        mastery = _clip(
            state.get("mastery_probability") if state else prior_mastery,
            prior_mastery,
        )
        raw_stability = (state or {}).get("stability_days", 1.0)
        try:
            stability = float(raw_stability)
            if not isfinite(stability):
                stability = 1.0
        except (TypeError, ValueError):
            stability = 1.0
        last_seen = _as_datetime((state or {}).get("last_interacted_at"))
        elapsed_days = 0.0
        if last_seen is not None:
            normalized_last_seen = (
                last_seen if last_seen.tzinfo is not None else last_seen.replace(tzinfo=UTC)
            )
            elapsed_days = max(
                0.0, (normalized_now - normalized_last_seen).total_seconds() / 86_400.0
            )
        risk = forgetting_risk(elapsed_days, stability)
        relevance = _clip(candidate.get("relevance", candidate.get("score", 0.0)))
        recent_error = _clip(candidate.get("recent_error_signal", 0.0))
        prerequisite_readiness = _clip(candidate.get("prerequisite_readiness", 1.0), 1.0)
        score = (
            0.50 * relevance
            + 0.25 * (1.0 - mastery)
            + 0.15 * risk
            + 0.10 * recent_error
            - 0.20 * (1.0 - prerequisite_readiness)
        )
        enriched = deepcopy(candidate)
        enriched.update(
            learner_mastery=mastery,
            forgetting_risk=risk,
            learner_score=score,
            learner_state_source="persisted" if state else "prior",
        )
        ranked.append((score, original_index, concept_id, enriched))

    ranked.sort(key=lambda item: (-item[0], item[1], item[2]))
    return [item[3] for item in ranked[: max(0, top_k)]]
