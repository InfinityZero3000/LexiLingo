"""Observed production reporting must not invent traffic, timing or completeness."""

import hashlib
import importlib.util
import json
import math
import stat
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "research_campaign_collector", Path(__file__).resolve().parents[1] / "research_campaign.py"
)
campaign = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(campaign)


def row(**changes):
    return {
        "environment": "production", "actor_hash": "learner", "traffic_class": "authenticated_unclassified",
        "event_type": "chat_turn", "outcome": "success", "latency_ms": 100,
        **changes,
    }


def report(rows, collection="tracecag_turn_metrics"):
    return campaign.summarize(
        {collection: {"count": len(rows), "rows": rows}},
        {"learner": "learner_account", "tester": "excluded_test", "staff": "staff_or_inactive"},
    )


def test_only_verified_production_learner_accounts_enter_report_denominators():
    rows = [
        row(), row(environment="development"), row(environment=None),
        row(traffic_class="synthetic"), row(traffic_class="test"),
        row(actor_hash="tester"), row(actor_hash="staff"), row(actor_hash="unknown"),
    ]
    summary = report(rows)["collections"]["tracecag_turn_metrics"]
    assert summary["observed_events"] == 8
    assert summary["eligible_account_events"] == 1
    assert summary["eligible_accounts_observed"] == 1
    assert summary["classification_counts"] == {
        "learner_account": 1, "unknown_or_nonproduction": 2,
        "excluded_synthetic": 2, "excluded_test": 1, "staff_or_inactive": 1, "unclassified": 1,
    }


def test_unknown_cache_metadata_never_becomes_a_cache_miss():
    summary = report([
        row(cache_hit=True, latency_ms=10), row(cache_hit=False, latency_ms=100),
        row(cache_hit=None), row(), row(cache_hit="false"),
    ])["collections"]["tracecag_turn_metrics"]
    assert summary["cache"]["known"] == 2
    assert summary["cache"]["unknown"] == 3
    assert summary["cache"]["hits"] == 1
    assert summary["cache"]["hit_share"] == .5
    assert summary["cache"]["hit_latency_ms"] == {"n": 1, "p50": 10, "p95": 10, "p99": 10}
    assert summary["cache"]["miss_latency_ms"]["n"] == 1


def test_failures_are_in_denominator_but_not_success_latency_percentiles():
    summary = report([
        row(latency_ms=50), row(outcome="error", latency_ms=9000),
        row(outcome="cancelled", latency_ms=8000), row(outcome=None, latency_ms=7000),
    ])["collections"]["tracecag_turn_metrics"]["by_event"]["chat_turn"]
    assert summary["events"] == 4
    assert summary["known_outcomes"] == 3
    assert summary["non_success_share"] == pytest.approx(2 / 3)
    assert summary["outcomes"]["unknown"] == 1
    assert summary["successful_latency_ms"]["latency_ms"] == {"n": 1, "p50": 50, "p95": 50, "p99": 50}


def test_empty_metrics_are_unknown_rather_than_zero_latency_or_perfect_success():
    empty = campaign.aggregate([])
    assert empty["events"] == 0
    assert empty["non_success_share"] is None
    assert empty["successful_latency_ms"]["latency_ms"] == {"n": 0, "p50": None, "p95": None, "p99": None}
    summary = report([])["collections"]["tracecag_turn_metrics"]
    assert summary["cache"]["hit_share"] is None
    assert summary["usage"]["prompt_tokens"]["complete_events"] == 0


def test_distribution_excludes_missing_invalid_negative_and_boolean_measurements():
    assert campaign.distribution([None, True, False, "12", -1, math.nan, math.inf, 10, 20]) == {
        "n": 2, "p50": 15, "p95": 19.5, "p99": 19.9,
    }


def test_writer_health_uses_maximum_counter_per_process_across_collections():
    data = {
        "tracecag_turn_metrics": {"count": 2, "rows": [
            row(process_instance="worker1", writer_health={"written": 5, "dropped": 1}),
            row(process_instance="worker1", writer_health={"written": 9, "dropped": 2}),
        ]},
        "production_request_metrics": {"count": 2, "rows": [
            row(process_instance="worker1", writer_health={"written": 8, "dropped": 2}),
            row(process_instance="worker2", writer_health={"written": 4, "dropped": 0}),
        ]},
    }
    health = campaign.summarize(data, {"learner": "learner_account"})["writer_health"]
    assert health == {
        "processes_observed": 2,
        "cumulative_counters_at_last_observation": {"written": 13, "dropped": 2},
    }


def test_truncated_query_cannot_be_reported_as_complete():
    with pytest.raises(ValueError, match="Incomplete query"):
        campaign.summarize({"production_voice_metrics": {"count": 2, "rows": [row()]}}, {})


def test_token_usage_separates_complete_partial_and_unknown_observations():
    summary = report([
        row(usage_source="provider", prompt_tokens=100),
        row(usage_source="none", prompt_tokens=0),
        row(usage_source="partial", prompt_tokens=30),
        row(usage_source="missing", prompt_tokens=500),
        row(usage_source="provider", prompt_tokens=None),
    ])["collections"]["tracecag_turn_metrics"]
    assert summary["usage"]["prompt_tokens"] == {
        "complete_events": 2, "complete_total": 100,
        "partial_events": 1, "partial_lower_bound": 30, "unknown_events": 2,
    }
    assert summary["usage"]["completion_tokens"]["unknown_events"] == 5


def test_atomic_report_checksum_matches_private_file_and_replacement(tmp_path):
    path = tmp_path / "private" / "snapshot.json"
    first_digest = campaign.atomic_json(path, {"events": 1})
    assert first_digest == hashlib.sha256(path.read_bytes()).hexdigest()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    digest = campaign.atomic_json(path, {"events": 2})
    assert digest != first_digest
    assert digest == hashlib.sha256(path.read_bytes()).hexdigest()
    assert json.loads(path.read_text()) == {"events": 2}
    assert list(path.parent.iterdir()) == [path]


def test_failed_serialization_preserves_existing_report(tmp_path):
    path = tmp_path / "snapshot.json"
    campaign.atomic_json(path, {"events": 1})
    with pytest.raises(ValueError):
        campaign.atomic_json(path, {"latency": math.nan})
    assert json.loads(path.read_text()) == {"events": 1}


def test_voice_sessions_and_turns_remain_separate_event_denominators():
    summary = report([
        row(event_type="voice_session", outcome="error", close_code=4401),
        row(event_type="voice_session", outcome="quota_rejected", close_code=4429),
        row(event_type="voice_session", outcome="success", close_code=1000),
        row(event_type="voice_turn", outcome="success", first_audio_ms=125),
    ], "production_voice_metrics")["collections"]["production_voice_metrics"]["by_event"]
    assert summary["voice_session"]["events"] == 3
    assert summary["voice_session"]["non_success_share"] == pytest.approx(2 / 3)
    assert summary["voice_session"]["websocket_close_codes"] == {"4401": 1, "4429": 1, "1000": 1}
    assert summary["voice_turn"]["events"] == 1


@pytest.mark.parametrize(("duration", "expected"), [("17d", 1468800), ("1h30m", 5400), ("0s", 0), ("bad", 0)])
def test_prometheus_retention_duration_is_parsed_explicitly(duration, expected):
    assert campaign.duration_seconds(duration) == expected
