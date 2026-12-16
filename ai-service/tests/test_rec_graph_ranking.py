"""Rank the real LangGraph through HTTP. Only MiniLM and Redis are replaced."""

import asyncio
import json
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from api.services.rec_graph import nodes, scoring, scoring_v2
from api.services.rec_graph.graph import get_rec_graph
from tests.rec_graph_app import FixedGateway, app

RANK = "/api/v1/internal/recommendations/rank"
TYPES = ["course", "lesson", "vocab", "video"]
PROFILE = {"strategy_version": "2", "level": "B1", "required_types": TYPES}


def item(kind="vocab", uid="1", **extra):
    return {
        "item_id": uid,
        "item_type": kind,
        "title": f"{kind} {uid}",
        "level": "B1",
        **extra,
    }


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("AI_ADMIN_API_KEY", "test-rec-key")
    with TestClient(app, headers={"X-Admin-Api-Key": "test-rec-key"}) as test_client:
        yield test_client


def rank(client, candidates, surface="vocab", *, k=10, profile=PROFILE, user="u"):
    response = client.post(
        RANK,
        json={
            "user_id": user,
            "k": k,
            "surface": surface,
            "profile": profile,
            "candidates": candidates,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize(
    ("kind", "expected"),
    [
        (
            "vocab",
            0.25
            + 0.25 * 0.8
            + 0.15 * 0.5
            + 0.1 * 0.6
            + 0.1 * 0.7
            + 0.1 * 0.2
            + 0.05 * 0.5,
        ),
        (
            "course",
            0.25
            + 0.15 * 0.8
            + 0.1 * 0.5
            + 0.2 * 0.6
            + 0.15 * 0.7
            + 0.05 * 0.2
            + 0.1 * 0.4,
        ),
    ],
)
def test_blend_matches_weight_contract(kind, expected):
    candidate = item(
        kind,
        topic="travel",
        concept_ids=["a", "unknown"],
        seen_hours_ago=48,
        payload={"goal_fit": 0.6, "skill_fit": 0.7, "progress_fit": 0.4},
    )
    profile = {**PROFILE, "mastery": {"a": 0.2}, "topic_affinity": {"travel": 0.5}}
    result = scoring_v2.score_candidate(candidate, profile, similarity=0.2)
    assert result["score"] == pytest.approx(expected)
    assert result["features"]["mastery_gap"] == 0.8
    assert ("progress_fit" in result["features"]) == (kind == "course")


def test_missing_features_renormalize_but_measured_zero_counts():
    result = scoring_v2.score_candidate(
        item("course", payload={"goal_fit": 0}), PROFILE
    )
    assert result["score"] == pytest.approx(25 / 45, abs=1e-6)
    assert "similarity" not in result["features"]
    assert scoring_v2.score_candidate(item("course"), PROFILE)["score"] == 1
    assert scoring_v2.score_candidate(item("course", level=None), {})["score"] == 0


@pytest.mark.parametrize(
    ("surface", "kind"),
    [
        ("vocab", "vocab"),
        ("course", "course"),
        ("practice", "lesson"),
        ("video", "video"),
    ],
)
def test_surface_filters_before_ranking_and_quota(client, surface, kind):
    candidates = [item(t) for t in TYPES] + [item(kind), item("unknown")]
    response = rank(client, candidates, surface)
    assert [i["item_type"] for i in response["recommendations"]] == [kind]
    assert response["metadata"]["candidates_considered"] == 1


def test_legacy_mixed_surface_is_separate_from_v2(client):
    candidates = [item(t) for t in TYPES] + [item(uid=str(i)) for i in range(2, 8)]
    legacy = rank(client, candidates, k=4, profile={"required_types": TYPES})
    assert {i["item_type"] for i in legacy["recommendations"]} == set(TYPES)
    typed = rank(client, candidates, k=4)
    assert not typed["metadata"]["cache_hit"]
    assert [i["item_type"] for i in typed["recommendations"]] == ["vocab"] * 4


def test_review_slot_preserves_queue_order_and_is_excluded_from_discovery(client):
    pool = [
        item(uid="first", level="A1", payload={"is_due": True}, seen_hours_ago=0),
        item(uid="second", payload={"is_due": True}),
        item(uid="third", concept_ids=["due"]),
        item(uid="new", concept_ids=["due"], payload={"is_due": False}),
        *[item(t) for t in ("lesson", "course", "video")],
    ]
    profile = {**PROFILE, "due_concepts": ["due"]}
    home = rank(client, pool, "home", profile=profile, k=4)["recommendations"]
    assert {i["item_type"] for i in home} == set(TYPES)
    assert (home[0]["item_id"], home[0]["reason_code"]) == ("first", "due")
    discovery = rank(client, pool, profile=profile)["recommendations"]
    assert [i["item_id"] for i in discovery] == ["new"]
    assert rank(client, pool[:3], profile=profile)["recommendations"] == []


def test_goal_skill_interest_and_progress_signals_and_reasons(client):
    profile = {
        **PROFILE,
        "goal": "IELTS",
        "weak_skills": ["Writing"],
        "interests": ["travel"],
    }
    pool = [
        item("course", "goal", tags=["ielts"]),
        item("course", "weak", skill="writing"),
        item("course", "topic", topic="Travel"),
        item("course", "progress", payload={"progress_fit": 0.8}),
    ]
    items = rank(client, pool, "course", profile=profile)["recommendations"]
    by_id = {i["item_id"]: i for i in items}
    assert by_id["goal"]["reason_args"] == {"goal": "IELTS"}
    assert by_id["weak"]["reason_args"] == {"skill": "writing"}
    assert by_id["topic"]["reason_args"] == {"topic": "Travel"}
    assert by_id["progress"]["reason_code"] == "progress"
    assert all(i["reason"] for i in items)


def test_fingerprint_invalidates_without_epoch_change(client):
    pool = [item(uid=str(i)) for i in range(6)]
    first = rank(client, pool)
    assert not first["metadata"]["cache_hit"]
    assert rank(client, pool)["metadata"]["cache_hit"]
    changed = rank(client, pool[1:])
    assert not changed["metadata"]["cache_hit"]
    assert "0" not in {i["item_id"] for i in changed["recommendations"]}
    assert not rank(client, [*pool[1:], item(uid="0", payload={"goal_fit": 1})])[
        "metadata"
    ]["cache_hit"]
    assert not rank(client, pool, profile={**PROFILE, "level": "A2"})["metadata"][
        "cache_hit"
    ]
    assert not rank(client, pool, user="another")["metadata"]["cache_hit"]


@pytest.mark.parametrize(
    "bad", [[], [item("video", score=1)], [item(uid="stale", score=1)]]
)
def test_invalid_cached_ids_are_recomputed(client, monkeypatch, bad):
    monkeypatch.setattr(nodes, "_cache_get", AsyncMock(return_value=json.dumps(bad)))
    result = rank(client, [item()])
    assert not result["metadata"]["cache_hit"]
    assert result["recommendations"][0]["item_type"] == "vocab"


def test_mmr_keeps_order_and_only_compares_each_new_selection_once(client):
    pool = [item(uid=str(i), topic="travel" if i < 5 else "food") for i in range(6)]
    selected = rank(client, pool, k=3)["recommendations"]
    assert [i["topic"] for i in selected] == ["travel", "food", "travel"]
    comparisons = []

    def similarity(left, right):
        comparisons.append((left, right))
        return 0.0

    scoring.mmr_rerank([{"score": 1.0}] * 400, k=50, similarity_of=similarity)
    assert len(comparisons) == sum(range(351, 400))


def test_embedding_timeout_uses_available_signals_and_never_caches_failure(
    client, monkeypatch
):
    async def blocked(*args):
        await asyncio.sleep(10)

    with monkeypatch.context() as patch:
        patch.setattr(nodes, "_EMBED_TIMEOUT_SECONDS", 0.01)
        patch.setattr(FixedGateway, "invoke", blocked)
        response = rank(client, [item()])
        assert response["metadata"]["embedding_degraded"]
        assert "similarity" not in response["recommendations"][0]["features"]
    recovered = rank(client, [item()])
    assert not recovered["metadata"]["cache_hit"]
    assert not recovered["metadata"]["embedding_degraded"]
    assert recovered["recommendations"][0]["features"]["similarity"] == 0.5


def test_cache_failure_does_not_break_ranking(client, monkeypatch):
    for attr in ("_cache_get", "_cache_set"):
        monkeypatch.setattr(nodes, attr, AsyncMock(side_effect=RuntimeError("offline")))
    assert rank(client, [item()])["recommendations"][0]["item_id"] == "1"


def test_http_rank_does_not_report_a_graph_failure_as_a_success(client, monkeypatch):
    graph = asyncio.run(get_rec_graph())
    monkeypatch.setattr(
        graph.compiled, "ainvoke", AsyncMock(side_effect=RuntimeError("private data"))
    )
    response = client.post(RANK, json={"user_id": "u", "candidates": [item()]})
    assert response.status_code == 503
    assert "private data" not in response.text


def test_test_fixture_still_requires_internal_credentials(client):
    response = client.post(
        RANK, headers={"X-Admin-Api-Key": "bad"}, json={"user_id": "u"}
    )
    assert response.status_code == 403


def test_reasons_name_the_actual_matching_tag(client):
    profile = {**PROFILE, "weak_skills": ["writing"], "interests": ["travel"]}
    results = rank(
        client,
        [
            item(
                "course",
                "skill",
                skill="reading",
                tags=["writing"],
                payload={"skill_fit": 1},
            ),
            item("course", "topic", topic="grammar", tags=["travel"]),
        ],
        "course",
        profile=profile,
    )["recommendations"]
    args = {item["reason_code"]: item["reason_args"] for item in results}
    assert args == {"skill": {"skill": "writing"}, "topic": {"topic": "travel"}}


def test_missing_novelty_and_weakness_are_not_positive_evidence():
    profile = {"vocabulary_weakness": {"sports": 0.8}}
    empty = scoring_v2.score_candidate(item(level=None, topic="travel"), profile)
    assert empty["score"] == 0
    assert empty["features"] == {"due": 0}
    fresh = scoring_v2.score_candidate(item(payload={"is_due": False}), profile)
    assert fresh["features"]["novelty"] == 1.0


def test_malformed_embeddings_fall_back_to_weighted_rules(client, monkeypatch):
    monkeypatch.setattr(
        FixedGateway, "invoke", AsyncMock(return_value={"success": True, "data": []})
    )
    result = rank(client, [item()])
    assert result["metadata"]["embedding_degraded"]
    assert "similarity" not in result["recommendations"][0]["features"]


def test_v2_cache_lifetime_is_at_most_five_minutes(client, monkeypatch):
    store = AsyncMock()
    monkeypatch.setattr(nodes, "_cache_set", store)
    rank(client, [item()])
    assert 0 < store.await_args.args[2] <= 300
