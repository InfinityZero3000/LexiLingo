"""Admin-approved prerequisite edges: internal routes, in-memory overlay, refresh. Never Kuzu."""
from unittest.mock import MagicMock, patch

import httpx
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from api.routes import kg_internal
from api.services import kg_approved_prerequisites as approved
from api.services.kg_service_v3 import KnowledgeGraphServiceV3

CONCEPTS = {
    "concept:grammar.articles": {"title": "Articles", "keywords": "a an the", "level": "A1"},
    "concept:grammar.plural": {"title": "Plural nouns", "keywords": "plural", "level": "A1"},
    "concept:grammar.tenses": {"title": "Past simple", "keywords": "ArticleLike", "level": "A2"},
}


def _kg(file_edges=None) -> KnowledgeGraphServiceV3:
    kg = KnowledgeGraphServiceV3.__new__(KnowledgeGraphServiceV3)
    kg._concepts_cache = dict(CONCEPTS)
    kg._prerequisites = {k: list(v) for k, v in (file_edges or {}).items()}
    kg._approved_prerequisites = {}
    kg._approved_version = ""
    kg._kg_content_version = "kg_content_vabc"
    return kg


def _client() -> AsyncClient:
    app = FastAPI()
    app.include_router(kg_internal.router)
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


KEY = {"X-Admin-Api-Key": "k"}


@pytest.fixture
def key(monkeypatch):
    monkeypatch.setenv("AI_ADMIN_API_KEY", "k")


@pytest.mark.asyncio
async def test_routes_need_the_shared_key(monkeypatch):
    monkeypatch.delenv("AI_ADMIN_API_KEY", raising=False)
    async with _client() as c:
        assert (await c.get("/api/v1/internal/kg/concepts", headers=KEY)).status_code == 503
    monkeypatch.setenv("AI_ADMIN_API_KEY", "k")
    async with _client() as c:
        for path in ("concepts", "file-prerequisites", "card-concepts"):
            assert (await c.get(f"/api/v1/internal/kg/{path}", headers={"X-Admin-Api-Key": "no"})).status_code == 403
            assert (await c.get(f"/api/v1/internal/kg/{path}")).status_code == 403


@pytest.mark.asyncio
async def test_concept_search_by_text_and_ids(key):
    kg = _kg()
    with patch.object(kg_internal, "get_kg_service", return_value=kg):
        async with _client() as c:
            by_title = (await c.get("/api/v1/internal/kg/concepts", params={"q": "PLURAL"}, headers=KEY)).json()
            by_keyword = (await c.get("/api/v1/internal/kg/concepts", params={"q": "articlelike"}, headers=KEY)).json()
            by_id = (await c.get("/api/v1/internal/kg/concepts", params={"q": "grammar.art"}, headers=KEY)).json()
            ids = (
                await c.get(
                    "/api/v1/internal/kg/concepts",
                    params={"ids": "concept:grammar.tenses,concept:missing,concept:grammar.articles"},
                    headers=KEY,
                )
            ).json()
            limited = (await c.get("/api/v1/internal/kg/concepts", params={"limit": 2}, headers=KEY)).json()
    assert by_title == [{"id": "concept:grammar.plural", "title": "Plural nouns", "level": "A1"}]
    assert [r["id"] for r in by_keyword] == ["concept:grammar.tenses"]
    assert [r["id"] for r in by_id] == ["concept:grammar.articles"]
    assert [r["id"] for r in ids] == ["concept:grammar.tenses", "concept:grammar.articles"]
    assert len(limited) == 2


@pytest.mark.asyncio
async def test_file_prerequisites_exclude_the_overlay_and_card_concepts_are_listed(key):
    kg = _kg({"concept:grammar.tenses": ["concept:grammar.plural"]})
    kg.set_approved_prerequisites([("concept:grammar.articles", "concept:grammar.tenses")], "v1")
    with patch.object(kg_internal, "get_kg_service", return_value=kg), patch.object(
        kg_internal, "card_concepts", return_value=frozenset({"concept:error.b", "concept:error.a"})
    ):
        async with _client() as c:
            edges = (await c.get("/api/v1/internal/kg/file-prerequisites", headers=KEY)).json()
            cards = (await c.get("/api/v1/internal/kg/card-concepts", headers=KEY)).json()
    assert edges == [{"prerequisite_id": "concept:grammar.plural", "dependent_id": "concept:grammar.tenses"}]
    assert cards == ["concept:error.a", "concept:error.b"]


def test_overlay_is_the_union_file_first_and_deduplicated():
    kg = _kg({"concept:grammar.tenses": ["concept:grammar.plural"]})
    kg.set_approved_prerequisites(
        [
            ("concept:grammar.plural", "concept:grammar.tenses"),
            ("concept:grammar.articles", "concept:grammar.tenses"),
            ("concept:grammar.articles", "concept:grammar.plural"),
        ],
        "v1",
    )
    got = kg.get_prerequisites(["concept:grammar.tenses", "concept:grammar.plural", "concept:grammar.articles"])
    assert got == {
        "concept:grammar.tenses": ["concept:grammar.plural", "concept:grammar.articles"],
        "concept:grammar.plural": ["concept:grammar.articles"],
    }
    assert kg.get_file_prerequisites() == {"concept:grammar.tenses": ["concept:grammar.plural"]}


def _response(body, status=200):
    return httpx.Response(status, json=body, request=httpx.Request("GET", "http://x"))


def _http(response=None, error=None):
    http = MagicMock(spec=httpx.AsyncClient)
    if error:
        http.get.side_effect = error
    else:
        http.get.return_value = response
    return http


@pytest.fixture
def token(monkeypatch):
    monkeypatch.setattr(approved.settings, "LEARNER_STATE_INTERNAL_TOKEN", "t" * 32)


@pytest.mark.asyncio
async def test_refresh_applies_the_backend_set_and_sends_service_headers(token):
    kg = _kg()
    http = MagicMock(spec=httpx.AsyncClient)

    async def get(url, headers=None):
        assert url.endswith("/kg/prerequisite-edges")
        assert headers["X-LexiLingo-Service-Token"] == "t" * 32
        assert "X-LexiLingo-Audience" in headers
        return _response({"version": "v9", "edges": [{"prerequisite_id": "a", "dependent_id": "b"}]})

    http.get.side_effect = get
    with patch.object(approved, "get_kg_service", return_value=kg):
        assert await approved.refresh_approved_prerequisites(http) is True
    assert kg._approved_prerequisites == {"b": ["a"]}
    assert kg.get_approved_prerequisites_version() == "v9"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "http",
    [
        _http(error=httpx.ConnectError("down")),
        _http(response=_response({}, 503)),
        _http(response=_response({"version": "x", "edges": [{"prerequisite_id": "a", "dependent_id": "a"}]})),
        _http(response=_response({"edges": []})),
    ],
)
async def test_refresh_keeps_the_old_map_on_any_error(token, http):
    kg = _kg()
    kg.set_approved_prerequisites([("a", "b")], "old")
    with patch.object(approved, "get_kg_service", return_value=kg):
        assert await approved.refresh_approved_prerequisites(http) is False
    assert kg._approved_prerequisites == {"b": ["a"]}
    assert kg.get_approved_prerequisites_version() == "old"


@pytest.mark.asyncio
async def test_refresh_without_a_token_does_nothing(monkeypatch):
    monkeypatch.setattr(approved.settings, "LEARNER_STATE_INTERNAL_TOKEN", "")
    http = _http(response=_response({"version": "v", "edges": []}))
    assert await approved.refresh_approved_prerequisites(http) is False
    http.get.assert_not_called()


@pytest.mark.asyncio
async def test_refresh_does_not_change_the_kg_content_version(token):
    kg = _kg()
    kg._conn = MagicMock()
    before = kg.get_kg_content_version()
    http = _http(response=_response({"version": "v", "edges": [{"prerequisite_id": "a", "dependent_id": "b"}]}))
    with patch.object(approved, "get_kg_service", return_value=kg):
        await approved.refresh_approved_prerequisites(http)
    assert kg.get_kg_content_version() == before == "kg_content_vabc"
    kg._conn.execute.assert_not_called()
