import logging
import time

import pytest

import api.services.trace_cag.nodes_v2 as nodes
import api.services.trace_cag.cache_utils as cache_mod
from api.services.trace_cag import l1_state_cache
from api.services.trace_cag import cache_keys
from api.services.trace_cag import cache_utils


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("request_evidence", "expected_decision", "expected_pcc", "expected_reason"),
    [
        ("old", "reuse", True, None),
        ("new", "full", False, "mismatch:evidence_hash"),
    ],
)
async def test_cache_gate_enforces_benchmark_evidence_certificate(
    monkeypatch,
    request_evidence,
    expected_decision,
    expected_pcc,
    expected_reason,
):
    query = "What verb collocates with decision?"
    level = "B1"
    profile = {"level": level}
    monkeypatch.setattr(cache_mod.settings, "SECRET_KEY", "test-secret")
    monkeypatch.setattr(cache_mod.settings, "LEARNER_STATE_MODE", "off")
    scope = cache_keys._user_cache_scope({"user_id": "u1"})
    cache_key = cache_keys._build_cache_key(scope, query, level)
    entry = {
        "fingerprint": {
            "query_norm": query.lower(),
            "intent": "ask",
            "level": level,
            "root_concepts": ["collocation"],
            "session_turn": 0,
        },
        "admissibility_certificate": {
            "schema_version": l1_state_cache.CERTIFICATE_SCHEMA_VERSION,
            "user_scope": scope,
            "required_dimensions": ["intent", "level", "profile_epoch", "policy_version", "kg_version", "answer_target", "evidence_hash"],
            "query_norm": query.lower(),
            "intent": "ask",
            "level": level,
            "profile_epoch": cache_keys._profile_epoch(profile),
            "policy_version": f"policy_v{cache_keys._POLICY_VERSION}",
            "kg_version": f"kg_schema_v{cache_keys._GRAPH_SCHEMA_VERSION}",
            "answer_target": "word",
            "native_language": "Vietnamese",
            "evidence_hash": "old",
            "concepts": ["collocation"],
        },
        "profile_snapshot": profile,
        "response": "make",
        "retrieval_trace": [],
        "evidence_bundle": [],
        "execution_plan": {
            "intent": "ask",
            "benchmark_state": {
                "intent": "ask",
                "concepts": ["collocation"],
                "answer_target": "word",
                "evidence_hash": "old",
            },
        },
        "created_at": time.time(),
        "ttl": 3600,
    }

    async def fake_get_cache_entry(key, _level, _now):
        return entry if key == cache_key else None

    async def no_candidates(_bucket):
        return []

    monkeypatch.setattr(cache_utils, "_get_cache_entry", fake_get_cache_entry)
    monkeypatch.setattr(cache_utils, "_get_bucket_candidate_keys", no_candidates)

    result = await nodes.cache_gate_node({
        "user_id": "u1",
        "user_input": query,
        "learner_profile": profile,
        "conversation_history": [],
        "cache_policy": "on",
        "benchmark_task": "multihop_qa",
        "benchmark_metadata": {
            "_tracecag_state": {
                "intent": "ask",
                "concepts": ["collocation"],
                "answer_target": "word",
                "evidence_hash": request_evidence,
            }
        },
    })

    assert result["cache_decision"] == expected_decision, result.get("cache_gate_meta", {}).get("reasons")
    assert result["cache_gate_meta"]["pcc_passed"] is expected_pcc
    if expected_reason:
        assert expected_reason in result["cache_gate_meta"]["reasons"]
    else:
        assert not any(
            reason.startswith(("missing_required:", "mismatch:"))
            for reason in result["cache_gate_meta"]["reasons"]
        )


@pytest.mark.asyncio
async def test_input_node_skips_redis_warning_when_benchmark_redis_disabled(
    monkeypatch,
    caplog,
):
    monkeypatch.setenv("BENCHMARK_REDIS_DISABLED", "true")
    caplog.set_level(logging.WARNING, logger="api.services.trace_cag.nodes_v2")

    result = await nodes.input_node({
        "user_input": "What verb collocates with decision?",
        "learner_profile": {"level": "B1"},
    })

    assert result["learner_profile"] == {"level": "B1"}
    assert result["dependency_events"][0]["kind"] == "learner"
    assert result["dependency_events"][0]["version"].startswith("profile:")
    assert "Redis unavailable" not in caplog.text
