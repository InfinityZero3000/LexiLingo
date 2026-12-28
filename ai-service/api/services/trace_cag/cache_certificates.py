"""Cache fingerprints, admissibility certificates and L1 signatures, and patching a cached reply."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from collections import Counter
from dataclasses import asdict, replace
from typing import Any, Mapping, Sequence

from api.services.trace_cag.cache_keys import (
    _GRAPH_SCHEMA_VERSION,
    _answer_target_hint,
    _canonical_relation_hints,
    _context_digest,
    _extract_l1_entities,
    _extract_lightweight_graph_concepts,
    _infer_intent_pre_diagnosis,
    _profile_epoch,
    _session_recap,
)
from api.services.trace_cag.dependencies import (
    DependencyEvent,
    compile_dependency_trace,
    policy_version_token,
)
from api.services.trace_cag.env_helpers import _env_float
from api.services.trace_cag.l1_state_cache import (
    BASE_REQUIRED_DIMENSIONS,
    CERTIFICATE_SCHEMA_VERSION,
    L1Candidate,
    L1Request,
)
from api.services.trace_cag.state import (
    CacheAdmissibilityCertificate,
    CacheEntry,
    CacheFingerprint,
    TraceCAGState,
)

logger = logging.getLogger(__name__)

# Thresholds for ternary decision
_TAU_REUSE = _env_float("TRACECAG_PCC_TAU_REUSE", 0.25)  # τ₀: max risk for direct reuse


_TAU_PATCH = _env_float("TRACECAG_PCC_TAU_PATCH", 0.55)  # τ₁: max risk for delta patching


def _build_fingerprint(state: TraceCAGState) -> CacheFingerprint:
    """Build a cache fingerprint from current pipeline state.

    root_concepts MUST use the same extractor as the gate-side fingerprint in
    cache_gate_node (pre-diagnosis lightweight concepts); otherwise the stored
    and requested concept sets live in different vocabularies and ΔC in
    _compute_reuse_risk reads as max drift even for identical queries.
    """
    return CacheFingerprint(
        query_norm=state.get("user_input", "").strip().lower(),
        intent=_infer_intent_pre_diagnosis(state.get("user_input", "")),
        level=state.get("learner_profile", {}).get("level", "B1"),
        native_language=state.get("learner_profile", {}).get("native_language", "Vietnamese"),
        root_concepts=_extract_lightweight_graph_concepts(state.get("user_input", "")),
        session_turn=len(state.get("conversation_history", [])),
    )


def _build_admissibility_certificate(
    *,
    state: TraceCAGState,
    fingerprint: CacheFingerprint,
    profile_epoch: int,
    state_hints: Mapping[str, Any],
    now: float,
    user_scope: str,
) -> CacheAdmissibilityCertificate:
    """Build the reusable artifact contract checked before cache reuse."""
    dependency_trace = compile_dependency_trace(
        DependencyEvent(**event) for event in state.get("dependency_events", [])
    )
    retrieval_meta = state.get("retrieval_meta") or {}
    # Store concepts in the same signature space used by the request-side
    # verifier.  Mixing lightweight fingerprint tokens with the richer L1
    # signature made identical requests fail the concept-overlap hard gate.
    concepts = state_hints.get("concepts") or _l1_signature_concepts(
        state.get("user_input", ""), fingerprint
    )
    relation_path = state_hints.get("relation_path")
    if not relation_path:
        relation_hints = _canonical_relation_hints(state.get("user_input", ""))
        relation_path = next(iter(relation_hints), "")

    required_dimensions = set(BASE_REQUIRED_DIMENSIONS)
    # retrieval_meta stays out of this: the gate runs before retrieval, so a dimension it
    # supplied could never be met by a request and every entry would be missing_required.
    dependencies = {
        "evidence_hash": state_hints.get("evidence_hash"),
        "source_version": state_hints.get("source_version"),
        "freshness_class": state_hints.get("freshness_class"),
        "relation_path": relation_path,
        "native_language": fingerprint.get("native_language"),
    }
    required_dimensions.update(name for name, value in dependencies.items() if value not in (None, "", [], set()))

    return CacheAdmissibilityCertificate(
        schema_version=CERTIFICATE_SCHEMA_VERSION,
        required_dimensions=sorted(required_dimensions),
        query_norm=str(fingerprint.get("query_norm") or ""),
        intent=str(state_hints.get("intent") or fingerprint.get("intent") or ""),
        level=str(fingerprint.get("level") or ""),
        native_language=str(fingerprint.get("native_language") or ""),
        user_scope=user_scope,
        context_digest=_context_digest(state.get("conversation_history"), _session_recap(state)),
        profile_epoch=_hint_profile_epoch(state_hints, profile_epoch),
        policy_version=str(state_hints.get("policy_version") or policy_version_token()),
        kg_version=str(state_hints.get("kg_version") or f"kg_schema_v{_GRAPH_SCHEMA_VERSION}"),
        evidence_hash=str(state_hints.get("evidence_hash") or retrieval_meta.get("evidence_hash") or ""),
        source_version=str(state_hints.get("source_version") or retrieval_meta.get("source_version") or ""),
        freshness_class=str(state_hints.get("freshness_class") or retrieval_meta.get("freshness_class") or ""),
        answer_target=str(state_hints.get("answer_target") or _answer_target_hint(state.get("user_input", ""))),
        relation_path=str(relation_path or ""),
        concepts=[str(item) for item in concepts],
        graph_fingerprint=str(state_hints.get("graph_fingerprint") or retrieval_meta.get("graph_fingerprint") or ""),
        patchable_slots=[
            str(item)
            for item in (state_hints.get("patchable_slots") or (["wording"] if _wording_patchable(state) else []))
        ],
        dependencies=[asdict(event) for event in dependency_trace],
        created_at=now,
    )


def _certificate_from_entry(entry: CacheEntry) -> Mapping[str, Any]:
    cert = entry.get("admissibility_certificate") or {}
    if cert:
        return cert
    fp = entry.get("fingerprint") or {}
    execution_plan = entry.get("execution_plan") or {}
    state_hints = execution_plan.get("benchmark_state") or {}
    return {
        "schema_version": 1,
        "required_dimensions": [],
        "query_norm": fp.get("query_norm") or "",
        "intent": state_hints.get("intent") or fp.get("intent") or "",
        "level": fp.get("level") or "",
        "native_language": fp.get("native_language") or "",
        "profile_epoch": _hint_profile_epoch(state_hints, 0),
        "policy_version": state_hints.get("policy_version") or "",
        "kg_version": state_hints.get("kg_version") or "",
        "evidence_hash": state_hints.get("evidence_hash") or _evidence_dependency_hash(entry),
        "source_version": state_hints.get("source_version") or "",
        "freshness_class": state_hints.get("freshness_class") or "",
        "answer_target": state_hints.get("answer_target") or "",
        "relation_path": state_hints.get("relation_path") or "",
        "concepts": state_hints.get("concepts") or fp.get("root_concepts") or [],
    }


def _l1_signature_concepts(user_input: str, fingerprint: Mapping[str, Any]) -> set[str]:
    raw_concepts = {str(concept) for concept in (fingerprint.get("root_concepts") or [])}
    concepts = {concept for concept in raw_concepts if not concept.startswith("token:")}
    concepts.update(f"entity:{entity}" for entity in _extract_l1_entities(user_input))
    if not concepts:
        concepts.update(raw_concepts)
    return {str(concept) for concept in concepts if str(concept).strip()}


def _evidence_dependency_hash(entry: CacheEntry) -> str:
    parts: list[str] = []
    for item in entry.get("retrieval_trace") or []:
        if isinstance(item, dict):
            item_id = str(item.get("item_id") or "")
            title = str(item.get("title") or "")
            if item_id or title:
                parts.append(f"{item_id}:{title}")
    if not parts:
        for item in entry.get("evidence_bundle") or []:
            if isinstance(item, dict):
                content = str(item.get("content") or "")
                if content:
                    parts.append(content[:120])
    if not parts:
        return ""
    material = "|".join(sorted(parts))
    return hashlib.md5(material.encode()).hexdigest()


def _projection_hash(value: Any) -> str:
    """Hash a JSON projection deterministically for patch postconditions."""
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _factual_projection(response: str) -> str:
    """Hash the factual core while excluding the two declared patch slots."""
    core = re.sub(r"\n\n\(Also related:.*?\)\s*$", "", response, flags=re.DOTALL)
    core = re.sub(r"\([ABC][12]\)", "", core)
    return " ".join(core.split())


def _provenance_projection(retrieval_trace: Sequence[Mapping[str, Any]]) -> list[dict[str, str]]:
    return [
        {"item_id": str(item.get("item_id") or ""), "title": str(item.get("title") or "")}
        for item in retrieval_trace
    ]


def _build_l1_request_signature(
    *,
    user_input: str,
    normalized: str,
    fingerprint: CacheFingerprint,
    level: str,
    intent_hint: str,
    profile_epoch: int,
    conversation_history: list[dict[str, Any]],
    state_hints: Mapping[str, Any] | None = None,
    user_scope: str = "",
    session_recap: str = "",
) -> L1Request:
    hints = state_hints or {}
    # Certificates store one deterministic coarse relation path.  Compare the
    # request in the same representation; otherwise an identical query with
    # multiple lexical cues (e.g. author + time_order) rejects its own entry.
    primary_relation = _canonical_relation_hints(user_input)
    required_dimensions = set(BASE_REQUIRED_DIMENSIONS)
    required_dimensions.update(
        name for name, value in {
            "evidence_hash": hints.get("evidence_hash"),
            "source_version": hints.get("source_version"),
            "freshness_class": hints.get("freshness_class"),
            "relation_path": hints.get("relation_path") or primary_relation,
            "native_language": fingerprint.get("native_language"),
        }.items() if value not in (None, "", [], set())
    )
    request = L1Request(
        query_norm=normalized,
        intent=intent_hint,
        level=level,
        profile_epoch=profile_epoch,
        session_turn=len(conversation_history),
        concepts=_l1_signature_concepts(user_input, fingerprint),
        entities=_extract_l1_entities(user_input),
        answer_target=_answer_target_hint(user_input),
        relation_hints=primary_relation,
        evidence_hash="",
        policy_version=policy_version_token(),
        kg_version=f"kg_schema_v{_GRAPH_SCHEMA_VERSION}",
        source_version="",
        freshness_class="",
        native_language=str(fingerprint.get("native_language") or ""),
        user_scope=user_scope,
        context_digest=_context_digest(conversation_history, session_recap),
        schema_version=CERTIFICATE_SCHEMA_VERSION,
        required_dimensions=required_dimensions,
    )
    return replace(
        request,
        intent=str(hints.get("intent") or request.intent),
        profile_epoch=_hint_profile_epoch(hints, request.profile_epoch),
        concepts={str(item) for item in (hints.get("concepts") or request.concepts)},
        answer_target=str(hints.get("answer_target") or request.answer_target),
        relation_hints={str(item) for item in ([hints.get("relation_path")] if hints.get("relation_path") else request.relation_hints)},
        evidence_hash=str(hints.get("evidence_hash") or ""),
        policy_version=str(hints.get("policy_version") or request.policy_version),
        kg_version=str(hints.get("kg_version") or request.kg_version),
        source_version=str(hints.get("source_version") or request.source_version),
        freshness_class=str(hints.get("freshness_class") or request.freshness_class),
    )


def _hint_profile_epoch(hints: Mapping[str, Any], fallback: int) -> int:
    """Map an oracle profile-epoch hint (e.g. 'profile_v1') to a stable int."""
    raw = hints.get("profile_epoch")
    if raw is None or raw == "":
        return fallback
    if isinstance(raw, int):
        return raw
    return int(hashlib.md5(str(raw).encode()).hexdigest()[:8], 16)


def _build_l1_candidate_signature(
    *,
    cache_key: str,
    entry: CacheEntry,
    current_level: str,
    current_profile: Mapping[str, Any],
) -> L1Candidate:
    candidate_fp = entry.get("fingerprint") or {}
    certificate = _certificate_from_entry(entry)
    candidate_query = str(certificate.get("query_norm") or candidate_fp.get("query_norm") or "").strip().lower()
    candidate_profile = entry.get("profile_snapshot") or dict(current_profile)
    candidate_level = str(
        candidate_fp.get("level")
        or (candidate_profile if isinstance(candidate_profile, Mapping) else {}).get("level")
        or current_level
    )
    execution_plan = entry.get("execution_plan") or {}
    state_hints = execution_plan.get("benchmark_state") or {}
    candidate_intent = str(candidate_fp.get("intent") or execution_plan.get("intent") or "")

    candidate = L1Candidate(
        cache_key=cache_key,
        query_norm=candidate_query,
        intent=str(certificate.get("intent") or candidate_intent),
        level=str(certificate.get("level") or candidate_level),
        profile_epoch=int(certificate.get("profile_epoch") or _profile_epoch(candidate_profile if isinstance(candidate_profile, Mapping) else current_profile)),
        session_turn=int(candidate_fp.get("session_turn") or 0),
        concepts={str(item) for item in (certificate.get("concepts") or [])} or _l1_signature_concepts(candidate_query, candidate_fp),
        entities=_extract_l1_entities(candidate_query),
        answer_target=str(certificate.get("answer_target") or _answer_target_hint(candidate_query)),
        relation_hints={str(certificate.get("relation_path"))} if certificate.get("relation_path") else _canonical_relation_hints(candidate_query),
        evidence_hash=str(certificate.get("evidence_hash") or _evidence_dependency_hash(entry)),
        policy_version=str(certificate.get("policy_version") or ""),
        kg_version=str(certificate.get("kg_version") or ""),
        source_version=str(certificate.get("source_version") or ""),
        freshness_class=str(certificate.get("freshness_class") or ""),
        native_language=str(certificate.get("native_language") or candidate_fp.get("native_language") or ""),
        user_scope=str(certificate.get("user_scope") or ""),
        context_digest=str(certificate.get("context_digest") or ""),
        schema_version=int(certificate.get("schema_version") or 1),
        required_dimensions={str(item) for item in (certificate.get("required_dimensions") or [])},
        created_at=float(entry.get("created_at") or time.time()),
        ttl=int(entry.get("ttl") or 3600),
    )
    return replace(
        candidate,
        intent=str(state_hints.get("intent") or candidate.intent),
        profile_epoch=_hint_profile_epoch(state_hints, candidate.profile_epoch),
        concepts={str(item) for item in (state_hints.get("concepts") or candidate.concepts)},
        answer_target=str(state_hints.get("answer_target") or candidate.answer_target),
        relation_hints={str(item) for item in ([state_hints.get("relation_path")] if state_hints.get("relation_path") else candidate.relation_hints)},
        evidence_hash=str(state_hints.get("evidence_hash") or candidate.evidence_hash),
        policy_version=str(state_hints.get("policy_version") or candidate.policy_version),
        kg_version=str(state_hints.get("kg_version") or candidate.kg_version),
        source_version=str(state_hints.get("source_version") or candidate.source_version),
        freshness_class=str(state_hints.get("freshness_class") or candidate.freshness_class),
    )


_L1_POLITE_WORDS = frozenset({"please", "pls", "plz", "kindly", "hi", "hello", "hey", "thanks", "lexi"})


def _question_words(text: str) -> list[str]:
    return [
        word for word in re.findall(r"[^\W_]+(?:['’][^\W_]+)?", (text or "").lower())
        if word not in _L1_POLITE_WORDS
    ]


def _wording_patchable(state: Mapping[str, Any]) -> bool:
    """A learner's corrected sentence is about that sentence and is never reused for another."""
    return (
        not state.get("benchmark_metadata")
        and (state.get("retrieval_meta") or {}).get("freshness_class") == "stable"
        and state.get("diagnosis_intent") in ("explain", "ask")
        and not state.get("diagnosis_errors")
    )


def _token_f1(left: str, right: str) -> float:
    left_counts, right_counts = Counter(_question_words(left)), Counter(_question_words(right))
    common = sum((left_counts & right_counts).values())
    if not common:
        return 0.0
    precision = common / sum(left_counts.values())
    recall = common / sum(right_counts.values())
    return 2 * precision * recall / (precision + recall)


_L1_SHADOW_STATS_KEY = "v1:l1_shadow:stats"
_L1_SHADOW_MIN_F1 = 0.3


async def _record_l1_shadow(shadow_response: str, response: str) -> None:
    """Counts only, in Redis so a deploy does not reset the sample the rollout gate reads."""
    if not shadow_response:
        return
    try:
        from api.core.redis_client import RedisClient

        redis_client = await RedisClient.get_instance()
        await redis_client.hincrby(_L1_SHADOW_STATS_KEY, "compared", 1)
        if _token_f1(shadow_response, response) < _L1_SHADOW_MIN_F1:
            await redis_client.hincrby(_L1_SHADOW_STATS_KEY, "low_similarity", 1)
    except Exception as exc:
        logger.debug("[_record_l1_shadow] Redis write failed: %s", exc)


def _patch_response(entry: CacheEntry, fingerprint: CacheFingerprint) -> str:
    """
    Delta-patch a cached response for moderate drift (paper Alg. 1 line 13).

    Applies lightweight adjustments:
    - Re-target CEFR level vocabulary hints
    - Append changed concept references
    """
    response = entry.get("response", "")

    cached_level = (entry.get("fingerprint") or {}).get("level", "B1")
    cur_level = fingerprint.get("level", "B1")
    if cached_level != cur_level:
        response = response.replace(f"({cached_level})", f"({cur_level})")

    cur_concepts = set(fingerprint.get("root_concepts") or [])
    cached_concepts = set((entry.get("fingerprint") or {}).get("root_concepts") or [])
    # Only real graph concepts may surface. _extract_lightweight_graph_concepts
    # also emits `token:<word>` lexical shingles so near-miss queries land in the
    # same bucket; they are matching material, never prose. Unfiltered, a learner
    # was shown "(Also related: token:that, token:true)" and a benchmark answer
    # became "Pedro Rodríguez\n\n(Also related: token:ab)" — which is why
    # activating L1 halved EM the first time it ever served a request.
    new_concepts = {
        c for c in (cur_concepts - cached_concepts)
        if str(c).startswith(("concept:", "intent:"))
    }
    if new_concepts:
        extras = ", ".join(
            sorted(c.split(":", 1)[-1].split(".")[-1].replace("_", " ") for c in new_concepts)
        )
        response += f"\n\n(Also related: {extras})"

    return response


def _patch_allowed(entry: CacheEntry, fingerprint: CacheFingerprint) -> bool:
    """Permit patching only for explicitly declared non-factual slots."""
    declared = {str(item) for item in (_certificate_from_entry(entry).get("patchable_slots") or [])}
    if "wording" in declared:
        # Word for word: in a language tutor "use for here" and "use in here" are different questions.
        cached_query = str((entry.get("fingerprint") or {}).get("query_norm") or "")
        current_query = str(fingerprint.get("query_norm") or "")
        words = _question_words(current_query)
        return cached_query != current_query and bool(words) and words == _question_words(cached_query)
    cached = set((entry.get("fingerprint") or {}).get("root_concepts") or [])
    current = set(fingerprint.get("root_concepts") or [])
    changed = {"concepts"} if cached != current else set()
    if (entry.get("fingerprint") or {}).get("query_norm") != fingerprint.get("query_norm"):
        changed.add("query")
    return bool(changed) and changed.issubset(declared)


def _patch_postconditions_hold(entry: CacheEntry, patched_response: str) -> bool:
    certificate = _certificate_from_entry(entry)
    expected_factual = str(certificate.get("factual_projection_hash") or "")
    expected_provenance = str(certificate.get("provenance_projection_hash") or "")
    if not expected_factual or not expected_provenance:
        return False
    return (
        _projection_hash(_factual_projection(patched_response)) == expected_factual
        and _projection_hash(_provenance_projection(entry.get("retrieval_trace") or []))
        == expected_provenance
    )
