"""Failure and concurrency contracts for Lexi state, retrieval and local decoding."""

import asyncio
import threading
from unittest.mock import AsyncMock, MagicMock

import numpy as np
import pytest
from fastapi import HTTPException

from api.services import embedding_service_v3 as embeddings
from api.services import lexi_idempotency_store as idem
from api.services import lexi_session_store as sessions
from api.services import retrieval_service_v3 as retrieval
from api.services.llama_kv_service import LocalLlamaKVService


@pytest.mark.asyncio
async def test_one_claim_and_no_late_writer_after_expiry(monkeypatch):
    store = idem.LexiIdempotencyStore()
    monkeypatch.setattr(store, "_redis", AsyncMock(return_value=None))
    now = 0
    monkeypatch.setattr(idem, "monotonic", lambda: now)
    args = dict(user_id="u", session_id="s", idempotency_key="k", request_hash="h")
    attempts = await asyncio.gather(
        *(store.replay_or_claim(**args) for _ in range(20)), return_exceptions=True
    )
    [owner] = [result for result in attempts if isinstance(result, idem.IdempotencyClaim)]
    assert sum(isinstance(r, HTTPException) and r.status_code == 409 for r in attempts) == 19
    now += store._LEASE_SECONDS
    successor = await store.replay_or_claim(**args)
    assert not await store.renew(owner)
    assert not await store.finish(owner)
    assert not await store.finish(owner, {"answer": "old"})
    assert await store.renew(successor)
    assert await store.finish(successor, {"answer": "new"})
    assert not await store.finish(successor)
    assert await store.replay_or_claim(**args) == {"answer": "new"}
    with pytest.raises(HTTPException) as conflict:
        await store.replay_or_claim(**{**args, "request_hash": "different"})
    assert conflict.value.status_code == 409


@pytest.mark.asyncio
async def test_memory_replay_capacity_preserves_existing_claims(monkeypatch):
    store = idem.LexiIdempotencyStore()
    monkeypatch.setattr(store, "_redis", AsyncMock(return_value=None))
    monkeypatch.setattr(store, "_MEMORY_LIMIT", 1)
    args = dict(user_id="u", session_id="s", request_hash="h")
    claim = await store.replay_or_claim(**args, idempotency_key="k")
    with pytest.raises(HTTPException) as error:
        await store.replay_or_claim(**args, idempotency_key="other")
    assert error.value.status_code == 503
    assert await store.finish(claim)
    assert await store.replay_or_claim(**args, idempotency_key="other")


@pytest.mark.asyncio
async def test_session_fallback_evicts_owner_and_messages_together(monkeypatch):
    store = sessions.LexiSessionStore()
    now = 0
    monkeypatch.setattr(sessions, "monotonic", lambda: now)
    monkeypatch.setattr(store, "_MEMORY_LIMIT", 2)
    redis = AsyncMock(return_value=MagicMock())
    monkeypatch.setattr(store, "_redis", redis)
    await store.init_messages("redis-only")
    assert not store._memory
    redis.return_value = None
    for sid in ("a", "b"):
        await store.set_session(sid, {"user_id": sid})
        await store.append_message(sid, {"text": sid})
    assert await store.has_session("a")
    await store.init_messages("c")
    assert await store.get_session_with_messages("b") == (None, [])
    assert await store.get_session_with_messages("a") == ({"user_id": "a"}, [{"text": "a"}])
    now += store._TTL.total_seconds()
    assert await store.get_session_with_messages("a") == (None, [])
    assert not store._memory


@pytest.mark.asyncio
async def test_cancelled_llama_turn_never_overlaps_next_or_blocks_loop(monkeypatch):
    monkeypatch.setenv("TRACECAG_ENABLE_LOCAL_LLAMA_KV", "true")
    service = LocalLlamaKVService()
    service._llm = MagicMock(n_tokens=1)
    started = threading.Event()
    resume = threading.Event()
    events = []
    loop_thread = threading.get_ident()

    def decode(**kwargs):
        assert threading.get_ident() != loop_thread
        events.append("start")
        started.set()
        assert resume.wait(3)
        events.append("end")
        return "ok"

    monkeypatch.setattr(service, "_generate_text", decode)
    args = dict(core_system_prompt="core", dynamic_system_prompt="", user_query="query")
    first = asyncio.create_task(service.generate(session_id="a", **args))
    try:
        assert await asyncio.to_thread(started.wait, 2)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        second = asyncio.create_task(service.generate(session_id="b", **args))
        await asyncio.sleep(0.01)
        assert events == ["start"]
        resume.set()
        assert (await second)["meta"]["session_id"] == "b"
        assert events == ["start", "end", "start", "end"]
    finally:
        resume.set()
        service._worker.shutdown()


@pytest.fixture
def service(monkeypatch):
    monkeypatch.setenv("V3_ENABLE_GRAPH_ANALYTICS", "false")
    monkeypatch.setattr(retrieval, "get_graph_analytics", lambda kg: None)
    kg = MagicMock()
    kg.get_concepts.return_value = {"topic:hotel": {"title": "hotel"}}
    return retrieval.RetrievalServiceV3(kg)


@pytest.mark.parametrize("dimension", [4, 384])
def test_outage_and_recovery_use_matching_encoder_even_at_same_width(service, monkeypatch, dimension):
    monkeypatch.setenv("TRACECAG_CLOUD_EMBEDDINGS", "true")
    monkeypatch.setenv("GEMINI_API_KEY", "mock")
    monkeypatch.setenv("V3_FORCE_HASH_EMBEDDINGS", "1")
    cloud = MagicMock()
    cloud.embed_content.return_value = {"embedding": [1.0] + [0.0] * (dimension - 1)}
    monkeypatch.setattr(embeddings, "import_generativeai", lambda: cloud)
    first = service._prepare_search("hotel")
    cloud.embed_content.side_effect = OSError("provider offline")
    fallback = service._prepare_search("hotel")
    assert fallback.index.encoder == "hash-v1"
    assert fallback.index is not first.index
    assert service.route_to_topics("hotel", search=fallback)[0] == ["topic:hotel"]
    assert service._semantic_retrieval("hotel", search=fallback)[0].id == "topic:hotel"
    cloud.embed_content.side_effect = None
    assert service._prepare_search("hotel").index is first.index


def test_failed_index_build_can_retry_same_metadata(service, monkeypatch):
    encode = MagicMock(side_effect=[
        ("hash-v1", np.empty((0, 3))),
        ("hash-v1", np.ones((1, 3))),
    ])
    monkeypatch.setattr(service.embedder, "encode_batch", encode)
    concepts = service.kg.get_concepts()
    with pytest.raises(ValueError, match="Incomplete"):
        service._refresh_concept_cache(concepts, ("hash-v1", 3))
    assert not service._indexes
    assert service._refresh_concept_cache(concepts, ("hash-v1", 3)).topic_ids == ["topic:hotel"]
    assert encode.call_count == 2


@pytest.mark.asyncio
async def test_production_does_not_create_worker_local_claims_on_redis_failure(monkeypatch):
    from api.core import redis_client

    monkeypatch.setattr(idem.settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(redis_client, "get_redis", AsyncMock(side_effect=RuntimeError("offline")))
    store = idem.LexiIdempotencyStore()
    with pytest.raises(HTTPException) as error:
        await store.replay_or_claim(user_id="u", session_id="s", idempotency_key="k", request_hash="h")
    assert error.value.status_code == 503
    assert not store._mem


def test_empty_kg_returns_no_dense_hits(service, monkeypatch):
    monkeypatch.setenv("TRACECAG_CLOUD_EMBEDDINGS", "false")
    monkeypatch.setenv("V3_FORCE_HASH_EMBEDDINGS", "1")
    service.kg.get_concepts.return_value = {}
    assert service._semantic_retrieval("hotel") == []
    assert service.route_to_topics("hotel") == ([], 0.0)


@pytest.mark.asyncio
async def test_cloud_vector_never_reused_for_local_cards(service, monkeypatch):
    from api.models.v3_schemas import V3PipelineContext

    monkeypatch.setenv("TRACECAG_CLOUD_EMBEDDINGS", "true")
    monkeypatch.setenv("GEMINI_API_KEY", "mock")
    cloud = MagicMock()
    cloud.embed_content.return_value = {"embedding": [1.0] + [0.0] * 383}
    monkeypatch.setattr(embeddings, "import_generativeai", lambda: cloud)
    service.kg.get_topic_members.return_value = {"topic:hotel": ["topic:hotel"]}
    ctx = V3PipelineContext(user_input="hotel", session_id="s", user_id="u")
    bundle = await service.retrieve("hotel", [], ctx)
    assert bundle.routed_topics == ["topic:hotel"]
    assert ctx.query_vec is None


@pytest.mark.asyncio
async def test_concurrent_cold_queries_share_one_complete_index(service, monkeypatch):
    builds = []

    def encode(texts, *, allow_cloud=True, cache=False):
        if texts == ["hotel."]:
            builds.append(texts)
        return "test", np.ones((len(texts), 3), dtype=np.float32)

    monkeypatch.setattr(service.embedder, "encode_batch", encode)
    searches = await asyncio.gather(*(
        asyncio.to_thread(service._prepare_search, "hotel") for _ in range(10)
    ))
    assert len(builds) == 1
    assert all(search.index is searches[0].index for search in searches)


@pytest.mark.asyncio
async def test_redis_error_blocks_writes_but_release_preserves_http_result(caplog):
    store = idem.LexiIdempotencyStore()
    redis = AsyncMock()
    redis.eval.side_effect = idem.RedisError("private-key")
    claim = idem.IdempotencyClaim("private-key", "hash", "owner", redis)
    with pytest.raises(HTTPException) as renewal:
        await store.renew(claim)
    assert renewal.value.status_code == 503
    with pytest.raises(HTTPException) as publication:
        await store.finish(claim, {"answer": "ok"})
    assert publication.value.status_code == 503
    assert not await store.finish(claim)
    assert "lease release failed" in caplog.text
    assert "private-key" not in caplog.text


def test_catalogue_embeddings_survive_a_restart(monkeypatch, tmp_path):
    import numpy as np

    from api.services import embedding_service_v3 as embeddings

    calls = []

    class Model:
        def encode(self, texts, normalize_embeddings):
            calls.append(len(texts))
            return np.ones((len(texts), 4), dtype=np.float32) * len(calls)

    monkeypatch.setattr(embeddings, "_DISK_CACHE_DIR", tmp_path)
    service = embeddings.EmbeddingServiceV3()
    texts = ["a", "b", "c"]

    first = service._encode_local(Model(), texts, cache=True)
    again = service._encode_local(Model(), texts, cache=True)
    assert calls == [3] and np.array_equal(first, again)

    # A batch that did not ask for the cache must not replace the catalogue file.
    service._encode_local(Model(), ["a"] * 2000)
    again = service._encode_local(Model(), texts, cache=True)
    assert calls == [3, 2000] and np.array_equal(first, again)
    service._encode_local(Model(), ["a", "b", "changed"], cache=True)
    assert calls == [3, 2000, 3]
    assert len(list(tmp_path.glob("*.npy"))) == 1


def test_centrality_releases_the_graph_and_keeps_scores():
    from api.services.graph_analytics import GraphAnalyticsService

    class Result:
        rows = [("a", "b", "related"), ("b", "c", "related")]

        def has_next(self):
            return bool(self.rows)

        def get_next(self):
            return self.rows.pop(0)

    class Conn:
        def execute(self, _query):
            return Result()

    class KG:
        _conn = Conn()

        def get_concepts(self):
            return {c: {"title": c, "keywords": c} for c in "abc"}

    analytics = GraphAnalyticsService(KG())
    analytics.compute_centrality()

    assert analytics._nx_graph is None
    assert analytics.rank_concepts(["a", "b"])[0][0] == "b"
