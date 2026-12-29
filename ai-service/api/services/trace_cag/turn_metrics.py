"""One small Mongo row per real chat turn, so prod latency and retrieval can be measured without reading text."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from typing import Any
from api.clients.learner_state_client import degraded_reason_code
from api.services.production_telemetry import context_fields, health

from api.services.trace_cag.state import DIAGNOSIS_INTENTS
from api.services.trace_cag.struggling import struggling_concept

logger = logging.getLogger(__name__)

COLLECTION = "tracecag_turn_metrics"
RETENTION_SECONDS = 90 * 24 * 3600

_index_ready = False
_pending: set[asyncio.Task[None]] = set()


def _closed_intent(value: Any) -> str | None:
    return value if isinstance(value, str) and (value in DIAGNOSIS_INTENTS or value == "unknown") else None


def build_turn_metrics(state: dict[str, Any]) -> dict[str, Any] | None:
    """Numbers and flags only; None for benchmark runs so they never pollute prod stats."""
    if state.get("benchmark_task") or state.get("benchmark_context"):
        return None
    card = state.get("card_lookup") or {}
    concept_states = state.get("learner_concept_states") or {}
    chat_errors = state.get("learner_chat_errors") or {}
    readiness = state.get("prerequisite_readiness") or {}
    return {
        "ts": datetime.now(UTC),
        "schema_version": 2,
        "event_type": "chat_turn",
        **context_fields(),
        "outcome": state.get("outcome") or ("error" if state.get("error") else "success"),
        "session_id": state.get("session_id"),
        "input_type": state.get("input_type"),
        "path": state.get("path"),
        "cache_hit": state.get("cache_hit") if isinstance(state.get("cache_hit"), bool) else None,
        "cache_layer": state.get("cache_layer"),
        "cache_bypass": state.get("cache_bypass"),
        "l1_shadow_f1": state.get("l1_shadow_f1"),
        "latency_ms": state.get("latency_ms"),
        "ttft_ms": state.get("ttft_ms"),
        "first_chunk_ms": state.get("first_chunk_ms"),
        "pre_handler_ms": state.get("pre_handler_ms"),
        "learner_state_ms": state.get("learner_state_latency_ms"),
        "learner_state_degraded": state.get("learner_state_degraded") if isinstance(state.get("learner_state_degraded"), bool) else None,
        "learner_state_reason": degraded_reason_code(state.get("learner_state_reason")),
        "learner_state_late_reason": degraded_reason_code(state.get("learner_state_late_reason")),
        "learner_states_found": len(concept_states),
        "learner_states_late": int(state.get("learner_states_late") or 0),
        "struggling_hint": bool(
            struggling_concept(
                concept_states,
                chat_errors,
                state.get("diagnosis_root_causes") or [],
                datetime.now(UTC),
            )
        ),
        "chat_error_concepts": len(chat_errors),
        "overlay_reordered": bool(state.get("overlay_reordered")),
        "prereq_known": len(readiness),
        "prereq_min_readiness": round(min(readiness.values()), 3) if readiness else None,
        "prereq_reason": state.get("prereq_reason"),
        "prereq_ms": state.get("prereq_ms"),
        "reference_chars": len(str(state.get("retrieved_context") or "")),
        "retrieval_policy": state.get("retrieval_policy"),
        "generation_policy": state.get("generation_policy"),
        "seed_concepts": list(state.get("kg_seed_concepts") or [])[:5],
        "root_causes": list(state.get("diagnosis_root_causes") or [])[:3],
        "intent": _closed_intent(state.get("diagnosis_intent")),
        "card_key": card.get("key") or None,
        "card_concept_source": card.get("concept_source"),
        "card_question_sim": card.get("question_sim"),
        "card_reason": card.get("reason"),
        "card_servable": card.get("servable"),
        "card_map_top": card.get("map_top"),
        "card_map_sim": card.get("map_sim"),
        "card_map_margin": card.get("map_margin"),
        "card_map_vec_source": card.get("map_vec_source"),
        "card_map_flags": card.get("map_flags") or None,
        "card_map_reason": card.get("map_reason"),
        "card_lookup_ms": card.get("lookup_ms"),
        "card_hit": card.get("hit"),
        "card_any_status": card.get("would_hit_any_status"),
        "card_band": card.get("band"),
        "card_served": bool(card.get("served")),
        "kg_seed": len(state.get("kg_seed_concepts") or []),
        "kg_expanded": len(state.get("kg_expanded_nodes") or []),
        "retrieved": len(state.get("retrieval_trace") or []),
        "diagnosis_errors": len(state.get("diagnosis_errors") or []),
        "models": list(state.get("models_used") or []),
        "prompt_tokens": state.get("prompt_tokens"),
        "completion_tokens": state.get("completion_tokens"),
        "cached_tokens": state.get("cached_tokens"),
        "usage_source": state.get("usage_source"),
        "error": bool(state.get("error")),
    }


async def _write(doc: dict[str, Any]) -> None:
    global _index_ready
    try:
        from api.core.database import mongodb_manager

        async with asyncio.timeout(10):
            collection = mongodb_manager.db[COLLECTION]
            if not _index_ready:
                await collection.create_index("ts", expireAfterSeconds=RETENTION_SECONDS)
                _index_ready = True
            await collection.insert_one(doc)
        health["turn_written"] += 1
    except Exception as exc:
        health["turn_write_failed"] += 1
        logger.warning("turn metrics not recorded: %s", type(exc).__name__)


def record_turn_metrics(state: dict[str, Any]) -> None:
    """Fire and forget: a metrics failure must never cost the learner a reply."""
    doc = build_turn_metrics(state)
    if doc is None:
        return
    health["turn_attempted"] += 1
    if len(_pending) >= 256:
        health["turn_dropped"] += 1
        logger.warning("Turn measurement dropped: pending queue full")
        return
    try:
        task = asyncio.get_running_loop().create_task(_write(doc))
    except RuntimeError:
        health["turn_dropped"] += 1
        return
    _pending.add(task)
    task.add_done_callback(_pending.discard)


async def flush_turn_metrics(timeout: float = 5.0) -> None:
    if _pending:
        _, pending = await asyncio.wait(tuple(_pending), timeout=timeout)
        for task in pending:
            task.cancel()
        if pending:
            health["turn_dropped"] += len(pending)
            logger.warning("Turn measurements dropped on shutdown: %s", len(pending))
            await asyncio.gather(*pending, return_exceptions=True)
