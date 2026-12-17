"""The internal content lint: auth, the types it judges, and counts only."""
import json

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from api.routes import content_lint as route
from api.services import cefr_lexicon

URL = "/api/v1/internal/content-lint"
KEY = {"X-Admin-Api-Key": "secret-key"}


@pytest.fixture(autouse=True)
def small_lexicon(monkeypatch, tmp_path):
    path = tmp_path / "lex.jsonl"
    rows = [{"word": w, "cefr": "A1"} for w in ("i", "eat", "an", "apple", "the")] + [
        {"word": w, "cefr": "C2"} for w in ("ubiquitous", "ephemeral", "obfuscate")
    ]
    path.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    monkeypatch.setattr(cefr_lexicon, "LEXICON_PATH", path)
    monkeypatch.setenv("AI_ADMIN_API_KEY", "secret-key")
    cefr_lexicon._lexicon.cache_clear()
    yield
    cefr_lexicon._lexicon.cache_clear()


async def _post(body: dict, headers: dict = KEY):
    app = FastAPI()
    app.include_router(route.router)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.post(URL, json=body, headers=headers)


async def _results(*exercises: dict) -> list[dict]:
    response = await _post({"level": "A1", "exercises": list(exercises)})
    assert response.status_code == 200
    return response.json()["results"]


@pytest.mark.asyncio
async def test_requires_the_internal_key():
    body = {"level": "A1", "exercises": [{"ui_type": "multiple_choice"}]}
    assert (await _post(body, {})).status_code == 403


@pytest.mark.asyncio
async def test_a_typed_gap_passes_and_a_two_option_choice_does_not():
    typed, bare, short = await _results(
        {"ui_type": "fill_in_the_blank", "question": "I eat an {blank}. (It starts with 'ap'.)",
         "correct_answer": "apple"},
        {"ui_type": "fill_in_the_blank", "question": "I eat an {blank}.", "correct_answer": "apple"},
        {"ui_type": "multiple_choice", "question": "I eat an {blank}.", "options": ["apple", "the"],
         "correct_answer": "apple"},
    )
    assert typed == {"blocking": [], "warnings": []}
    assert bare["blocking"] == ["a typed gap needs options or the answer's first letters"]
    assert "needs 3 or 4 options" in short["blocking"]


@pytest.mark.asyncio
async def test_instruction_built_types_are_not_judged():
    spoken, pairs = await _results(
        {"ui_type": "speaking_repeat", "question": "I eat an apple.", "correct_answer": "I eat an apple."},
        {"ui_type": "match_word_to_meaning", "question": "ubiquitous ephemeral obfuscate", "correct_answer": "a:b"},
    )
    assert spoken == pairs == {"blocking": [], "warnings": []}


@pytest.mark.asyncio
async def test_hard_words_are_counted_never_named():
    [result] = await _results(
        {"ui_type": "multiple_choice", "question": "I eat the ubiquitous ephemeral obfuscate apple.",
         "options": ["i", "an", "the"], "correct_answer": "i"}
    )
    assert result["blocking"] == ["3 words above A1"]


@pytest.mark.asyncio
async def test_lesson_target_words_are_exempt_from_above_level_blocking():
    [result] = await _results(
        {
            "ui_type": "multiple_choice",
            "question": "I eat the {blank} ephemeral obfuscate apple.",
            "options": ["ubiquitous", "ephemeral", "obfuscate"],
            "correct_answer": "ubiquitous",
            "targets": ["ubiquitous", "ephemeral", "obfuscate"],
        }
    )
    assert result["blocking"] == []
