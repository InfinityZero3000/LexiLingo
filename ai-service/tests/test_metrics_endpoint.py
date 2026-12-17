from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.core.metrics import enable_metrics


def test_metrics_endpoint_reports_request_counts():
    app = FastAPI()

    @app.get("/hello")
    async def hello() -> dict:
        return {"ok": True}

    assert enable_metrics(app) is True
    client = TestClient(app)
    assert client.get("/hello").status_code == 200
    body = client.get("/metrics").text
    assert "http_request_duration_seconds" in body
    assert 'handler="/hello"' in body


def test_enable_metrics_never_raises(monkeypatch):
    import prometheus_fastapi_instrumentator as pfi

    def boom(*args, **kwargs):
        raise RuntimeError("broken")

    monkeypatch.setattr(pfi, "Instrumentator", boom)
    assert enable_metrics(FastAPI()) is False
