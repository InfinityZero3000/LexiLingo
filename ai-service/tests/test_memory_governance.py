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
