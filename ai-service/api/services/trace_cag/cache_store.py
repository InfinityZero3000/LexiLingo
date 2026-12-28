"""Reading, writing and invalidating cache entries in process and in Redis."""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timezone
from typing import Any, Optional

from api.core.config import settings
from api.services.trace_cag.bounded import LRUDict
from api.services.trace_cag.cache_certificates import (
    _build_admissibility_certificate,
    _build_fingerprint,
    _factual_projection,
    _projection_hash,
    _provenance_projection,
    _record_l1_shadow,
)
from api.services.trace_cag.cache_keys import (
    _GRAPH_SCHEMA_VERSION,
    _POLICY_VERSION,
    _benchmark_cache_scope,
    _build_cache_key,
    _build_graph_bucket,
    _build_l1_bucket_aliases,
    _context_digest,
    _infer_intent_pre_diagnosis,
    _profile_epoch,
    _session_recap,
    _user_cache_scope,
)
from api.services.trace_cag.env_helpers import _env_int
from api.services.trace_cag.invalidation import (
    _MEM_DEPENDENCY_TOKENS,
    observe_dependency_tokens,
    pop_dependent_artifacts_redis,
    register_reverse_edges,
    register_reverse_edges_redis,
    remove_reverse_edges,
    set_dependency_token,
)
from api.services.trace_cag.state import (
    BucketVersionRecord,
    CacheEntry,
    TraceCAGState,
)
from api.services.trace_cag.struggling import struggling_concept

logger = logging.getLogger(__name__)

# Every index below is capped. Only the response cache used to be, so the bucket index and
# its version records grew by ~1.7 KB per cached answer (and the token registry by ~200 B per
# user) until the process restarted. Evicting an index entry is always safe: Redis is the
# shared authority and a missing bucket is simply not a candidate.
_MEM_RESPONSE_CACHE_MAX_ITEMS = 1024


_MEM_BUCKET_MAX_ITEMS = 8


_MEM_BUCKETS_MAX = max(1, _env_int("TRACECAG_MEM_BUCKETS_MAX", 20000))


_MEM_RESPONSE_CACHE: dict[str, tuple[float, CacheEntry]] = LRUDict(
    _MEM_RESPONSE_CACHE_MAX_ITEMS, on_evict=lambda key, _entry: remove_reverse_edges(key)
)


_MEM_GRAPH_BUCKETS: dict[str, list[str]] = LRUDict(
    _MEM_BUCKETS_MAX, on_evict=lambda bucket, _keys: _MEM_BUCKET_VERSIONS.pop(bucket, None)
)


# ── L1 Bucket Version Store (paper §5.3, Algorithm 3) ───────────────────────
# v_b = ⟨ν_graph, ν_policy, ν_profile, t_refresh⟩
# Increment a version constant to invalidate all buckets at startup.
_MEM_BUCKET_VERSIONS: dict[str, BucketVersionRecord] = {}


_DEFAULT_BUCKET_TTL: int = 7200   # 2 h: max age of a valid L1 bucket


def _write_bucket_version(bucket: str, profile_epoch: Optional[int] = None) -> None:
    """Record current deployment version tuple for *bucket* (Algorithm 3, PromoteToL1)."""
    _MEM_BUCKET_VERSIONS[bucket] = BucketVersionRecord(
        nu_graph=_GRAPH_SCHEMA_VERSION,
        nu_policy=_POLICY_VERSION,
        nu_profile=int(profile_epoch or 0),
        t_refresh=time.monotonic(),
    )


def _bucket_version_valid(bucket: str, current_profile_epoch: Optional[int] = None) -> bool:
    """
    Algorithm 3, lines 3–5: return False when the bucket should be invalidated.

    A bucket is stale when:
      - its graph-schema version ≠ current (KG rebuild happened), OR
      - its policy version ≠ current (prompt templates changed), OR
      - its age exceeds _DEFAULT_BUCKET_TTL.
    A bucket with *no* version record is treated as fresh (first write hasn't
    happened yet) to avoid spuriously invalidating cold buckets.
    """
    rec = _MEM_BUCKET_VERSIONS.get(bucket)
    if rec is None:
        return True
    if rec.get("nu_graph", _GRAPH_SCHEMA_VERSION) != _GRAPH_SCHEMA_VERSION:
        return False
    if rec.get("nu_policy", _POLICY_VERSION) != _POLICY_VERSION:
        return False
    if current_profile_epoch is not None and int(rec.get("nu_profile", 0)) != int(current_profile_epoch):
        return False
    age = time.monotonic() - rec.get("t_refresh", 0.0)
    return age <= _DEFAULT_BUCKET_TTL


def _invalidate_bucket(bucket: str) -> None:
    """
    Evict all candidates registered under *bucket* from the in-process caches
    and remove the version record (Algorithm 3, InvalidateBucket).
    """
    orphan_keys = _MEM_GRAPH_BUCKETS.pop(bucket, [])
    _MEM_BUCKET_VERSIONS.pop(bucket, None)
    for key in orphan_keys:
        _MEM_RESPONSE_CACHE.pop(key, None)
        remove_reverse_edges(key)
    if orphan_keys:
        logger.debug(f"[_invalidate_bucket] invalidated bucket={bucket[:8]} evicted={len(orphan_keys)} keys")


def _is_pcc_stable(state: TraceCAGState) -> bool:
    """
    WriteL1(x) = PCCStable ∧ Confident ∧ ¬HighlySpecific  (paper §4.1).

    PCCStable  — the turn resolved to at least one graph concept, so the bucket
                 is anchored to a stable neighbourhood rather than to one
                 phrasing.
    Confident  — diagnosis_confidence ≥ 0.70 (arbitrary but conservative).
    ¬HighlySpec— input is at least 3 words long; single-word or two-word queries
                 are too instance-specific to be useful L1 artifacts.
    """
    word_count = len((state.get("user_input") or "").split())
    if word_count < 3:
        return False
    state_hints = (state.get("benchmark_metadata") or {}).get("_tracecag_state") or {}
    if state_hints.get("concepts"):
        # Benchmark bypass skips the diagnosis stage (no confidence score is
        # produced); oracle-provided concepts anchor the bucket instead.
        return True
    if state.get("diagnosis_confidence", 0.0) < 0.70:
        return False
    # The anchor kg_expand_node actually produced. This is the general case:
    # root causes only exist when the learner
    # made one of five mapped grammar mistakes, so gating L1 on them meant a
    # correct sentence or any plain question could never write a bucket. That
    # is why l1_rate was 0.0 in every benchmark run since 2026-05-30 and why
    # the query_clusters paraphrase set — built specifically to exercise L1 —
    # also measured 0.0: nothing was ever registered for the read side to find.
    if state.get("kg_seed_concepts"):
        return True
    return bool(state.get("diagnosis_root_causes"))


def _register_graph_bucket(
    bucket: str,
    cache_key: str,
    *,
    profile_epoch: Optional[int] = None,
    refresh_version: bool = True,
) -> None:
    if not bucket:
        return
    keys = [item for item in _MEM_GRAPH_BUCKETS.get(bucket, []) if item != cache_key]
    keys.insert(0, cache_key)
    _MEM_GRAPH_BUCKETS[bucket] = keys[:_MEM_BUCKET_MAX_ITEMS]
    if refresh_version:
        _write_bucket_version(bucket, profile_epoch=profile_epoch)


def _register_l1_bucket_aliases(
    user_input: str,
    level: str,
    intent: str,
    profile_epoch: int,
    conversation_history: list[dict[str, Any]],
    cache_key: str,
    *,
    user_scope: str,
) -> list[str]:
    buckets = _build_l1_bucket_aliases(
        user_input, level, intent, profile_epoch, conversation_history, user_scope=user_scope,
    )
    for alias in buckets:
        _register_graph_bucket(alias, cache_key, profile_epoch=profile_epoch)
    return buckets


async def _register_graph_bucket_redis(bucket: str, cache_key: str, ttl: int) -> None:
    if not bucket:
        return
    try:
        from api.core.redis_client import RedisClient

        redis_client = await RedisClient.get_instance()
        bucket_key = f"v1:resp_bucket:{bucket}"
        raw = await redis_client.get(bucket_key)
        keys = json.loads(raw) if raw else []
        if not isinstance(keys, list):
            keys = []
        keys = [item for item in keys if isinstance(item, str) and item != cache_key]
        keys.insert(0, cache_key)
        await redis_client.set(bucket_key, json.dumps(keys[:_MEM_BUCKET_MAX_ITEMS]), ex=ttl)
    except Exception as e:
        logger.debug(f"[_register_graph_bucket_redis] Redis write failed: {e}")


async def _get_bucket_candidate_keys(bucket: str) -> list[str]:
    keys = list(_MEM_GRAPH_BUCKETS.get(bucket, []))
    if keys:
        return keys[:_MEM_BUCKET_MAX_ITEMS]

    try:
        from api.core.redis_client import RedisClient

        redis_client = await RedisClient.get_instance()
        raw = await redis_client.get(f"v1:resp_bucket:{bucket}")
        parsed = json.loads(raw) if raw else []
        if isinstance(parsed, list):
            parsed_keys = [item for item in parsed if isinstance(item, str)]
            if parsed_keys:
                _MEM_GRAPH_BUCKETS[bucket] = parsed_keys[:_MEM_BUCKET_MAX_ITEMS]
                return parsed_keys[:_MEM_BUCKET_MAX_ITEMS]
    except Exception as e:
        logger.debug(f"[_get_bucket_candidate_keys] Redis read failed: {e}")
    return []


async def _get_cache_entry(cache_key: str, level: str, now: float) -> CacheEntry | None:
    try:
        from api.core.redis_client import RedisClient

        redis_client = await RedisClient.get_instance()
        # Redis is the shared authority in multi-worker deployments. Reading a
        # worker-local copy first can resurrect an artifact invalidated by a
        # different worker.
        cached_json = await redis_client.get(f"v1:resp:{cache_key}")
        if not cached_json:
            return None
        raw = json.loads(cached_json)
        entry: CacheEntry = {
            "fingerprint": raw.get("fingerprint", {"level": level}),
            "admissibility_certificate": raw.get("admissibility_certificate", {}),
            "graph_bucket": raw.get("graph_bucket", ""),
            "profile_snapshot": raw.get("profile_snapshot", {}),
            "response": raw.get("response", raw.get("tutor_response", "")),
            "evidence_bundle": raw.get("evidence_bundle", []),
            "retrieval_trace": raw.get("retrieval_trace", []),
            "execution_plan": raw.get("execution_plan", {"strategy": raw.get("strategy", "feedback")}),
            "diagnosis_errors": raw.get("diagnosis_errors", []),
            "diagnosis_root_causes": raw.get("diagnosis_root_causes", []),
            "kg_seed_concepts": raw.get("kg_seed_concepts", []),
            "struggling_concept": raw.get("struggling_concept", ""),
            "native_hint": raw.get("native_hint", ""),
            "grammar_score": raw.get("grammar_score", 0.0),
            "fluency_score": raw.get("fluency_score", 0.0),
            "vocabulary_level": raw.get("vocabulary_level", "B1"),
            "action_plan": raw.get("action_plan", []),
            "overall_score": raw.get("overall_score", 0.8),
            "created_at": raw.get("created_at", now - 60),
            "ttl": raw.get("ttl", 3600),
        }
        # Not copied into _MEM_RESPONSE_CACHE: that copy is only read when Redis is disabled
        # (benchmark mode), where this Redis read cannot have succeeded. In production it was
        # a multi-KB duplicate of every hit, never read back.
        if entry.get("graph_bucket"):
            _register_graph_bucket(entry["graph_bucket"], cache_key, refresh_version=False)
        return entry
    except Exception as e:
        logger.debug(f"[_get_cache_entry] Redis read failed: {e}")
        if not RedisClient._benchmark_redis_disabled():
            return None
        mem_entry = _MEM_RESPONSE_CACHE.get(cache_key)
        if mem_entry:
            expires_at, entry = mem_entry
            if expires_at > now:
                return entry
            _MEM_RESPONSE_CACHE.pop(cache_key, None)
        return None


async def _write_cache_entry(
    state: TraceCAGState,
    response: str,
    strategy: str,
    errors: list,
    overall_score: float,
    context: str = "",
    model_used: str = "",
) -> None:
    """Write a structured CacheEntry to both in-process and Redis caches."""
    await _record_l1_shadow(str(state.get("l1_shadow_response") or ""), response)
    user_input = state.get("user_input", "")
    learner_profile = state.get("learner_profile", {})
    level = learner_profile.get("level", "B1")
    state_hints = (state.get("benchmark_metadata") or {}).get("_tracecag_state") or {}
    intent_hint = str(state_hints.get("intent") or state.get("diagnosis_intent") or _infer_intent_pre_diagnosis(user_input))
    profile_epoch = _profile_epoch(learner_profile)
    if (
        settings.LEARNER_STATE_MODE != "off"
        and state.get("user_id")
        and not learner_profile.get("_learner_state_available")
    ):
        logger.debug("[_write_cache_entry] Skip personalized cache: learner epoch unavailable")
        return
    user_scope = _user_cache_scope(state)
    if state.get("user_id") and user_scope is None:
        logger.warning("[_write_cache_entry] Skip personalized cache: scope secret unavailable")
        return
    if not user_scope:
        return

    cache_key = _build_cache_key(
        user_scope, user_input, level, _benchmark_cache_scope(state),
        _context_digest(state.get("conversation_history"), _session_recap(state)),
    )
    graph_bucket = _build_graph_bucket(
        user_input,
        level,
        intent_hint,
        profile_epoch,
        state.get("conversation_history", []),
        user_scope=user_scope,
    )

    ttl = 3600 if errors else 1800
    # Wall-clock, not monotonic: created_at is serialized into Redis and read
    # back by other processes/hosts, where monotonic()'s reference point is
    # undefined (Python docs) and only happens to align on a single host.
    now = time.time()

    raw_bundle = [
        {"type": "kg", "content": c}
        for c in (context or "").split("\n") if c.strip()
    ]
    retrieval_trace = list(state.get("retrieval_trace") or [])[:8]

    fingerprint = _build_fingerprint(state)
    try:
        certificate = _build_admissibility_certificate(
            state=state,
            fingerprint=fingerprint,
            profile_epoch=profile_epoch,
            state_hints=state_hints,
            now=now,
            user_scope=user_scope,
        )
    except (TypeError, ValueError) as exc:
        logger.warning("[_write_cache_entry] Skip cache: invalid dependency trace (%s)", exc)
        return
    certificate["factual_projection_hash"] = _projection_hash(_factual_projection(response))
    certificate["provenance_projection_hash"] = _projection_hash(
        _provenance_projection(retrieval_trace)
    )

    entry = CacheEntry(
        fingerprint=fingerprint,
        admissibility_certificate=certificate,
        graph_bucket=graph_bucket,
        profile_snapshot=dict(state.get("learner_profile", {})),
        response=response,
        evidence_bundle=raw_bundle[:10],
        retrieval_trace=retrieval_trace,
        execution_plan={
            "strategy": strategy,
            "intent": state.get("diagnosis_intent", "correct"),
            "model": model_used or "unknown",
            "benchmark_state": dict((state.get("benchmark_metadata") or {}).get("_tracecag_state") or {}),
        },
        diagnosis_errors=[dict(e) for e in errors] if errors else [],
        diagnosis_root_causes=list(state.get("diagnosis_root_causes") or []),
        kg_seed_concepts=list(state.get("kg_seed_concepts") or []),
        struggling_concept=struggling_concept(
            state.get("learner_concept_states") or {},
            state.get("learner_chat_errors") or {},
            state.get("diagnosis_root_causes") or [],
            datetime.now(timezone.utc),
        ),
        native_hint=str(state.get("native_hint") or ""),
        grammar_score=state.get("grammar_score", 0.0),
        fluency_score=state.get("fluency_score", 0.0),
        vocabulary_level=state.get("vocabulary_level", "B1"),
        action_plan=state.get("action_plan", []),
        overall_score=overall_score,
        created_at=now,
        ttl=ttl,
    )

    # In-process cache — LRU eviction instead of naive clear()
    if len(_MEM_RESPONSE_CACHE) >= _MEM_RESPONSE_CACHE_MAX_ITEMS:
        expired_keys = [k for k, (exp, _) in _MEM_RESPONSE_CACHE.items() if exp <= now]
        for k in expired_keys:
            _MEM_RESPONSE_CACHE.pop(k, None)
            remove_reverse_edges(k)
        if len(_MEM_RESPONSE_CACHE) >= _MEM_RESPONSE_CACHE_MAX_ITEMS:
            evict_count = _MEM_RESPONSE_CACHE_MAX_ITEMS // 4
            oldest = sorted(_MEM_RESPONSE_CACHE.items(), key=lambda kv: kv[1][0])[:evict_count]
            for k, _ in oldest:
                _MEM_RESPONSE_CACHE.pop(k, None)
                remove_reverse_edges(k)
    _MEM_RESPONSE_CACHE[cache_key] = (now + ttl, entry)
    observe_dependency_tokens(certificate.get("dependencies") or [])
    register_reverse_edges(cache_key, certificate.get("dependencies") or [])

    if _is_pcc_stable(state):
        buckets = _register_l1_bucket_aliases(
            user_input,
            level,
            intent_hint,
            profile_epoch,
            state.get("conversation_history", []),
            cache_key,
            user_scope=user_scope,
        )
        logger.debug(
            f"[_write_cache_entry] L1 promote key={cache_key[:8]} "
            f"buckets={','.join(bucket[:8] for bucket in buckets)}"
        )
    else:
        logger.debug(f"[_write_cache_entry] L1 skipped (not PCC-stable) key={cache_key[:8]}")

    should_promote_l1 = _is_pcc_stable(state)

    try:
        from api.core.redis_client import RedisClient
        redis_client = await RedisClient.get_instance()
        await redis_client.set(f"v1:resp:{cache_key}", json.dumps(entry), ex=ttl)
        await register_reverse_edges_redis(
            redis_client, cache_key, certificate.get("dependencies") or [], ttl
        )
        if should_promote_l1:
            for alias in _build_l1_bucket_aliases(
                user_input,
                level,
                intent_hint,
                profile_epoch,
                state.get("conversation_history", []),
                user_scope=user_scope,
            ):
                await _register_graph_bucket_redis(alias, cache_key, ttl)
        logger.debug(f"[_write_cache_entry] Cached key={cache_key[:8]} ttl={ttl}s")
    except Exception as e:
        logger.debug(f"[_write_cache_entry] Redis write failed: {e}")


async def invalidate_dependency(dependency_key: str, new_version: str) -> set[str]:
    """Publish a mutation and evict precisely indexed response artifacts."""
    artifact_keys = set_dependency_token(dependency_key, new_version)
    for artifact_key in artifact_keys:
        _MEM_RESPONSE_CACHE.pop(artifact_key, None)
    try:
        from api.core.redis_client import RedisClient

        redis_client = await RedisClient.get_instance()
        artifact_keys.update(
            await pop_dependent_artifacts_redis(redis_client, dependency_key)
        )
        if artifact_keys:
            await redis_client.delete(*(f"v1:resp:{key}" for key in artifact_keys))
    except Exception as exc:
        logger.debug("[invalidate_dependency] Redis invalidation failed: %s", exc)
    return artifact_keys


async def publish_dependency_version(dependency_key: str, version: str) -> None:
    """Move a dependency to the version this request read, so answers built on the old one stop serving."""
    current = _MEM_DEPENDENCY_TOKENS.get(dependency_key)
    if current is None or current == version:
        return
    if current.isdigit() and version.isdigit() and int(version) < int(current):
        return  # a late read of an older epoch must not roll the token back
    await invalidate_dependency(dependency_key, version)
