"""
PCC Risk-Aware Cache Gate — risk scoring, bucket management, and cache_gate_node.

Implements the RAPID cache algorithm (paper §4.1):
  L0  — exact cache key match with risk score
  L1  — graph-bucket near-hit with SCAR-L1 certificate
  write — structured CacheEntry with PCC-stable promotion

Public node entry-point:
  cache_gate_node  — ternary decision: reuse / patch / full
  _write_cache_entry — write a CacheEntry to in-process + Redis caches
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any, Dict, Mapping, Sequence

from api.core.config import settings
from api.services.trace_cag.cache_certificates import (
    _TAU_PATCH,
    _TAU_REUSE,
    _build_admissibility_certificate,
    _build_l1_candidate_signature,
    _build_l1_request_signature,
    _certificate_from_entry,
    _patch_allowed,
    _patch_postconditions_hold,
    _patch_response,
)
from api.services.trace_cag.cache_keys import (
    _benchmark_cache_scope,
    _build_cache_key,
    _build_graph_bucket,
    _build_l1_bucket_aliases,
    _context_digest,
    _extract_lightweight_graph_concepts,
    _infer_intent_pre_diagnosis,
    _profile_epoch,
    _session_recap,
    _user_cache_scope,
)
from api.services.trace_cag.cache_store import (
    _bucket_version_valid,
    _get_bucket_candidate_keys,
    _get_cache_entry,
    _invalidate_bucket,
)
from api.services.trace_cag.invalidation import (
    observe_dependency_tokens,
    recheck_dependency_snapshot,
)
from api.services.trace_cag.l1_state_cache import (
    decide_l1_reuse,
)
from api.services.trace_cag.state import (
    CacheEntry,
    CacheFingerprint,
    TraceCAGState,
)
from api.services.trace_cag.struggling import struggling_concept

logger = logging.getLogger(__name__)


def _cache_hit_payload(
    entry: CacheEntry,
    *,
    response: str,
    decision: str,
    layer: str,
    bucket: str,
    risk: float,
    fingerprint: CacheFingerprint,
) -> Dict[str, Any]:
    seeds = entry.get("kg_seed_concepts") or []
    native_hint = entry.get("native_hint") or ""
    return {
        "cache_hit": True,
        "cache_decision": decision,
        "cache_layer": layer,
        "cache_bucket": bucket,
        "reuse_risk": risk,
        "cache_fingerprint": fingerprint,
        "tutor_response": response,
        "retrieval_trace": entry.get("retrieval_trace", []),
        "strategy": (entry.get("execution_plan") or {}).get("strategy", "feedback"),
        "diagnosis_errors": entry.get("diagnosis_errors", []),
        "diagnosis_root_causes": entry.get("diagnosis_root_causes", []),
        # An old entry has none, and an empty list would erase the seeds topic chat passed in.
        **({"kg_seed_concepts": seeds} if seeds else {}),
        **({"native_hint": native_hint} if native_hint else {}),
        "grammar_score": entry.get("grammar_score", 0.0),
        "fluency_score": entry.get("fluency_score", 0.0),
        "vocabulary_level": entry.get("vocabulary_level", "B1"),
        "action_plan": entry.get("action_plan", []),
        "overall_score": entry.get("overall_score", 0.8),
        "path": "fast",
        "ttft_ms": 1,
        "tokens_saved": 650 + len(response) // 4,
        "models_used": [f"rapid_{decision}_{layer.lower()}"],
    }


# ============================================================
# IN-PROCESS CACHE (Structured CacheEntry, fallback when Redis unavailable)
# ============================================================


async def _concept_hint_unchanged(
    state: Mapping[str, Any], entry: Mapping[str, Any], reads: Dict[tuple, Any]
) -> bool:
    """A correction may name a persistent weakness; reuse it only while that is still true. Fails closed."""
    roots = tuple(str(item) for item in (entry.get("diagnosis_root_causes") or []) if item)
    recorded = str(entry.get("struggling_concept") or "")
    if not roots or not state.get("user_id") or state.get("benchmark_metadata"):
        return True
    if settings.LEARNER_STATE_MODE == "off":
        return not recorded  # the prompt no longer carries a weakness hint
    if roots not in reads:
        try:
            from api.clients.learner_state_client import read_learner_state

            result = await read_learner_state(str(state["user_id"]), list(roots))
            reads[roots] = None if result.degraded else (result.states, result.chat_errors)
        except Exception as exc:
            logger.warning("[cache_gate_node] concept state unavailable, not reusing a correction: %s", type(exc).__name__)
            reads[roots] = None
    read = reads[roots]
    if read is None:
        return False
    states, chat_errors = read
    return struggling_concept(states, chat_errors, list(roots), datetime.now(timezone.utc)) == recorded


# ============================================================
# NODE 1.5: CACHE GATE (Response Cache Check)
# ============================================================

_TOKEN_KINDS = frozenset({"learner", "kg", "policy", "evidence", "source"})
_TOKEN_UNAVAILABLE = "dependency_token_unavailable:"


def _count_hit_lost_to_missing_tokens(layer: str, reasons: Sequence[str]) -> None:
    """A servable entry refused only because this process never saw a token (e.g. after a restart)."""
    if not reasons or not all(r.startswith(_TOKEN_UNAVAILABLE) for r in reasons):
        return
    kind = reasons[0][len(_TOKEN_UNAVAILABLE):].split(":", 1)[0]
    kind = kind if kind in _TOKEN_KINDS else "other"
    try:
        from api.services.telemetry import get_telemetry

        get_telemetry().increment_counter(f"tracecag_cache_token_unavailable_{layer}_{kind}_total")
    except Exception:
        pass


def _gate_bypass(state: TraceCAGState, reason: str, **meta: Any) -> Dict[str, Any]:
    """An early exit from the gate: serve nothing, and say why in `cache_bypass`."""
    logger.info("[cache_gate_node] cache bypass reason=%s session=%s", reason, state.get("session_id"))
    return {
        "cache_hit": False,
        "cache_decision": "full",
        "reuse_risk": 1.0,
        "path": "slow",
        "cache_bypass": reason,
        "cache_gate_meta": {"pcc_passed": False, "reasons": [reason], "risk": 1.0, **meta},
    }


async def cache_gate_node(state: TraceCAGState) -> Dict[str, Any]:
    """
    RAPID Risk-Aware Cache Gate (paper Alg. 1).

    Ternary decision:
      reuse  — ρ ≤ τ₀ and PCC-valid   → return cached response directly
      patch  — ρ ≤ τ₁ and PCC-patchable → delta-patch cached response
      full   — otherwise                → run full pipeline

    Cache key = MD5(normalized_input || level [|| benchmark_mode])
    Structured entry stores ⟨F, P_c, R, B, σ, t_c⟩
    """
    from api.services.trace_cag.benchmark.adaptive import _choose_adaptive_profile
    from api.services.trace_cag.benchmark.quality import (
        _cache_entry_quality_ok_for_benchmark,
    )

    logger.info("[cache_gate_node] RAPID risk-aware cache check...")
    routing_started = time.perf_counter()

    cache_policy = state.get("cache_policy", "on")
    if cache_policy != "on":
        return _gate_bypass(
            state, "cache_disabled", routing_latency_ms=(time.perf_counter() - routing_started) * 1000.0
        )

    user_input = state.get("user_input", "")
    learner_profile = state.get("learner_profile", {})
    level = learner_profile.get("level", "B1")
    conversation_history = state.get("conversation_history", [])
    intent_hint = _infer_intent_pre_diagnosis(user_input)
    benchmark_task = state.get("benchmark_task") or ""
    profile_epoch = _profile_epoch(learner_profile)
    if (
        settings.LEARNER_STATE_MODE != "off"
        and state.get("user_id")
        and not learner_profile.get("_learner_state_available")
    ):
        # The cache is off for every user while learner-state is down, so each turn becomes an
        # LLM call. Count it: this is the line that shows up as Groq spend.
        try:
            from api.services.telemetry import get_telemetry

            get_telemetry().increment_counter("tracecag_cache_bypass_learner_epoch_total")
        except Exception:
            pass
        return _gate_bypass(state, "learner_epoch_unavailable")
    user_scope = _user_cache_scope(state)
    if state.get("user_id") and user_scope is None:
        return _gate_bypass(state, "user_cache_scope_unavailable")
    if not user_scope:
        # Every artifact belongs to one learner; an anonymous L0 key is global and ignores conversation history.
        try:
            from api.services.telemetry import get_telemetry

            get_telemetry().increment_counter("tracecag_cache_bypass_no_user_scope_total")
        except Exception:
            pass
        return _gate_bypass(state, "no_user_cache_scope")
    bucket = _build_graph_bucket(
        user_input, level, intent_hint, profile_epoch, conversation_history, user_scope=user_scope,
    )
    l1_buckets = _build_l1_bucket_aliases(
        user_input, level, intent_hint, profile_epoch, conversation_history, user_scope=user_scope,
    )

    native_language = learner_profile.get("native_language", "Vietnamese")
    fingerprint = CacheFingerprint(
        query_norm=user_input.strip().lower(),
        intent=intent_hint,
        level=level,
        native_language=native_language,
        root_concepts=_extract_lightweight_graph_concepts(user_input),
        session_turn=len(conversation_history),
    )

    benchmark_metadata = state.get("benchmark_metadata") or {}
    state_hints = benchmark_metadata.get("_tracecag_state") or {}
    request_certificate = _build_admissibility_certificate(
        state=state,
        fingerprint=fingerprint,
        profile_epoch=profile_epoch,
        state_hints=state_hints,
        now=time.time(),
        user_scope=user_scope,
    )
    observe_dependency_tokens(request_certificate.get("dependencies") or [])
    benchmark_mode = str(benchmark_metadata.get("_benchmark_mode") or "").strip().lower()
    controller = benchmark_metadata.get("_tracecag_controller") or {}
    enable_l0 = bool(controller.get("enable_l0", True))
    l1_mode = "on" if benchmark_metadata else settings.TRACECAG_L1_MODE
    enable_l1 = bool(controller.get("enable_l1", True)) and l1_mode != "off"
    require_certificate = bool(controller.get("require_certificate", True))
    enable_patch = bool(controller.get("enable_patch", True))
    enable_recheck = bool(controller.get("enable_recheck", True))
    adaptive_choice = _choose_adaptive_profile(
        state=state,
        user_input=user_input,
        benchmark_task=benchmark_task,
        benchmark_mode=benchmark_mode,
        benchmark_metadata=benchmark_metadata,
    )
    tau_reuse = float(adaptive_choice.get("tau_reuse", _TAU_REUSE))
    tau_patch = float(adaptive_choice.get("tau_patch", _TAU_PATCH))

    adaptive_payload = {
        "adaptive_profile": adaptive_choice.get("profile"),
        "adaptive_features": adaptive_choice.get("features", {}),
        "adaptive_controller": {
            **(adaptive_choice.get("controller") or {}),
            "explore": bool(adaptive_choice.get("explore", False)),
            "objective_map": adaptive_choice.get("objective_map", {}),
            "tau_reuse": tau_reuse,
            "tau_patch": tau_patch,
            "support_floor": adaptive_choice.get("support_floor"),
            "evidence_budget_delta": adaptive_choice.get("evidence_budget_delta"),
        },
    }

    def _with_adaptive(payload: Dict[str, Any]) -> Dict[str, Any]:
        if not adaptive_choice:
            return payload
        merged = dict(payload)
        merged.update(adaptive_payload)
        return merged

    def _with_gate_meta(
        payload: Dict[str, Any],
        *,
        pcc_passed: bool,
        reasons: Sequence[str],
        risk: float,
    ) -> Dict[str, Any]:
        merged = dict(payload)
        merged["cache_gate_meta"] = {
            "pcc_passed": pcc_passed,
            "reasons": list(reasons),
            "risk": float(risk),
            "tau_reuse": tau_reuse,
            "tau_patch": tau_patch,
            "routing_latency_ms": (time.perf_counter() - routing_started) * 1000.0,
            "request_state": dict(state_hints),
            "admissibility_certificate": dict(request_certificate),
        }
        try:
            from api.services.telemetry import get_telemetry

            decision = str(merged.get("cache_decision") or "full")
            telemetry = get_telemetry()
            telemetry.increment_counter("tracecag_personalized_cache_decision_total")
            telemetry.record_metric(
                "tracecag_personalized_cache_decision",
                1,
                unit="count",
                tags={"decision": decision},
            )
        except Exception:
            pass
        return _with_adaptive(merged)

    normalized = user_input.strip().lower()
    cache_key = _build_cache_key(
        user_scope, user_input, level, _benchmark_cache_scope(state),
        _context_digest(conversation_history, _session_recap(state)),
    )
    l1_request = _build_l1_request_signature(
        # The user-scope HMAC belongs in cache keys/buckets only.  Feeding it
        # to semantic extractors creates a synthetic entity and makes an
        # identical personalized request diverge from its stored certificate.
        user_input=user_input,
        normalized=normalized,
        fingerprint=fingerprint,
        level=level,
        intent_hint=intent_hint,
        profile_epoch=profile_epoch,
        conversation_history=conversation_history,
        state_hints=state_hints,
        user_scope=user_scope,
        session_recap=_session_recap(state),
    )
    best_rejection: tuple[float, tuple[str, ...]] | None = None
    concept_reads: Dict[tuple, Any] = {}

    # --- Try in-process cache ---
    # Wall-clock (see _write_cache_entry): must compare against created_at
    # values that may have been written by a different process/host via Redis.
    now = time.time()
    entry = await _get_cache_entry(cache_key, level, now) if enable_l0 else None
    if entry:
        if not _cache_entry_quality_ok_for_benchmark(entry, benchmark_task):
            logger.info(f"[cache_gate_node] L0 skip low-quality benchmark cache key={cache_key[:8]}")
            entry = None
    if entry:
        l0_candidate = _build_l1_candidate_signature(
            cache_key=cache_key,
            entry=entry,
            current_level=level,
            current_profile=learner_profile,
        )
        l0_certificate = decide_l1_reuse(
            l1_request,
            l0_candidate,
            now=now,
            tau_reuse=tau_reuse,
            tau_patch=tau_patch,
        )
        rho = l0_certificate.risk
        l0_safe = l0_certificate.safe_to_reuse
        l0_reasons = l0_certificate.reasons
        if not require_certificate:
            l0_safe = True
            l0_reasons = ("certificate_disabled_ablation",)
        if not l0_safe:
            best_rejection = (l0_certificate.risk, l0_certificate.reasons)

        logger.info(f"[cache_gate_node] L0 HIT key={cache_key[:8]} ρ={rho:.3f} safe={l0_safe}")

        snapshot_ok, snapshot_reasons = (True, ())
        if enable_recheck:
            snapshot_ok, snapshot_reasons = recheck_dependency_snapshot(
                _certificate_from_entry(entry).get("dependencies") or []
            )
        servable = l0_safe and (
            rho <= tau_reuse or (enable_patch and rho <= tau_patch and _patch_allowed(entry, fingerprint))
        )
        if not snapshot_ok:
            if servable:
                _count_hit_lost_to_missing_tokens("l0", snapshot_reasons)
            servable = l0_safe = False
            l0_reasons = tuple(l0_reasons) + snapshot_reasons
            best_rejection = (1.0, l0_reasons)
        # Checked only for an entry the gate would serve: it costs a learner-state read.
        if servable and not await _concept_hint_unchanged(state, entry, concept_reads):
            l0_safe = False
            l0_reasons = tuple(l0_reasons) + ("learner_concept_state_changed",)
            best_rejection = (1.0, l0_reasons)

        if l0_safe and rho <= tau_reuse:
            _resp_text = entry.get("response", "")
            return _with_gate_meta(_cache_hit_payload(entry, response=_resp_text, decision="reuse", layer="L0", bucket=bucket, risk=rho, fingerprint=fingerprint), pcc_passed=True, reasons=l0_reasons, risk=rho)
        elif enable_patch and l0_safe and rho <= tau_patch and _patch_allowed(entry, fingerprint):
            patched = _patch_response(entry, fingerprint)
            if _patch_postconditions_hold(entry, patched):
                return _with_gate_meta(_cache_hit_payload(entry, response=patched, decision="patch", layer="L0", bucket=bucket, risk=rho, fingerprint=fingerprint), pcc_passed=True, reasons=l0_reasons, risk=rho)
            best_rejection = (1.0, ("patch_postcondition_failed",))

    # --- Try graph-bucket near-hit lookup (L1) ---
    valid_l1_buckets: list[str] = []
    if not enable_l1:
        l1_buckets = []
    for candidate_bucket in l1_buckets:
        if _bucket_version_valid(candidate_bucket, current_profile_epoch=profile_epoch):
            valid_l1_buckets.append(candidate_bucket)
            continue
        _invalidate_bucket(candidate_bucket)
        logger.info(
            f"[cache_gate_node] L1 bucket stale/invalid -> invalidated "
            f"(bucket={candidate_bucket[:8]})"
        )

    candidate_keys: list[str] = []
    seen_candidate_keys: set[str] = set()
    for candidate_bucket in valid_l1_buckets:
        for item in await _get_bucket_candidate_keys(candidate_bucket):
            if item == cache_key or item in seen_candidate_keys:
                continue
            seen_candidate_keys.add(item)
            candidate_keys.append(item)

    best_candidate: tuple[str, CacheEntry, float, float, str] | None = None

    candidate_entries = await asyncio.gather(
        *[_get_cache_entry(k, level, now) for k in candidate_keys],
        return_exceptions=True,
    )
    for candidate_key, candidate_entry in zip(candidate_keys, candidate_entries):
        if not isinstance(candidate_entry, dict) or not candidate_entry:
            continue
        if not _cache_entry_quality_ok_for_benchmark(candidate_entry, benchmark_task):
            continue
        l1_candidate = _build_l1_candidate_signature(
            cache_key=candidate_key,
            entry=candidate_entry,
            current_level=level,
            current_profile=learner_profile,
        )
        decision = decide_l1_reuse(
            l1_request,
            l1_candidate,
            now=now,
            tau_reuse=tau_reuse,
            tau_patch=tau_patch,
        )
        if not require_certificate and decision.decision == "full":
            ablation_decision = "reuse" if decision.risk <= tau_reuse else "patch"
            if decision.risk <= tau_patch:
                decision = replace(
                    decision,
                    decision=ablation_decision,
                    safe_to_reuse=True,
                    reasons=("certificate_disabled_ablation",),
                )
        if not enable_patch and decision.decision == "patch":
            continue
        if decision.decision == "full":
            if best_rejection is None or decision.risk < best_rejection[0]:
                best_rejection = (decision.risk, decision.reasons)
            logger.debug(
                f"[cache_gate_node] L1 reject key={candidate_key[:8]} "
                f"reasons={','.join(decision.reasons)}"
            )
            continue
        if decision.decision == "patch" and not _patch_allowed(candidate_entry, fingerprint):
            best_rejection = (decision.risk, ("patch_slots_not_declared",))
            continue
        if best_candidate is None or decision.rank_score > best_candidate[2]:
            best_candidate = (
                candidate_key,
                candidate_entry,
                decision.rank_score,
                decision.risk,
                decision.decision,
            )

    if best_candidate is not None:
        _, entry, _, rho, l1_decision = best_candidate
        snapshot_ok, snapshot_reasons = (True, ())
        if enable_recheck:
            snapshot_ok, snapshot_reasons = recheck_dependency_snapshot(
                _certificate_from_entry(entry).get("dependencies") or []
            )
        if not snapshot_ok:
            _count_hit_lost_to_missing_tokens("l1_shadow" if l1_mode == "shadow" else "l1", snapshot_reasons)
            best_rejection = (1.0, snapshot_reasons)
            best_candidate = None
    if best_candidate is not None and not await _concept_hint_unchanged(state, best_candidate[1], concept_reads):
        best_rejection = (1.0, ("learner_concept_state_changed",))
        best_candidate = None

    shadow_response = ""
    if best_candidate is not None and l1_mode == "shadow":
        _, entry, _, _, l1_decision = best_candidate
        would_serve = entry.get("response", "") if l1_decision == "reuse" else _patch_response(entry, fingerprint)
        if l1_decision == "reuse" or _patch_postconditions_hold(entry, would_serve):
            shadow_response = would_serve
        best_candidate = None

    if best_candidate is not None:
        _, entry, _, rho, l1_decision = best_candidate
        logger.info(f"[cache_gate_node] L1 HIT bucket={bucket[:8]} decision={l1_decision} ρ={rho:.3f}")
        if l1_decision == "reuse":
            _resp_text = entry.get("response", "")
            return _with_gate_meta(_cache_hit_payload(entry, response=_resp_text, decision="reuse", layer="L1", bucket=bucket, risk=rho, fingerprint=fingerprint), pcc_passed=True, reasons=("state_compatible_near_hit",), risk=rho)
        patched = _patch_response(entry, fingerprint)
        if not _patch_postconditions_hold(entry, patched):
            best_rejection = (1.0, ("patch_postcondition_failed",))
        else:
            return _with_gate_meta(_cache_hit_payload(entry, response=patched, decision="patch", layer="L1", bucket=bucket, risk=rho, fingerprint=fingerprint), pcc_passed=True, reasons=("state_compatible_near_hit",), risk=rho)

    logger.info(f"[cache_gate_node] Cache MISS for key {cache_key[:8]}...")
    rejection_risk, rejection_reasons = best_rejection or (1.0, ("no_compatible_candidate",))
    return _with_gate_meta({
        "cache_hit": False,
        "cache_decision": "full",
        "cache_layer": "none",
        "cache_bucket": bucket,
        "reuse_risk": 1.0,
        "cache_fingerprint": fingerprint,
        "l1_shadow_response": shadow_response,
        "path": "slow",
    }, pcc_passed=False, reasons=rejection_reasons, risk=rejection_risk)
