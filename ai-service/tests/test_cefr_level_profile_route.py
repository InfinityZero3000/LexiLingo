"""The internal CEFR profile endpoint: auth, bounds, and aggregates only."""
import json

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from api.routes import cefr_level_profile as route
from api.services import cefr_lexicon

URL = "/api/v1/internal/cefr-profile"


@pytest.fixture(autouse=True)
def small_lexicon(monkeypatch, tmp_path):
    path = tmp_path / "lex.jsonl"
    rows = [
        {"word": "apple", "variants": ["apple"], "cefr": "A1"},
        {"word": "walk", "variants": ["walk"], "cefr": "A2"},
        {"word": "ubiquitous", "variants": ["ubiquitous"], "cefr": "C2"},
    ]
    path.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    monkeypatch.setattr(cefr_lexicon, "LEXICON_PATH", path)
    cefr_lexicon._lexicon.cache_clear()
    yield
    cefr_lexicon._lexicon.cache_clear()


def _client() -> AsyncClient:
    app = FastAPI()
    app.include_router(route.router)
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


def _group(extra: dict[str, int] | None = None) -> dict[str, int]:
    group = {f"filler{chr(97 + i)}": 1 for i in range(12)}
    group.update({"apples": 3, "walking": 2, "ubiquitous": 1})
    group.update(extra or {})
    return group


@pytest.mark.asyncio
async def test_requires_the_internal_key(monkeypatch):
    monkeypatch.setenv("AI_ADMIN_API_KEY", "secret-key")
    async with _client() as client:
        missing = await client.post(URL, json={"groups": [_group()]})
        wrong = await client.post(URL, json={"groups": [_group()]}, headers={"X-Admin-Api-Key": "nope"})
        ok = await client.post(URL, json={"groups": [_group()]}, headers={"X-Admin-Api-Key": "secret-key"})
    assert missing.status_code == 403 and wrong.status_code == 403
    assert ok.status_code == 200


@pytest.mark.asyncio
async def test_returns_counts_per_level_and_no_words(monkeypatch):
    monkeypatch.setenv("AI_ADMIN_API_KEY", "k")
    group = _group()
    async with _client() as client:
        response = await client.post(URL, json={"groups": [group]}, headers={"X-Admin-Api-Key": "k"})
    body = response.json()
    profile = body["profiles"][0]
    assert profile["counts"] == {"A1": 3, "A2": 2, "B1": 0, "B2": 0, "C1": 0, "C2": 1}
    assert profile["unlisted"] == 12
    assert body["total"] == profile
    text = json.dumps(body)
    for word in ("apple", "walk", "ubiquitous", "filler"):
        assert word not in text


@pytest.mark.asyncio
async def test_a_group_too_small_to_hide_a_word_gets_no_profile_but_counts_in_the_total(monkeypatch):
    monkeypatch.setenv("AI_ADMIN_API_KEY", "k")
    async with _client() as client:
        response = await client.post(
            URL, json={"groups": [{"apple": 4}, _group()]}, headers={"X-Admin-Api-Key": "k"}
        )
    body = response.json()
    assert body["profiles"][0] is None and body["profiles"][1] is not None
    assert body["total"]["counts"]["A1"] == 4 + 3


@pytest.mark.asyncio
async def test_bounds(monkeypatch):
    monkeypatch.setenv("AI_ADMIN_API_KEY", "k")
    headers = {"X-Admin-Api-Key": "k"}
    too_big = {f"w{i}": 1 for i in range(route.MAX_WORDS_PER_GROUP + 1)}
    async with _client() as client:
        assert (await client.post(URL, json={"groups": [too_big]}, headers=headers)).status_code == 422
        assert (await client.post(URL, json={"groups": []}, headers=headers)).status_code == 422
        assert (await client.post(URL, json={"groups": [{"apple": 0}]}, headers=headers)).status_code == 422
        many = [_group() for _ in range(route.MAX_GROUPS + 1)]
        assert (await client.post(URL, json={"groups": many}, headers=headers)).status_code == 422


def test_no_route_returns_word_level_pairs():
    from api.main import app

    paths = [getattr(r, "path", "") for r in app.routes]
    assert not [p for p in paths if "lexicon" in p]
    assert route.ProfileResponse.model_fields.keys() == {"levels", "profiles", "total"}
