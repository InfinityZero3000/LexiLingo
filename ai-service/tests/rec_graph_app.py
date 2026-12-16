"""Local cross-service fixture. Uses the real protected endpoint and compiled graph.

From ai-service, set AI_ADMIN_API_KEY to the backend test key and run
ENVIRONMENT=development LEARNER_STATE_MODE=off venv/bin/python -m uvicorn \
    tests.rec_graph_app:app --host 127.0.0.1 --port 55472
"""

import os
from contextlib import asynccontextmanager
from unittest.mock import patch

from fastapi import FastAPI

from api.routes.recommendations import router
from api.services.rec_graph import nodes


class FixedGateway:
    async def invoke(self, model, task, params):
        assert (model, task) == ("minilm", "similarity")
        return {
            "success": True,
            "data": [{"text": text, "score": 0.5} for text in params["candidates"]],
        }


@asynccontextmanager
async def lifespan(app: FastAPI):
    cache = {}

    async def read(key):
        return cache.get(key)

    async def write(key, value, ttl_seconds):
        cache[key] = value

    real = os.getenv("RECSYS_REAL_MINILM") == "1"
    if real:
        from api.services.gateway_setup import _register_minilm
        from api.services.model_gateway import ModelGateway

        gateway = ModelGateway(enable_auto_unload=False)
        await _register_minilm(gateway)
        await gateway._ensure_loaded("minilm")
        if gateway._models["minilm"].instance.model is None:
            raise RuntimeError("RECSYS_REAL_MINILM requires local model weights")
    else:
        gateway = FixedGateway()

    with (
        patch.object(nodes, "_cache_get", read),
        patch.object(nodes, "_cache_set", write),
        patch.object(nodes, "get_model_gateway", return_value=gateway),
    ):
        try:
            yield
        finally:
            if real:
                await gateway.shutdown()


app = FastAPI(lifespan=lifespan)
app.include_router(router)
