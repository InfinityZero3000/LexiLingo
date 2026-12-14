"""Live catalogue revision, external dictionary boundary and background media refresh."""

from unittest.mock import AsyncMock, patch

import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.models.vocabulary import DifficultyLevel, PartOfSpeech, VocabularyItem
from app.services import vocabulary_audio as audio
from app.tasks import vocabulary_enrichment as jobs

URL = "https://api.dictionaryapi.dev/media/pronunciations/en/apple-us.mp3"
SOURCE = "https://commons.wikimedia.org/wiki/File:Apple.ogg"
LICENSE = "https://creativecommons.org/licenses/by/3.0/"


def _entry():
    return {
        "word": "apple",
        "meanings": [{"partOfSpeech": "noun", "definitions": [{"definition": "A fruit"}]}],
        "phonetics": [
            {
                "text": "/ˈæp.əl/",
                "audio": URL,
                "sourceUrl": SOURCE,
                "license": {"name": "BY 3.0", "url": LICENSE},
            }
        ],
    }


def _item():
    return VocabularyItem(
        word="apple",
        definition="A fruit",
        part_of_speech=PartOfSpeech.NOUN,
        difficulty_level=DifficultyLevel.A1,
        translation={"vi": "quả táo", "examples": ["An apple a day."]},
    )


def test_match_headword_and_part_before_using_media():
    assert not audio.parse_entry("pear", [_entry()], "noun")
    assert not audio.parse_entry("apple", [_entry()], "verb")
    match = audio.parse_entry("apple", [_entry()], "noun")
    assert match["audio_url"] == URL
    assert match["audio_credit"] == {
        "source": SOURCE,
        "license": "BY 3.0",
        "license_url": LICENSE,
    }


@pytest.mark.parametrize(
    "change",
    [
        {"audio": URL.replace("dev/", "dev.example.org/")},
        {"audio": URL.replace("https:", "http:")},
        {"audio": URL + "?redirect=elsewhere"},
        {"sourceUrl": "https://example.org/"},
        {"license": {}},
    ],
)
def test_reject_untrusted_or_unattributed_audio(change):
    entry = _entry()
    entry["phonetics"][0].update(change)
    match = audio.parse_entry("apple", [entry], "noun")
    assert "audio_url" not in match
    assert "audio_credit" not in match


@pytest.mark.asyncio
async def test_lookup_ignores_bad_input_and_invalid_responses():
    responses = iter(
        [
            httpx.Response(404),
            httpx.Response(200, content=b"not JSON"),
            httpx.Response(200, content=b" " * 512001 + b"[]"),
            httpx.Response(200, json=[_entry()]),
        ]
    )

    def handler(request):
        assert str(request.url) == audio.BASE + "apple"
        return next(responses)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert not await audio.lookup(client, "../apple")
        for _ in range(3):
            assert not await audio.lookup(client, "apple")
        assert (await audio.lookup(client, "apple"))["audio_url"] == URL


@pytest.mark.asyncio
async def test_revision_tracks_create_translate_media_and_delete(async_client, db_session):
    async def revision():
        response = await async_client.get("/api/v1/vocabulary/items/revision")
        assert response.status_code == 200
        assert "no-store" in response.headers["cache-control"]
        assert set(response.json()) == {"revision"}
        return response.json()["revision"]

    initial = await revision()
    item = _item()
    item.pronunciation = "curated"
    db_session.add(item)
    await db_session.commit()
    created = await revision()
    assert created != initial
    item.translation = {**item.translation, "fr": "pomme"}
    await db_session.commit()
    translated = await revision()
    assert translated != created

    data = audio.parse_entry("apple", [_entry()], "noun")
    assert not await audio.save_media(db_session, item.id, "pear", "noun", data)
    assert await audio.save_media(db_session, item.id, "apple", "noun", data)
    changed = await revision()
    assert changed != translated
    assert item.pronunciation == "curated"
    assert item.translation["fr"] == "pomme"
    assert item.translation["examples"] == ["An apple a day."]
    assert item.audio_url == URL
    assert not await audio.save_media(db_session, item.id, "apple", "noun", data)
    assert await revision() == changed
    await db_session.delete(item)
    await db_session.commit()
    assert await revision() != changed


def test_audio_job_opt_out(monkeypatch):
    monkeypatch.setattr(jobs.settings, "VOCAB_AUDIO_ENABLED", False)
    assert jobs.fetch_missing_audio.run() == {"status": "disabled"}


@pytest.mark.asyncio
async def test_audio_batch_defers_on_http_error(db_engine, db_session, monkeypatch):
    pear = _item()
    pear.word = "pear"
    db_session.add_all([_item(), pear])
    await db_session.commit()
    redis = AsyncMock()
    redis.get.return_value = None
    redis.set.return_value = True
    lookup = AsyncMock(side_effect=httpx.ReadTimeout("timeout"))
    monkeypatch.setattr(audio, "lookup", lookup)
    monkeypatch.setattr(jobs, "AsyncSessionLocal", async_sessionmaker(db_engine))
    monkeypatch.setattr(jobs, "close_db", AsyncMock())
    with patch("redis.asyncio.Redis.from_url", return_value=redis):
        result = await jobs._audio_batch()
    lookup.assert_awaited_once()
    assert result["changed"] == 0
    redis.aclose.assert_awaited_once()


@pytest.mark.asyncio
async def test_catalog_repeat_preserves_admin_edits_and_other_senses(db_session):
    from scripts.sync_vocabulary import eligible, upsert

    row = dict(
        word="apple",
        pos="noun",
        definition="A fruit",
        level="A1",
        source="deck",
        vi="quả táo",
        es="manzana",
        fr="pomme",
        ja="リンゴ",
        zh="苹果",
        ko="사과",
    )
    assert not eligible(dict(row, word="a.m."))
    assert not eligible(dict(row, pos=""))
    assert not eligible(dict(row, definition="n/a"))
    status, item_id = await upsert(db_session, row)
    assert status == "created"
    assert await upsert(db_session, row) == ("unchanged", item_id)
    item = await db_session.get(VocabularyItem, item_id)
    assert item.translation["ja"] == "リンゴ"
    item.translation = {"fr": "une pomme", "examples": ["An apple."]}
    await db_session.commit()
    assert await upsert(db_session, row) == ("updated", item_id)
    assert item.translation["fr"] == "une pomme"
    assert item.translation["examples"] == ["An apple."]
    item.definition = "A different sense"
    item.translation = {"vi": "edited"}
    await db_session.commit()
    assert await upsert(db_session, row) == ("conflict", None)
    assert item.translation == {"vi": "edited"}


@pytest.mark.asyncio
async def test_wikimedia_metadata_resolves_to_fixed_host():
    info = {
        "url": "https://upload.wikimedia.org/wikipedia/commons/b/bd/En-us-water.ogg?utm_source=test",
        "extmetadata": {"Artist": {"value": "<a>Artist</a>"}},
    }
    data = {
        "audio_url": URL,
        "audio_credit": {"source": "https://commons.wikimedia.org/w/index.php?curid=123"},
    }

    def handler(request):
        assert request.url.host == "commons.wikimedia.org"
        return httpx.Response(200, json={"query": {"pages": {"123": {"imageinfo": [info]}}}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await audio.prefer_commons(client, data)
        assert result["audio_url"].endswith("/transcoded/b/bd/En-us-water.ogg/En-us-water.ogg.mp3")
        assert result["audio_credit"]["artist"] == "Artist"
        info["url"] = "https://evil.example/wikipedia/commons/b/bd/En-us-water.ogg"
        assert await audio.prefer_commons(client, data) == data


def test_deck_sense_and_locale_checks():
    from scripts.sync_vocabulary import eligible
    from scripts.vocabulary_sources import _deck_pos

    options = {"verb": "A2", "noun": "B1"}
    assert _deck_pos("a document or other material", options) == "noun"
    assert _deck_pos("to move quickly on foot", options) == "verb"
    assert not _deck_pos("a requirement or necessity", {"verb": "A2"})
    assert not _deck_pos("one movement of the foot", options)
    assert not eligible(dict(word="harm", pos="noun", level="B1", definition="Harm"))


@pytest.mark.asyncio
async def test_translation_discards_stale_meaning(db_session, monkeypatch):
    from sqlalchemy import update

    from app.services import vocabulary_translation as vt

    item = _item()
    db_session.add(item)
    await db_session.commit()

    async def reply_after_edit(client, rows):
        await db_session.execute(
            update(VocabularyItem)
            .where(VocabularyItem.id == item.id)
            .values(definition="A company")
        )
        await db_session.commit()
        return {str(item.id): {"gloss": {"fr": "pomme"}}}

    monkeypatch.setattr(vt, "request_translations", reply_after_edit)
    outcome = await vt.enrich_item(db_session, item.id, client=object())
    assert outcome.gaps == ["sense_changed"]
    await db_session.refresh(item)
    assert item.definition == "A company"
    assert "fr" not in item.translation
