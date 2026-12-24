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


LOCALES = ("vi", "es", "fr", "ja", "ko", "zh")


def full_row(word, definition, **over):
    """A deck row with every field the import gate requires."""
    return {
        "word": word, "pos": "noun", "level": "A2", "source": "deck", "definition": definition,
        "pronunciation": "/peə/", "examples": [f"A ripe {word}."],
        "vi": "quả lê", "es": "pera", "fr": "poire", "ja": "梨", "ko": "배", "zh": "梨",
        "definitions": {"vi": "một loại quả ngọt", "es": "una fruta dulce", "fr": "un fruit sucré",
                        "ja": "甘い果物", "ko": "달콤한 과일", "zh": "一种甜水果"},
        **over,
    }


@pytest.mark.asyncio
async def test_catalog_repeat_preserves_admin_edits_and_other_senses(db_session):
    from scripts.sync_vocabulary import eligible, upsert

    row = full_row(
        "apple", "A fruit", vi="quả táo", es="manzana", fr="pomme", ja="リンゴ", zh="苹果", ko="사과"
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
async def test_only_complete_rows_are_imported_and_one_sense_gets_one_card(db_session):
    from app.services.vocabulary_import_gate import import_gaps
    from scripts.sync_vocabulary import upsert

    row = full_row("pear", "A sweet fruit")
    assert import_gaps(row) == []
    _, item_id = await upsert(db_session, row)
    item = await db_session.get(VocabularyItem, item_id)
    assert item.translation["definitions"]["ja"] == "甘い果物"
    assert item.translation["examples"] == ["A ripe pear."]

    thin = dict(full_row("plum", "A purple fruit"), definitions={}, ja="", pronunciation="")
    assert set(import_gaps(thin)) == {"pronunciation", "gloss.ja", *(f"definition.{k}" for k in LOCALES)}
    assert await upsert(db_session, thin) == ("incomplete", None)
    assert import_gaps(dict(row, pos="", level="Z9")) == ["pos", "level"]

    # The same definition under another part of speech is the card that already exists.
    assert await upsert(db_session, dict(row, pos="verb")) == ("duplicate_sense", None)


def test_deck_enrichment_merges_only_valid_answers(tmp_path, monkeypatch):
    import json

    from scripts import enrich_vocabulary_deck as enrich

    gloss = dict(vi="kéo lê", es="arrastrar", fr="traîner", ja="引きずる", ko="끌다", zh="拖")
    deck = [
        {"word": "issue", "definition": "An issue is a topic.", "index": 1, "tags": "society",
         "translation": dict(gloss, en="a problem to deal with", vi="An issue is a topic.")},
        {"word": "on", "index": 2, "translation": dict(gloss, en="at a position")},
    ]
    cards = [
        dict(word=w, pos="verb", level="B1", definition="to pull with force", source="kaikki_reference",
             pronunciation="/dræɡ/")
        for w in ("drag", "haul", "lug")
    ] + [dict(word="issue", pos=""), dict(word="on", pos="")]
    monkeypatch.setattr(enrich, "DECK", tmp_path / "deck.json")
    monkeypatch.setattr(enrich, "EXCLUDED", tmp_path / "exclusions.json")
    monkeypatch.setattr(enrich, "iter_words", lambda root: iter(cards))
    monkeypatch.setattr(enrich, "pos_options", lambda: {"on": ["adverb", "preposition"]})
    enrich.save_deck(deck)

    def batch(name, rows, items):
        (tmp_path / f"{name}.rows.json").write_text(json.dumps(rows))
        (tmp_path / f"{name}.result.json").write_text(json.dumps({"items": items}))

    answer = dict(gloss=gloss, definition_translation={}, example="Drag it.", topic="nope", keep=True)
    batch("new-000", [{"id": w} for w in ("drag", "haul", "lug")], [
        dict(answer, id="drag"),
        dict(answer, id="haul", keep=False),
        dict(answer, id="lug", gloss=dict(gloss, ja="drag")),  # Latin ja is an untranslated copy
    ])
    batch("fix-000", [{"id": "issue"}, {"id": "on", "definition": "a sense planned earlier"}], [
        dict(answer, id="issue", gloss=dict(gloss, vi="vấn đề"),
             definition_translation=full_row("issue", "a problem to deal with")["definitions"]),
        dict(answer, id="on", gloss=dict(gloss, vi="trên")),
    ])
    batch("pos-000", [{"id": "on"}, {"id": "issue"}],
          [{"id": "on", "part_of_speech": "preposition"}, {"id": "issue", "part_of_speech": "verb"}])

    stats = enrich.apply(tmp_path)
    assert stats == dict(added=1, rejected=1, incomplete=1, fixed=1, typed=2, voiced=0, invalid=1,
                         confirmed=0, resensed=0)
    rows = {r["word"]: r for r in json.loads(enrich.DECK.read_text())}
    assert rows["drag"]["tags"] == "general" and rows["drag"]["index"] == 3
    assert rows["drag"]["translation"]["examples"] == ["Drag it."]
    assert rows["issue"]["translation"]["vi"] == rows["issue"]["definition"] == "vấn đề"
    assert rows["on"]["pos"] == "preposition"
    # A sense the reviewer rejected is recorded so the next plan does not offer it again.
    assert [e["word"] for e in json.loads(enrich.EXCLUDED.read_text())] == ["haul"]
    assert enrich.apply(tmp_path)["added"] == 0
    assert rows["drag"]["sense_checked"]  # the keep decision was its sense review


def test_sense_review_confirms_or_replaces_and_moves_on(tmp_path, monkeypatch):
    import json

    from scripts import enrich_vocabulary_deck as enrich

    card = full_row("browser", "One who browses.")
    tr = {k: card[k] for k in ("vi", "es", "fr", "ja", "ko", "zh", "definitions")}

    def deck_row(word, en, index, source="kaikki_reference", **extra):
        translation = dict(tr, en=en, examples=[f"A {word}."], audios="x.mp3")
        return {"word": word, "index": index, "source": source, "pos": "noun",
                "translation": translation, **extra}

    monkeypatch.setattr(enrich, "DECK", tmp_path / "deck.json")
    monkeypatch.setattr(enrich, "EXCLUDED", tmp_path / "exclusions.json")
    # browser's POS is inferred from its wording, not stored on the deck row.
    monkeypatch.setattr(enrich, "iter_words", lambda root: iter([{"word": "browser", "pos": "noun"}]))
    monkeypatch.setattr(enrich, "pos_options", lambda: {})
    enrich.save_deck([
        deck_row("pear", "A sweet fruit.", 1, source="deck"),
        deck_row("browser", "One who browses.", 2, pos=None),
        deck_row("kite", "A bird of prey.", 3),
        deck_row("done", "Done.", 4, sense_checked="2026-01-01"),
    ])
    jobs = enrich.work(enrich.load_deck())["sense"]
    # Dictionary glosses first, rows already reviewed never again.
    assert [j["id"] for j in jobs] == ["browser", "kite", "pear"]

    (tmp_path / "sense-000.rows.json").write_text(json.dumps(jobs))
    new = dict(vi="trình duyệt", es="navegador", fr="navigateur", ja="閲覧ソフト",
               ko="브라우저", zh="浏览器")
    (tmp_path / "sense-000.result.json").write_text(json.dumps({"items": [
        dict(id="browser", common=False, definition="A program for viewing websites.",
             example="Open the page in another browser.", gloss=new,
             definition_translation=tr["definitions"]),
        dict(id="kite", common=False, definition="A toy flown in the wind.", example="",
             gloss={}, definition_translation={}),  # no translations: not applied
        dict(id="pear", common=True, definition="", example="", gloss={},
             definition_translation={}),
    ]}))
    stats = enrich.apply(tmp_path)
    assert (stats["confirmed"], stats["resensed"], stats["incomplete"]) == (1, 1, 1)

    rows = {r["word"]: r for r in enrich.load_deck()}
    browser = rows["browser"]
    assert browser["replaces"] == "One who browses."  # what sync_vocabulary swaps out
    assert browser["translation"]["en"] == "A program for viewing websites."
    assert browser["definition"] == browser["translation"]["vi"] == "trình duyệt"
    assert browser["translation"]["examples"] == ["Open the page in another browser."]
    assert browser["translation"]["audios"] == "x.mp3"
    assert browser["pos"] == "noun"  # pinned: the new wording need not infer the same POS
    assert rows["kite"]["translation"]["en"] == "A bird of prey." and "replaces" not in rows["kite"]
    assert [j["id"] for j in enrich.work(enrich.load_deck())["sense"]] == ["kite"]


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


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "pos,definition", [("verb", "A sweet fruit"), ("noun", "what the learner typed")]
)
async def test_catalog_import_takes_over_a_private_card(db_session, pos, definition):
    from scripts.sync_vocabulary import upsert

    private = VocabularyItem(
        word="pear", definition=definition, part_of_speech=pos, difficulty_level="C2",
        translation={"vi": "learner text"}, content_status="user",
    )
    db_session.add(private)
    await db_session.commit()

    assert await upsert(db_session, full_row("pear", "A sweet fruit")) == ("updated", private.id)
    await db_session.refresh(private)
    assert (private.content_status, private.part_of_speech, private.definition) == (
        "unverified", PartOfSpeech.NOUN, "A sweet fruit",
    )
    assert private.translation["vi"] == "quả lê"
    assert private.difficulty_level == DifficultyLevel.A2


@pytest.mark.asyncio
async def test_reference_glosses_need_a_reviewed_deck_row(tmp_path, monkeypatch, capsys):
    import argparse
    import json

    from scripts import sync_vocabulary as sync

    # kaikki's first gloss for "cafe" is "a convenience store": alone it is no reviewed sense.
    rows = [
        full_row("cafe", "A convenience store", source="kaikki_reference"),
        full_row("pear", "A sweet fruit", source="kaikki_reference", reviewed=True),
    ]
    monkeypatch.setattr(sync, "iter_words", lambda root: iter(rows))
    report = tmp_path / "skipped.jsonl"
    args = argparse.Namespace(word=None, offset=0, limit=100, level=None, crawl=False,
                              translate=False, apply=False, report=report)
    await sync.run(args)
    stats = json.loads(capsys.readouterr().out)
    assert (stats["unreviewed_reference"], stats["complete"]) == (1, 1)
    assert json.loads(report.read_text()) == {"word": "cafe", "status": "unreviewed_reference"}


@pytest.mark.asyncio
async def test_deck_replaces_a_wrong_sense_only_where_it_is_unedited(db_session):
    from scripts.sync_vocabulary import upsert

    wrong = full_row("trolley", "A pole that collects current", vi="cần thu điện")
    _, item_id = await upsert(db_session, wrong)
    right = full_row("trolley", "A small cart with wheels", vi="xe đẩy",
                     definitions={}, examples=["Push the trolley."], replaces=wrong["definition"])
    # The old sense's translations go with it, so the row must bring a complete new card.
    assert await upsert(db_session, right) == ("incomplete", None)
    right["definitions"] = full_row("x", "x")["definitions"]
    assert await upsert(db_session, right) == ("updated", item_id)
    item = await db_session.get(VocabularyItem, item_id)
    assert (item.definition, item.translation["vi"]) == ("A small cart with wheels", "xe đẩy")
    assert item.translation["examples"] == ["Push the trolley."]

    item.definition = "An admin's own wording"
    await db_session.commit()
    assert await upsert(db_session, dict(right, definition="A shopping cart")) == ("conflict", None)

    # Never onto a sense another card already holds.
    item.definition = right["definition"]
    await db_session.commit()
    other = full_row("trolley", "A tram", pos="verb", vi="xe điện")
    await upsert(db_session, other)
    clash = dict(right, definition="A tram", replaces=right["definition"])
    assert await upsert(db_session, clash) == ("conflict", None)


def test_exclusions_drop_candidates_and_record_rejections(tmp_path):
    import json

    from scripts.vocabulary_sources import EXCLUSIONS, add_exclusions, excluded, load_exclusions

    path = tmp_path / "exclusions.json"
    assert add_exclusions(path, [{"word": "gook", "pos": None, "reason": "ethnic slur"},
                                 {"word": "was", "pos": "noun", "reason": "not a sense"}]) == 2
    assert add_exclusions(path, [{"word": "gook", "pos": None, "reason": "again"}]) == 0
    ex = load_exclusions(path)
    assert excluded({"word": "gook", "pos": "noun"}, ex)
    assert excluded({"word": "was", "pos": "noun"}, ex)
    assert not excluded({"word": "was", "pos": "verb"}, ex)

    # The shipped list stays well formed and no reviewed deck card contradicts it.
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    shipped = json.loads((root / EXCLUSIONS).read_text(encoding="utf-8"))
    assert shipped and all(e["word"] and e["reason"] for e in shipped)
    deck = json.loads((root / "scripts/categorized_words_final.json").read_text(encoding="utf-8"))
    shipped_ex = load_exclusions(root / EXCLUSIONS)
    assert not [r["word"] for r in deck
                if excluded({"word": r["word"].lower(), "pos": r.get("pos") or None}, shipped_ex)]
