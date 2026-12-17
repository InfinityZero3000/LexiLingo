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
