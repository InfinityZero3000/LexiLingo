"""An article page is untrusted: stripping it must stay linear, or one request stalls the API."""

import time

import pytest

from app.services.html_text import (
    MAX_ARTICLE_CHARS,
    MAX_HTML_CHARS,
    MAX_TEXT_CHARS,
    article_text,
    decode_page,
    feed_utf8,
    html_to_text,
    strip_tags,
)


def test_keeps_the_text_and_drops_scripts_styles_and_comments():
    page = (
        "<html><head><style>p{}</style></head><body><!-- hidden --><p>Fish &amp; <b>chips</b></p>"
        "<script>steal()</script>after</body></html>"
    )
    assert html_to_text(page) == "Fish & chips after"


@pytest.mark.parametrize("page", ["", "   ", "<!-- only a comment -->"])
def test_a_page_without_text_is_empty(page):
    assert html_to_text(page) == ""


def test_accepts_an_encoding_declaration_and_caps_the_text():
    page = '<?xml version="1.0" encoding="latin-1"?><html><body><p>' + "é " * 20_000 + "</p></body></html>"
    text = html_to_text(page)
    assert text.startswith("é é")
    assert len(text) == MAX_TEXT_CHARS


@pytest.mark.parametrize("unit", ["<script>", "<script", "<", "<!--", "<div>"])
def test_hostile_pages_do_not_take_quadratic_time(unit):
    page = "<!--" + unit * (MAX_HTML_CHARS // len(unit))
    started = time.perf_counter()
    html_to_text(page)
    # The old regexes needed over a second for 40 KB; this is 1.5 MB.
    assert time.perf_counter() - started < 5


@pytest.mark.parametrize("charset", ["punycode", "unicode_escape", "idna", "utf-7", "zlib", "no-such", "a\0b", None])
def test_a_remote_charset_cannot_pick_a_slow_codec(charset):
    started = time.perf_counter()
    assert decode_page(b"abc-" * 400_000, charset).startswith("abc-")
    assert time.perf_counter() - started < 1


@pytest.mark.parametrize(("charset", "raw"), [("windows-1252", "café"), ("Shift_JIS", "日本"), ("GBK", "中文"), ("UTF-8", "Việt")])
def test_common_charsets_are_kept(charset, raw):
    assert decode_page(raw.encode(charset), charset) == raw


def test_strip_tags_is_linear_and_keeps_lines():
    assert strip_tags("<p>One</p>\n<b>two</b> 1 < 2") == "One\ntwo 1 < 2"
    assert strip_tags(None) == ""
    started = time.perf_counter()
    strip_tags("<" * 5_000_000)
    assert time.perf_counter() - started < 0.5


def test_the_article_is_found_past_a_wall_of_scripts():
    body = "".join(f"<p>Sentence number {i} tells the reader something new about rivers.</p>" for i in range(30))
    page = f"<html><head><script>{'x=1;' * 100_000}</script></head><body><nav>Home</nav><article>{body}</article></body></html>"
    text = article_text(page.encode(), "utf-8")
    assert "Sentence number 29" in text and "x=1" not in text


def test_heavy_attributes_do_not_cost_the_article():
    noise = 'style="color:red" data-track="' + "x" * 9_000 + '" srcset="a.jpg 1x"'
    body = "".join(f"<p {noise}>Sentence number {i} tells the reader something new about rivers.</p>" for i in range(40))
    page = f"<html><body><nav><a href='/'>Skip to main content</a></nav><article>{body}</article></body></html>"
    assert len(page) > MAX_ARTICLE_CHARS
    text = article_text(page.encode(), "utf-8")
    assert "Sentence number 39" in text and "Skip to main" not in text


@pytest.mark.parametrize("unit", ["<p>word ", "x<br>", "<p><span>"])
def test_hostile_articles_are_bounded(unit):
    started = time.perf_counter()
    article_text((unit * 400_000).encode(), "utf-8")
    assert time.perf_counter() - started < 15


def test_an_article_behind_megabytes_of_scripts_is_not_cut_off():
    body = "".join(f"<p>Sentence number {i} tells the reader something new about rivers.</p>" for i in range(30))
    page = "<html><head><title>T</title><SCRIPT>" + "x=1;" * 800_000 + f"</SCRIPT></head><body><article>{body}</article></body></html>"
    assert len(page) > 2 * MAX_HTML_CHARS
    text = article_text(page.encode(), "utf-8")
    assert "Sentence number 29" in text and "x=1" not in text


def test_an_article_too_large_with_its_menus_is_read_from_its_own_element():
    menu = "<nav>" + "".join(f"<a href='/section/{i}'>Section {i}</a>" for i in range(12_000)) + "</nav>"
    body = "".join(f"<p>Sentence number {i} tells the reader something new about rivers.</p>" for i in range(30))
    page = f"<html><body>{menu}<article>{body}</article></body></html>"
    assert len(page) > MAX_ARTICLE_CHARS
    text = article_text(page.encode(), "utf-8")
    assert "Sentence number 29" in text and "Section 5" not in text


def test_removed_scripts_leave_nothing_behind():
    line = "<p>Sentence number {} tells the reader <script>ad()</script >something new about rivers.</p><style>p{{}}</style>"
    body = "".join(line.format(i) + "<script src='ad.js'></script>" for i in range(30))
    text = article_text(f"<html><body><article>{body}</article></body></html>".encode(), "utf-8")
    assert "Sentence number 29 tells the reader something new" in text
    assert ">" not in text and "ad()" not in text


def test_an_article_carried_only_in_json_ld_is_found():
    article = " ".join(f"Sentence number {i} tells the reader something new about rivers." for i in range(30))
    page = (
        '<html><head><script>x()</script><script type="application/ld+json">{"@type":"NewsArticle","articleBody":"'
        + article + '"}</script></head><body><div id="app"></div></body></html>'
    )
    assert "Sentence number 29" in article_text(page.encode(), "utf-8")


def test_a_page_with_only_a_title_gives_nothing():
    page = b"<html><head><script>a()</script><title>Breaking news | Site</title><script>b()</script></head><body><div id='app'></div></body></html>"
    assert article_text(page, "utf-8") == ""


@pytest.mark.parametrize(
    "unit",
    ["<script></script>some tail text..", "<script", "<script>", "<style></style>x", "<script type='application/ld+json'>{}</script>t "],
)
def test_script_removal_is_linear(unit):
    started = time.perf_counter()
    article_text((unit * (10_000_000 // len(unit))).encode(), "utf-8")
    assert time.perf_counter() - started < 15


def test_a_feed_cannot_name_a_slow_codec():
    feed = b'<?xml version="1.0" encoding="punycode"?><rss><channel><title>' + b"abc-" * 200_000 + b"</title></channel></rss>"
    started = time.perf_counter()
    out = feed_utf8(feed, "punycode")
    assert time.perf_counter() - started < 1
    assert out.startswith(b'<?xml version="1.0" encoding="utf-8"?>\n<rss>')
    assert b"punycode" not in out


def test_a_second_declaration_does_not_bring_the_codec_back():
    import feedparser

    feed = b'<?xml version="1.0"?><?xml version="1.0" encoding="punycode"?><rss><channel><title>' + b"abc-" * 100_000 + b"</title></channel></rss>"
    started = time.perf_counter()
    assert feedparser.parse(feed_utf8(feed, None)).encoding == "utf-8"
    assert time.perf_counter() - started < 1.5


@pytest.mark.parametrize("codec", ["utf-8", "windows-1252", "iso-8859-1", "utf-16"])
def test_feeds_keep_their_declared_encoding(codec):
    import feedparser

    feed = f'<?xml version="1.0" encoding="{codec}"?><rss version="2.0"><channel><title>Café</title></channel></rss>'
    assert feedparser.parse(feed_utf8(feed.encode(codec), None)).feed.title == "Café"


@pytest.mark.parametrize(
    ("claimed", "real"),
    [("utf-16", "utf-8"), ("utf-8", "cp1252"), ("us-ascii", "utf-8"), ("utf-16", "utf-16-le")],
)
def test_a_feed_that_misstates_its_encoding_is_read_by_its_bytes(claimed, real):
    feed = f'<?xml version="1.0" encoding="{claimed}"?><rss><title>Café ’x</title></rss>'
    assert "Café ’x".encode() in feed_utf8(feed.encode(real), None)


def test_an_undeclared_legacy_feed_is_still_readable():
    assert "Café".encode() in feed_utf8("<rss>Café</rss>".encode("cp1252"), None)


def test_a_long_feed_keeps_its_newest_entries():
    import feedparser

    items = "".join(f"<item><title>E{i}</title><description>{'d' * 1000}</description></item>" for i in range(3000))
    parsed = feedparser.parse(feed_utf8(f'<rss version="2.0"><channel><title>T</title>{items}</channel></rss>'.encode(), None))
    assert not parsed.bozo
    assert (parsed.feed.title, parsed.entries[0].title) == ("T", "E0")


async def test_a_full_pool_refuses_and_frees_its_place(monkeypatch):
    import asyncio
    import threading

    from fastapi import HTTPException

    from app.core import bounded_pool

    monkeypatch.setattr(bounded_pool, "POOL_WAIT_SECONDS", 0.1)
    pool = bounded_pool.BoundedPool(2, "t")
    gate = threading.Event()
    running = [asyncio.create_task(pool.run(gate.wait, 5)) for _ in range(2)]
    await asyncio.sleep(0.02)
    running[0].cancel()
    with pytest.raises(HTTPException) as busy:
        await pool.run(str, 1)
    assert busy.value.status_code == 503
    gate.set()
    await asyncio.gather(*running, return_exceptions=True)
    assert await pool.run(str, 1) == "1"
    with pytest.raises(ZeroDivisionError):
        await pool.run(lambda: 1 / 0)
    assert await pool.run(str, 2) == "2"
