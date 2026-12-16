"""Backfill is reviewable, conservative and repeatable."""
from pathlib import Path

import pytest
from sqlalchemy import select

from app.models.vocabulary import DifficultyLevel, PartOfSpeech, VocabularyItem
from app.services.vocabulary_provenance import load_cefr_labels
from scripts.backfill_vocabulary_discovery import backfill


def test_reference_profiles_match_word_and_part_of_speech():
    profiles = Path(__file__).resolve().parents[2] / "ai-service/data/corpora/cefr_profiles"
    labels = load_cefr_labels(
        profiles / "cefrj-vocabulary-profile-1.5.csv",
        profiles / "octanove-vocabulary-profile-c1c2-1.0.csv",
    )
    assert labels[("i", "pronoun")] == ("A1", "cefr_j")
    assert labels[("exterior", "noun")] == ("C1", "octanove")
    assert ("i", "noun") not in labels


@pytest.mark.asyncio
async def test_backfill_dry_run_never_writes_or_trusts_user_words(db_session):
    rows = [VocabularyItem(
        word=word, definition="A legitimate definition", part_of_speech=PartOfSpeech.NOUN,
        difficulty_level=DifficultyLevel.A1, tags=tags,
    ) for word, tags in (("reviewed", {"source": "anki_5000"}), ("user-created", ["user_saved"]), ("unmatched", {"source": "anki_5000"}))]
    db_session.add_all(rows)
    await db_session.commit()
    labels = {("reviewed", "noun"): ("B2", "cefr_j"), ("user-created", "noun"): ("B2", "cefr_j")}
    report = await backfill(db_session, labels)
    assert report["dry_run"] is True
    assert set(await db_session.scalars(select(VocabularyItem.content_status))) == {"unverified"}
    await backfill(db_session, labels, apply=True)
    assert rows[0].content_status == "trusted"
    assert rows[0].difficulty_level == "B2"
    assert rows[1].content_status == "unverified"
    assert rows[2].cefr_source == "frequency"
    assert (await backfill(db_session, labels, apply=True))["changed"] == 0


@pytest.mark.parametrize("tags", [
    ["anki_5000"],
    {"source": "content-agent", "topic": ["anki_5000"]},
    {"source": ["anki_5000"]},
    {"anki_tags": ["anki_5000"]},
    None,
])
def test_only_explicit_source_can_grant_or_retain_automated_trust(tags):
    from app.services.vocabulary_provenance import provenance_values

    item = VocabularyItem(
        word="reviewed", definition="A definition", part_of_speech=PartOfSpeech.NOUN,
        difficulty_level=DifficultyLevel.A1, tags=tags, cefr_source="cefr_j", content_status="trusted",
    )
    result = provenance_values(item, {("reviewed", "noun"): ("B2", "cefr_j")})
    assert result["content_status"] == "unverified"
    assert result["cefr_source"] == "unverified"
    assert "difficulty_level" not in result


@pytest.mark.asyncio
@pytest.mark.parametrize("changes", [
    {"word": "renewal"},
    {"definition": "A different definition"},
    {"part_of_speech": "verb"},
    {"difficulty_level": "A2"},
])
async def test_admin_edits_survive_repeated_backfill(async_client, db_session, admin_headers, changes):
    item = VocabularyItem(
        word="review", definition="An examination", part_of_speech=PartOfSpeech.NOUN,
        difficulty_level=DifficultyLevel.B1, tags={"source": "anki_5000"},
        cefr_source="cefr_j", content_status="trusted",
    )
    db_session.add(item)
    await db_session.commit()
    response = await async_client.put(
        f"/api/v1/admin/vocabulary/{item.id}", params=changes, headers=admin_headers,
    )
    assert response.status_code == 200, response.text
    await db_session.refresh(item)
    assert (item.cefr_source, item.content_status) == ("manual", "unverified")
    assert item.normalized_word == item.word
    assert item.tags == {"source": "anki_5000"}
    labels = {(item.word, item.part_of_speech.value): ("B2", "cefr_j")}
    for _ in range(2):
        assert (await backfill(db_session, labels, apply=True))["changed"] == 0
    assert item.difficulty_level == changes.get("difficulty_level", "B1")


@pytest.mark.asyncio
async def test_admin_cosmetic_edits_preserve_manual_review(async_client, db_session, admin_headers):
    item = VocabularyItem(
        word="review", definition="An examination", part_of_speech=PartOfSpeech.NOUN,
        difficulty_level=DifficultyLevel.B1, cefr_source="manual", content_status="trusted",
    )
    db_session.add(item)
    await db_session.commit()
    response = await async_client.put(
        f"/api/v1/admin/vocabulary/{item.id}", headers=admin_headers,
        params={"word": item.word, "pronunciation": "review", "translation": "ôn tập"},
    )
    assert response.status_code == 200, response.text
    await db_session.refresh(item)
    assert (item.cefr_source, item.content_status) == ("manual", "trusted")
    assert (await backfill(db_session, {}, apply=True))["changed"] == 0
