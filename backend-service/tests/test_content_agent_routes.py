import uuid
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException
from fastapi.routing import APIRoute
from pydantic import ValidationError

from app.core.dependencies import get_current_admin
from app.routes import content_agent as content_agent_routes
from app.schemas.content_agent import ContentAgentJobCreate, ContentAgentSuggestWords

router = content_agent_routes.router


def _dependency_calls(route: APIRoute) -> set:
    calls = set()
    pending = list(route.dependant.dependencies)
    while pending:
        dependency = pending.pop()
        if dependency.call is not None:
            calls.add(dependency.call)
        pending.extend(dependency.dependencies)
    return calls


def test_every_content_agent_route_requires_admin():
    routes = [route for route in router.routes if isinstance(route, APIRoute)]

    assert routes
    for route in routes:
        assert get_current_admin in _dependency_calls(route), route.path


async def test_cancel_locks_job_commits_and_revokes_worker(monkeypatch):
    job = SimpleNamespace(
        id=uuid.uuid4(),
        status="generating",
        celery_task_id="celery-task-1",
    )
    admin = SimpleNamespace(id=uuid.uuid4(), role_level=2)
    calls = {"locked": False, "commits": 0, "revoked": None}

    class FakeSession:
        async def commit(self):
            calls["commits"] += 1

    async def fake_get_job(_db, job_id, *, lock=False):
        assert job_id == job.id
        calls["locked"] = lock
        return job

    async def fake_cancel(_db, target):
        target.status = "cancelled"
        return target

    def fake_revoke(task_id, *, terminate):
        calls["revoked"] = (task_id, terminate)

    monkeypatch.setattr(content_agent_routes, "_get_job_or_404", fake_get_job)
    monkeypatch.setattr(
        content_agent_routes.ContentAgentJobService,
        "cancel",
        fake_cancel,
    )
    monkeypatch.setattr(content_agent_routes, "_audit", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        content_agent_routes,
        "_job_response",
        lambda target: {"id": str(target.id), "status": target.status},
    )
    monkeypatch.setattr(
        content_agent_routes.celery_app,
        "control",
        SimpleNamespace(revoke=fake_revoke),
        raising=False,
    )

    response = await content_agent_routes.cancel_job(
        job.id,
        db=FakeSession(),
        admin=admin,
    )

    assert response.data["status"] == "cancelled"
    assert calls == {
        "locked": True,
        "commits": 1,
        "revoked": ("celery-task-1", False),
    }


async def test_source_catalog_route_returns_validated_active_snapshots(monkeypatch):
    monkeypatch.setattr(content_agent_routes, "_require_enabled", lambda: None)
    monkeypatch.setattr(content_agent_routes, "ContentAgentClient", lambda: object())

    async def fake_catalog(_client):
        return [
            {
                "source_id": "oewn",
                "source_name": "oewn",
                "source_version": "2025",
                "snapshot_id": "oewn:2025:" + ("a" * 64),
                "official_url": "https://en-word.net/static/english-wordnet-2025.xml.gz",
                "license_id": "CC-BY-4.0",
                "license_url": "https://creativecommons.org/licenses/by/4.0/",
                "attribution_text": "Open English WordNet 2025",
                "retrieved_at": "2026-06-15T00:00:00Z",
                "raw_checksum": "a" * 64,
                "normalized_sha256": "b" * 64,
                "normalized_bytes": 100,
                "record_checksum_root": "c" * 64,
                "adapter_version": 1,
                "record_count": 100,
                "status": "active",
                "enabled": True,
            }
        ]

    monkeypatch.setattr(content_agent_routes, "get_source_catalog", fake_catalog)

    response = await content_agent_routes.list_sources(
        _=SimpleNamespace(id=uuid.uuid4())
    )

    assert response.data[0].source_id == "oewn"
    assert response.data[0].status == "active"


@pytest.mark.parametrize(
    "extra,message",
    [
        ({"topic_focus": ["phỏng vấn"]}, "written in English"),
        ({"word_list": ["job"], "levels": ["A1", "A2"]}, "exactly one CEFR level"),
    ],
)
def test_job_inputs_the_generator_cannot_honour_are_refused(extra, message):
    with pytest.raises(ValidationError, match=message):
        ContentAgentJobCreate(**{"levels": ["A1"], **extra})


async def test_suggest_words_pins_sources_and_passes_ai_refusals_through(monkeypatch):
    sent = {}

    async def fake_pin(sources):
        return sources, [
            {"source_id": "cefr_j", "source_version": "1", "snapshot_id": "s", "extra": 1}
        ]

    class FakeClient:
        async def suggest_words(self, payload):
            sent.update(payload)
            if payload["level"] == "C2":
                request = httpx.Request("POST", "https://ai.internal")
                response = httpx.Response(
                    422, request=request, json={"detail": "no C2 words"}
                )
                raise httpx.HTTPStatusError("x", request=request, response=response)
            return {"words": [{"word": "job"}], "available": 1}

    monkeypatch.setattr(content_agent_routes, "_require_enabled", lambda: None)
    monkeypatch.setattr(content_agent_routes, "_pin_sources", fake_pin)
    monkeypatch.setattr(content_agent_routes, "ContentAgentClient", FakeClient)

    async def call(level):
        return await content_agent_routes.suggest_words(
            ContentAgentSuggestWords(
                level=level, sources=["cefr_j"], topic_focus=["work"], count=5
            ),
            db=None,
            admin=SimpleNamespace(id=uuid.uuid4()),
        )

    assert (await call("B1")).data["words"] == [{"word": "job"}]
    assert sent["snapshots"] == [
        {"source_id": "cefr_j", "source_version": "1", "snapshot_id": "s"}
    ]
    with pytest.raises(HTTPException) as refused:
        await call("C2")
    assert (refused.value.status_code, refused.value.detail) == (422, "no C2 words")


def test_suggest_words_schema_accepts_empty_topic_focus():
    payload = ContentAgentSuggestWords(level="C1", sources=["cefr_j"], count=120)
    assert payload.topic_focus == []
