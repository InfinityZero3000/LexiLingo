"""Text from untrusted pages, bounded in time and memory. Everything here is synchronous: call it off the event loop."""

import codecs
import re

import lxml.etree
import lxml.html

# Without its scripts a news page is well under this; a longer one is cut, never parsed whole.
MAX_HTML_CHARS = 1_500_000
# Article extraction costs seconds per 100 KB on a hostile page. Measured after scripts and
# presentation attributes are gone, which real pages (The Verge, Wired) need to fit.
MAX_ARTICLE_CHARS = 250_000
_NOISE_ATTRIBUTES = ("style", "srcset", "sizes", "data-", "aria-", "on")
MAX_TEXT_CHARS = 10_000
MAX_FRAGMENT_CHARS = 20_000
MAX_FEED_CHARS = 2_000_000
# Less than this without a recognised article is a title or a menu.
MIN_FALLBACK_CHARS = 200
_SCRIPT_OPEN = re.compile(r"<(script|style)(?=[\s>/])", re.I)
_SCRIPT_CLOSE = {name: re.compile(f"</{name}", re.I) for name in ("script", "style")}
_XML_ENCODING = re.compile(rb"""\s*<\?xml[^>]*?\sencoding\s*=\s*["']([A-Za-z0-9._:-]+)["']""")
_XML_DECLARATION = re.compile(r"\A\s*<\?xml[^>]*>")
_SPACE = re.compile(r"\s+")
# Excluding "<" keeps this linear: `<[^>]+>` rescans the rest of the text from every "<".
_TAG = re.compile(r"<[^<>]+>")
# The remote server names the codec, and Python ships some that take quadratic time (punycode).
_CODECS = frozenset(
    codecs.lookup(name).name
    for name in (
        "utf-8", "ascii", "latin-1", "iso8859-2", "iso8859-15", "cp1250", "cp1251", "cp1252",
        "cp1258", "koi8-r", "utf-16", "utf-16-le", "utf-16-be", "shift_jis", "cp932", "euc-jp", "euc-kr", "gb2312", "gbk",
        "gb18030", "big5",
    )
)


def decode_page(body: bytes, charset: str | None) -> str:
    try:
        codec = codecs.lookup(charset or "utf-8").name
    except (LookupError, ValueError):
        codec = "utf-8"
    return body.decode(codec if codec in _CODECS else "utf-8", "replace")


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


def _without_scripts(html: str) -> str:
    """Drop scripts and styles before the size cap: they are most of a news page (CNN: 5 MB, 17 KB of text).

    One forward pass, so an unclosed tag cannot make it start over.
    """
    kept: list[str] = []
    position = 0
    while match := _SCRIPT_OPEN.search(html, position):
        tag_end = html.find(">", match.end())
        close = _SCRIPT_CLOSE[match[1].lower()].search(html, tag_end + 1) if tag_end >= 0 else None
        if close is None:
            # Unclosed: leave the rest to the parser, which reads it in linear time.
            break
        # Some publishers carry the article only in JSON-LD.
        json_ld = "ld+json" in html[match.end() : min(tag_end, match.end() + 200)]
        close_end = html.find(">", close.end()) + 1 or len(html)
        kept.append(html[position : close_end if json_ld else match.start()])
        position = close_end
    kept.append(html[position:])
    return "".join(kept)


def article_text(body: bytes, charset: str | None) -> str:
    """The article in a page; "" when there is only a title or menu, so the app keeps the excerpt."""
    html = _without_scripts(decode_page(body, charset))
    root = _parse(html) if html.strip() else None
    if root is None:
        return ""
    # Renamed, not dropped one by one: drop_tree copies the text before it every time.
    for script in root.iter("script"):
        if script.get("type") == "application/ld+json":
            script.tag = "json-ld"
    lxml.etree.strip_elements(
        root, "script", "style", "svg", "noscript", "template", with_tail=False
    )
    for element in root.iter(lxml.etree.Element):
        if element.tag == "json-ld":
            element.tag = "script"
        for name in element.keys():
            if name.startswith(_NOISE_ATTRIBUTES):
                del element.attrib[name]
    parts = [root, next(root.iter("article"), None), next(root.iter("main"), None)]
    for part in parts:
        if part is None:
            continue
        markup = lxml.html.tostring(part, encoding="unicode", with_tail=False)
        if len(markup) <= MAX_ARTICLE_CHARS:
            text = _extract(markup)
            if text:
                return text
            break
    body_part = next((part for part in parts[1:] if part is not None), root)
    lxml.etree.strip_elements(root, "script", with_tail=False)
    text = _plain(body_part)
    return text if len(text) >= MIN_FALLBACK_CHARS else ""


def _extract(markup: str) -> str | None:
    try:
        import trafilatura
    except ImportError:
        return None
    return trafilatura.extract(
        markup, include_comments=False, include_tables=False, no_fallback=False
    )


def _plain(root: lxml.html.HtmlElement) -> str:
    return _SPACE.sub(" ", " ".join(root.itertext())).strip()[:MAX_TEXT_CHARS]


def feed_utf8(body: bytes, charset: str | None) -> bytes:
    """A feed as UTF-8 that says so: a feed parser would otherwise use any codec the body names."""
    match = _XML_ENCODING.match(body[:1000])
    declared = match[1].decode("ascii").lower() if match else charset
    if body[:2] in (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE):
        charset = "utf-16"
    elif body[:2] in (b"<\0", b"\0<"):
        charset = "utf-16-le" if body[:1] == b"<" else "utf-16-be"
    elif declared and not declared.replace("_", "-").startswith(("utf", "u8", "us-ascii", "ascii")):
        charset = declared
    else:
        # Feeds often claim UTF-8 or UTF-16 wrongly; the bytes decide.
        try:
            body.decode("utf-8")
            charset = "utf-8"
        except UnicodeDecodeError:
            charset = "cp1252"
    text = _XML_DECLARATION.sub("", decode_page(body, charset).lstrip("\ufeff"), count=1)
    if len(text) > MAX_FEED_CHARS:
        # Newest entries come first; end after a whole one so the rest still parses.
        end = text.rfind("</item>", 0, MAX_FEED_CHARS)
        text = text[: end + 7] + "</channel></rss>" if end >= 0 else text[:MAX_FEED_CHARS]
    # The newline matters: feedparser takes the last encoding named on the first line.
    return ('<?xml version="1.0" encoding="utf-8"?>\n' + text).encode("utf-8", "replace")


def html_to_text(html: str) -> str:
    """Never strip tags with a regex here: `<script...>.*?</script>` is quadratic on a hostile page."""
    if not html.strip():
        return ""
    root = _parse(html)
    if root is None:
        return ""
    lxml.etree.strip_elements(root, "script", "style", with_tail=False)
    return _plain(root)
