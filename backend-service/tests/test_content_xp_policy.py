import pytest

from app.services.content_xp_policy import (
    CHUNK_SECONDS,
    CHUNK_XP,
    UnknownContentAward,
    price_content_award,
)


@pytest.mark.parametrize(
    ("source", "source_id", "detail"),
    [
        ("news", "read:3f2a9c:0", "reading_time"),
        ("book", "read:1342:12", "reading_time"),
        ("youtube", "dQw4w9WgXcQ:3", "video_watch"),
        ("podcast", "https://feed.example/ep/7:2", "listening_time"),
    ],
)
def test_time_chunks_are_priced_by_the_server(source, source_id, detail):
    award = price_content_award(source, source_id)
    assert (award.base_xp, award.source_detail, award.duration_seconds) == (
        CHUNK_XP, detail, CHUNK_SECONDS,
    )


@pytest.mark.parametrize(("pct", "xp", "detail"), [("50", 10, "reading_50pct"), ("100", 20, "reading_complete")])
def test_book_milestones(pct, xp, detail):
    award = price_content_award("book", f"book_milestone_1342_{pct}pct")
    assert (award.base_xp, award.source_detail, award.duration_seconds) == (xp, detail, None)


def test_legacy_podcast_guid_is_paid_like_one_chunk():
    award = price_content_award("podcast", "episode-guid-1")
    assert (award.base_xp, award.duration_seconds) == (5, CHUNK_SECONDS)


@pytest.mark.parametrize(
    ("source", "source_id"),
    [
        ("news", None),
        ("news", ""),
        ("news", "free-form"),
        ("youtube", "has space:1"),
        ("news", "book_milestone_x_50pct"),
        ("book", "book_milestone_x_75pct"),
        ("game", "read:x:0"),
        ("lesson", "read:x:0"),
    ],
)
def test_anything_else_is_refused(source, source_id):
    with pytest.raises(UnknownContentAward):
        price_content_award(source, source_id)


def test_a_milestone_names_its_book_and_half():
    award = price_content_award("book", "book_milestone_gutenberg-1342_50pct")
    assert (award.book_id, award.milestone_pct) == ("gutenberg-1342", "50")
    assert price_content_award("book", "read:gutenberg-1342:3").book_id is None


@pytest.mark.parametrize(
    ("book_id", "ok"),
    [
        ("gutenberg-1342", True),
        ("ol-OL45883W", True),
        ("farm-123", False),
        ("gutenberg-1342%", False),
        ("gutenberg-", False),
        ("ol-OL1W_x", False),
    ],
)
def test_book_ids_take_the_shapes_the_library_mints(book_id, ok):
    from app.services.book_catalog import BOOK_ID
    assert bool(BOOK_ID.match(book_id)) is ok


@pytest.mark.asyncio
async def test_book_exists_caches_the_catalog_answer_and_fails_open():
    from unittest.mock import patch
    from app.services import book_catalog
    with patch.object(book_catalog, "fetch_catalog_status", autospec=True, return_value=None) as fetch:
        assert await book_catalog.book_exists("gutenberg-424242") is None
    with patch.object(book_catalog, "fetch_catalog_status", autospec=True, return_value=404) as fetch:
        assert await book_catalog.book_exists("gutenberg-424243") is False
    with patch.object(book_catalog, "fetch_catalog_status", autospec=True, return_value=200) as fetch:
        assert await book_catalog.book_exists("gutenberg-424244") is True
        fetch.assert_called_once_with("https://gutendex.com/books/424244")
