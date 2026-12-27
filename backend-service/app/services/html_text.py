"""Text from untrusted pages, bounded in time and memory. Everything here is synchronous: call it off the event loop."""

import codecs
import re

import lxml.etree
import lxml.html

# News articles are well under this; a longer page is cut, never parsed whole.
MAX_HTML_CHARS = 1_500_000
# Article extraction costs seconds per 100 KB on a hostile page. Measured after scripts and
# presentation attributes are gone, which real pages (The Verge, Wired) need to fit.
MAX_ARTICLE_CHARS = 250_000
_NOISE_ATTRIBUTES = ("style", "srcset", "sizes", "data-", "aria-", "on")
MAX_TEXT_CHARS = 10_000
MAX_FRAGMENT_CHARS = 20_000
_SPACE = re.compile(r"\s+")
# Excluding "<" keeps this linear: `<[^>]+>` rescans the rest of the text from every "<".
_TAG = re.compile(r"<[^<>]+>")
# The remote server names the codec, and Python ships some that take quadratic time (punycode).
_CODECS = frozenset(
    codecs.lookup(name).name
    for name in (
        "utf-8", "ascii", "latin-1", "iso8859-2", "iso8859-15", "cp1250", "cp1251", "cp1252",
        "cp1258", "koi8-r", "utf-16", "shift_jis", "cp932", "euc-jp", "euc-kr", "gb2312", "gbk",
        "gb18030", "big5",
    )
)


def decode_page(body: bytes, charset: str | None) -> str:
    try:
        codec = codecs.lookup(charset or "utf-8").name
    except (LookupError, ValueError):
        codec = "utf-8"
    return body[:MAX_HTML_CHARS].decode(codec if codec in _CODECS else "utf-8", "replace")


def strip_tags(fragment: str) -> str:
    """For a short field such as a feed description; whole pages go through `html_to_text`."""
    return _TAG.sub("", (fragment or "")[:MAX_FRAGMENT_CHARS]).strip()


def _parse(html: str) -> lxml.html.HtmlElement | None:
    try:
        # Bytes: lxml refuses a str that carries an encoding declaration.
        return lxml.html.document_fromstring(
            html[:MAX_HTML_CHARS].encode("utf-8", "replace"),
            parser=lxml.html.HTMLParser(encoding="utf-8", remove_comments=True, remove_pis=True),
        )
    except (lxml.etree.LxmlError, ValueError):
        return None


def article_text(body: bytes, charset: str | None) -> str:
    """The article in a page, or all of its text when no article is found."""
    html = decode_page(body, charset)
    root = _parse(html) if html.strip() else None
    if root is None:
        return ""
    for script in list(root.iter("script")):
        # Some publishers carry the article only in JSON-LD.
        if script.get("type") != "application/ld+json":
            script.drop_tree()
    lxml.etree.strip_elements(root, "style", "svg", "noscript", "template", with_tail=False)
    for element in root.iter(lxml.etree.Element):
        for name in element.keys():
            if name.startswith(_NOISE_ATTRIBUTES):
                del element.attrib[name]
    markup = lxml.html.tostring(root, encoding="unicode")
    if len(markup) <= MAX_ARTICLE_CHARS:
        try:
            import trafilatura

            text = trafilatura.extract(
                markup, include_comments=False, include_tables=False, no_fallback=False
            )
        except ImportError:
            text = None
        if text:
            return text
    return html_to_text(html)


def html_to_text(html: str) -> str:
    """Never strip tags with a regex here: `<script...>.*?</script>` is quadratic on a hostile page."""
    if not html.strip():
        return ""
    root = _parse(html)
    if root is None:
        return ""
    lxml.etree.strip_elements(root, "script", "style", with_tail=False)
    return _SPACE.sub(" ", " ".join(root.itertext())).strip()[:MAX_TEXT_CHARS]
