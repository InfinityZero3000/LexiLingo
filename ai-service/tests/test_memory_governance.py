"""Tests for AI service memory governance (ModelGateway eviction, Kuzu cap, shared embedder)."""

import asyncio
import sys
import types
from datetime import datetime, timedelta
from unittest.mock import MagicMock

from api.services.embedding_service_v3 import _SHARED_MODELS, EmbeddingServiceV3
from api.services.kg_service_v3 import _kuzu_buffer_pool_bytes
from api.services.model_gateway import ModelGateway, ModelPriority, ModelStatus


def test_kuzu_buffer_pool_bytes_default_and_env(monkeypatch):
    monkeypatch.delenv("KUZU_BUFFER_POOL_MB", raising=False)
    assert _kuzu_buffer_pool_bytes() == 128 * 1024 * 1024

    monkeypatch.setenv("KUZU_BUFFER_POOL_MB", "64")
    assert _kuzu_buffer_pool_bytes() == 64 * 1024 * 1024

    monkeypatch.setenv("KUZU_BUFFER_POOL_MB", "8")
    assert _kuzu_buffer_pool_bytes() == 32 * 1024 * 1024

    monkeypatch.setenv("KUZU_BUFFER_POOL_MB", "invalid")
    assert _kuzu_buffer_pool_bytes() == 128 * 1024 * 1024


def test_model_gateway_frees_lowest_priority_first():
    async def _run():
        gw = ModelGateway(max_memory_mb=1536, enable_auto_unload=False)
        unloaded: list[str] = []

        async def _noop_load():
            return object()

        def _make_unload(name: str):
            async def _unload(_inst):
                unloaded.append(name)

            return _unload

        now = datetime.now()
        for name, prio, mem, age_s in [
            ("critical_chat", ModelPriority.CRITICAL, 500, 1000),
            ("high_fallback", ModelPriority.HIGH, 200, 500),
            ("normal_embed", ModelPriority.NORMAL, 350, 300),
            ("low_hubert", ModelPriority.LOW, 1200, 100),
        ]:
            gw.register(
                name=name,
                model_type="test",
                loader_fn=_noop_load,
                unloader_fn=_make_unload(name),
                estimated_memory_mb=mem,
                priority=prio,
            )
            gw._models[name].status = ModelStatus.READY
            gw._models[name].instance = object()
            gw._models[name].last_used = now - timedelta(seconds=age_s)

        await gw._free_memory(1000)
        assert unloaded == ["low_hubert"]
        assert gw._models["critical_chat"].status == ModelStatus.READY
        assert gw._models["high_fallback"].status == ModelStatus.READY

    asyncio.run(_run())


def test_embedding_service_v3_shares_loaded_model(monkeypatch):
    _SHARED_MODELS.clear()
    fake_model = MagicMock(name="SentenceTransformer")
    ctor = MagicMock(return_value=fake_model)
    fake_mod = types.ModuleType("sentence_transformers")
    fake_mod.SentenceTransformer = ctor
    monkeypatch.setitem(sys.modules, "sentence_transformers", fake_mod)

    svc_a = EmbeddingServiceV3()
    svc_b = EmbeddingServiceV3()
    monkeypatch.setattr(svc_a, "_should_force_fallback", lambda: (False, None))
    monkeypatch.setattr(svc_b, "_should_force_fallback", lambda: (False, None))

    m1 = svc_a._load_model()
    m2 = svc_b._load_model()
    assert m1 is fake_model
    assert m2 is fake_model
    ctor.assert_called_once()
    _SHARED_MODELS.clear()


def _gateway_with(models, *, max_memory_mb=1400, process_limit_mb=None):
    gw = ModelGateway(max_memory_mb=max_memory_mb, enable_auto_unload=False)
    gw.process_limit_mb = process_limit_mb
    unloaded: list[str] = []

    async def _load():
        return object()

    def _unloader(name):
        async def _unload(_inst):
            unloaded.append(name)

        return _unload

    now = datetime.now()
    for name, prio, mem in models:
        gw.register(
            name=name,
            model_type="test",
            loader_fn=_load,
            unloader_fn=_unloader(name),
            estimated_memory_mb=mem,
            priority=prio,
        )
        info = gw._models[name]
        info.status = ModelStatus.READY
        info.instance = object()
        info.last_used = now
    return gw, unloaded


def test_model_budget_ignores_process_rss(monkeypatch):
    gw, unloaded = _gateway_with(
        [("hubert", ModelPriority.LOW, 1200), ("piper", ModelPriority.NORMAL, 100)]
    )
    monkeypatch.setattr(gw, "_get_used_memory_mb", lambda: 5000)

    asyncio.run(gw._enforce_memory())

    assert unloaded == []


def test_model_budget_evicts_lowest_priority_when_models_exceed_it():
    gw, unloaded = _gateway_with(
        [("hubert", ModelPriority.LOW, 1200), ("minilm", ModelPriority.NORMAL, 350)]
    )

    asyncio.run(gw._enforce_memory())

    assert unloaded == ["hubert"]


def test_zero_estimate_models_are_never_evicted_for_memory():
    gw, unloaded = _gateway_with(
        [("shared", ModelPriority.LOW, 0), ("hubert", ModelPriority.NORMAL, 1500)]
    )

    asyncio.run(gw._enforce_memory())

    assert unloaded == ["hubert"]


def test_loading_a_model_frees_budget_instead_of_comparing_rss(monkeypatch):
    gw, unloaded = _gateway_with([("hubert", ModelPriority.LOW, 1200)])
    monkeypatch.setattr(gw, "_get_used_memory_mb", lambda: 5000)

    async def _load():
        return object()

    gw.register(
        name="big",
        model_type="test",
        loader_fn=_load,
        estimated_memory_mb=350,
        priority=ModelPriority.NORMAL,
    )
    asyncio.run(gw._ensure_loaded("big"))

    assert unloaded == ["hubert"]
    assert gw._models["big"].status == ModelStatus.READY


def test_process_guard_trims_heap_before_evicting(monkeypatch):
    from api.services import model_gateway

    gw, unloaded = _gateway_with(
        [("hubert", ModelPriority.LOW, 600)], process_limit_mb=1000
    )
    reads = iter([1500, 900])
    monkeypatch.setattr(gw, "_get_used_memory_mb", lambda: next(reads))
    trims: list[int] = []
    monkeypatch.setattr(model_gateway, "release_heap", lambda: trims.append(1))

    asyncio.run(gw._enforce_memory())

    assert trims == [1]
    assert unloaded == []


def test_process_guard_evicts_when_trim_is_not_enough_and_warns_once(
    monkeypatch, caplog
):
    from api.services import model_gateway

    gw, unloaded = _gateway_with(
        [("hubert", ModelPriority.LOW, 600), ("piper", ModelPriority.NORMAL, 100)],
        process_limit_mb=1000,
    )
    monkeypatch.setattr(gw, "_get_used_memory_mb", lambda: 1500)
    monkeypatch.setattr(model_gateway, "release_heap", lambda: None)

    with caplog.at_level("WARNING", logger="api.services.model_gateway"):
        asyncio.run(gw._enforce_memory())
        asyncio.run(gw._enforce_memory())
        asyncio.run(gw._enforce_memory())

    assert unloaded == ["hubert", "piper"]
    guard_warnings = [
        r for r in caplog.records if r.levelname == "WARNING" and "guard" in r.getMessage()
    ]
    assert len(guard_warnings) == 1


def test_cgroup_limit_reads_v2_v1_and_unlimited(tmp_path):
    from api.services.model_gateway import _cgroup_limit_mb

    v2 = tmp_path / "memory.max"
    v2.write_text("2147483648\n")
    assert _cgroup_limit_mb((str(v2),)) == 2048

    v2.write_text("max\n")
    assert _cgroup_limit_mb((str(v2),)) is None

    v1 = tmp_path / "limit_in_bytes"
    v1.write_text("9223372036854771712\n")
    assert _cgroup_limit_mb((str(tmp_path / "missing"), str(v1))) is None


def test_process_limit_override_beats_cgroup(monkeypatch):
    from api.services.model_gateway import _process_limit_mb

    monkeypatch.setenv("PROCESS_MEMORY_LIMIT_MB", "1234")
    assert _process_limit_mb() == 1234


def test_minilm_handler_reuses_the_shared_model_and_unload_keeps_it(monkeypatch):
    from api.services.handlers.minilm_handler import MiniLMConfig, MiniLMHandler

    _SHARED_MODELS.clear()
    fake_model = MagicMock(name="SentenceTransformer")
    ctor = MagicMock(return_value=fake_model)
    fake_mod = types.ModuleType("sentence_transformers")
    fake_mod.SentenceTransformer = ctor
    monkeypatch.setitem(sys.modules, "sentence_transformers", fake_mod)

    svc = EmbeddingServiceV3()
    monkeypatch.setattr(svc, "_should_force_fallback", lambda: (False, None))
    assert svc._load_model() is fake_model

    handler = MiniLMHandler(MiniLMConfig(model_id=svc._model_name, device=svc._device))

    async def _cycle():
        await handler.load()
        assert handler.model is fake_model
        await handler.unload()
        assert handler.model is None
        await handler.load()
        assert handler.model is fake_model

    asyncio.run(_cycle())

    ctor.assert_called_once()
    assert list(_SHARED_MODELS.values()) == [fake_model]
    _SHARED_MODELS.clear()


def test_minilm_similarity_encodes_each_candidate_once(monkeypatch):
    import numpy as np

    from api.services.handlers import minilm_handler
    from api.services.handlers.minilm_handler import MiniLMConfig, MiniLMHandler

    minilm_handler._vector_cache.clear()
    handler = MiniLMHandler(MiniLMConfig(model_id="test-model"))
    handler._loaded = True
    handler._fallback_mode = False
    handler.model = object()
    encoded: list[list[str]] = []

    async def _encode(texts, normalize=None):
        texts = [texts] if isinstance(texts, str) else texts
        encoded.append(list(texts))
        return np.array(
            [[1.0, 0.0] if "grammar" in t else [0.0, 1.0] for t in texts],
            dtype=np.float32,
        )

    monkeypatch.setattr(handler, "encode", _encode)
    pool = ["grammar one", "vocab two", "grammar three"]

    first = asyncio.run(handler.similarity("grammar", pool))
    second = asyncio.run(handler.similarity("grammar", pool + ["vocab four"]))

    assert encoded == [["grammar"], pool, ["grammar"], ["vocab four"]]
    assert [r["text"] for r in first[:2]] == ["grammar one", "grammar three"]
    assert {r["text"] for r in second} == set(pool + ["vocab four"])
    minilm_handler._vector_cache.clear()


def test_minilm_vector_cache_is_bounded_even_for_one_oversized_request(monkeypatch):
    import numpy as np

    from api.services.handlers import minilm_handler
    from api.services.handlers.minilm_handler import MiniLMConfig, MiniLMHandler

    minilm_handler._vector_cache.clear()
    monkeypatch.setattr(minilm_handler, "_VECTOR_CACHE_MAX", 3)
    handler = MiniLMHandler(MiniLMConfig(model_id="test-model"))
    handler._loaded = True
    handler.model = object()

    async def _encode(texts, normalize=None):
        texts = [texts] if isinstance(texts, str) else texts
        return np.ones((len(texts), 2), dtype=np.float32)

    monkeypatch.setattr(handler, "encode", _encode)
    pool = [f"item {i}" for i in range(10)]

    rows = asyncio.run(handler.similarity("q", pool))

    assert len(rows) == 10
    assert len(minilm_handler._vector_cache) == 3
    minilm_handler._vector_cache.clear()


def test_minilm_concurrent_cold_requests_encode_the_catalog_once(monkeypatch):
    import numpy as np

    from api.services.handlers import minilm_handler
    from api.services.handlers.minilm_handler import MiniLMConfig, MiniLMHandler

    minilm_handler._vector_cache.clear()
    handler = MiniLMHandler(MiniLMConfig(model_id="test-model"))
    handler._loaded = True
    handler.model = object()
    candidate_batches: list[list[str]] = []

    async def _encode(texts, normalize=None):
        texts = [texts] if isinstance(texts, str) else texts
        if len(texts) > 1:
            candidate_batches.append(list(texts))
        await asyncio.sleep(0.05)
        return np.ones((len(texts), 2), dtype=np.float32)

    monkeypatch.setattr(handler, "encode", _encode)
    pool = [f"item {i}" for i in range(20)]

    async def _burst():
        return await asyncio.gather(*(handler.similarity(f"q{i}", pool) for i in range(8)))

    results = asyncio.run(_burst())

    assert candidate_batches == [pool]
    assert all(len(r) == 20 for r in results)
    minilm_handler._vector_cache.clear()


def test_minilm_overlong_texts_are_encoded_but_never_kept(monkeypatch):
    import numpy as np

    from api.services.handlers import minilm_handler
    from api.services.handlers.minilm_handler import MiniLMConfig, MiniLMHandler

    minilm_handler._vector_cache.clear()
    handler = MiniLMHandler(MiniLMConfig(model_id="test-model"))
    handler._loaded = True
    handler.model = object()

    async def _encode(texts, normalize=None):
        texts = [texts] if isinstance(texts, str) else texts
        return np.ones((len(texts), 2), dtype=np.float32)

    monkeypatch.setattr(handler, "encode", _encode)
    huge = "x" * (minilm_handler._VECTOR_KEY_MAX_CHARS + 1)

    rows = asyncio.run(handler.similarity("q", ["short", huge]))

    assert len(rows) == 2
    assert [k[1] for k in minilm_handler._vector_cache] == ["short"]
    minilm_handler._vector_cache.clear()


def test_minilm_failed_encode_does_not_wedge_later_requests(monkeypatch):
    import numpy as np

    from api.services.handlers import minilm_handler
    from api.services.handlers.minilm_handler import MiniLMConfig, MiniLMHandler

    minilm_handler._vector_cache.clear()
    handler = MiniLMHandler(MiniLMConfig(model_id="test-model"))
    handler._loaded = True
    handler.model = object()
    calls = {"n": 0}

    async def _encode(texts, normalize=None):
        texts = [texts] if isinstance(texts, str) else texts
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("encoder died")
        return np.ones((len(texts), 2), dtype=np.float32)

    monkeypatch.setattr(handler, "encode", _encode)

    async def _run():
        try:
            await handler.similarity("q", ["a", "b"])
        except RuntimeError:
            pass
        return await asyncio.wait_for(handler.similarity("q", ["a", "b"]), timeout=2)

    assert len(asyncio.run(_run())) == 2
    minilm_handler._vector_cache.clear()
