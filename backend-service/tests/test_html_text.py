"""An article page is untrusted: stripping it must stay linear, or one request stalls the API."""

import time

import pytest

from app.services.html_text import MAX_HTML_CHARS, MAX_TEXT_CHARS, html_to_text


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
