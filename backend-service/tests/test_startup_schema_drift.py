"""Drift found at startup reaches the error mail, which is recorded through Redis."""

from app import main
from app.core.redis import RedisClient
from app.services import learner_state_outbox, ops_errors, schema_drift


async def test_drift_is_recorded_once_redis_is_connected(monkeypatch):
    calls = []

    async def connect(*_args, **_kwargs):
        calls.append("redis")

    async def drift(_engine):
        return {"issues": [{"kind": "undeclared_required", "table": "t", "detail": "c"}]}

    async def record(**fields):
        calls.append(fields["message"])
        return True

    async def nothing(*_args, **_kwargs):
        return None

    monkeypatch.setattr(RedisClient, "connect", connect)
    monkeypatch.setattr(schema_drift, "check_schema_drift", drift)
    monkeypatch.setattr(ops_errors, "record_error", record)
    monkeypatch.setattr(main, "init_db", nothing)
    monkeypatch.setattr(learner_state_outbox, "start_learner_state_outbox_worker", lambda: None)
    monkeypatch.setattr(learner_state_outbox, "stop_learner_state_outbox_worker", nothing)
    async with main.lifespan(main.app):
        pass
    assert calls == ["redis", "undeclared_required t c"]
