"""An article page is untrusted: stripping it must stay linear, or one request stalls the API."""

import time

import pytest

from app.services.html_text import (
    MAX_ARTICLE_CHARS,
    MAX_HTML_CHARS,
    MAX_TEXT_CHARS,
    article_text,
    decode_page,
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


async def test_busy_extraction_refuses_instead_of_queueing(monkeypatch):
    import asyncio
    import threading

    import httpx
    from fastapi import HTTPException

    from app.routes import news

    gate = threading.Event()
    page = httpx.Response(200, content=b"<p>x</p>", request=httpx.Request("GET", "https://news.test/a"))

    async def _get(client, url, **kwargs):
        return page

    monkeypatch.setattr(news, "_get_public_url", _get)
    monkeypatch.setattr(news, "article_text", lambda body, charset: gate.wait(5) and "text")
    running = [asyncio.create_task(news._scrape_full_article("https://news.test/a")) for _ in range(2)]
    await asyncio.sleep(0.05)
    try:
        with pytest.raises(HTTPException) as busy:
            await news._scrape_full_article("https://news.test/a")
        assert busy.value.status_code == 503
    finally:
        gate.set()
    assert [r["content"] for r in await asyncio.gather(*running)] == ["text", "text"]
    await asyncio.sleep(0)
    assert (await news._scrape_full_article("https://news.test/a"))["content"] == "text"
