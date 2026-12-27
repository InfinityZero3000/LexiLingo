"""Plain text from untrusted HTML in linear time."""

import re

import lxml.etree
import lxml.html

# News articles are well under this; a longer page is cut, never parsed whole.
MAX_HTML_CHARS = 1_500_000
MAX_TEXT_CHARS = 10_000
_SPACE = re.compile(r"\s+")


def html_to_text(html: str) -> str:
    """Never strip tags with a regex here: `<script...>.*?</script>` is quadratic on a hostile page."""
    if not html.strip():
        return ""
    try:
        # Bytes: lxml refuses a str that carries an encoding declaration.
        root = lxml.html.document_fromstring(
            html[:MAX_HTML_CHARS].encode("utf-8", "replace"),
            parser=lxml.html.HTMLParser(encoding="utf-8", remove_comments=True, remove_pis=True),
        )
    except (lxml.etree.LxmlError, ValueError):
        return ""
    lxml.etree.strip_elements(root, "script", "style", with_tail=False)
    return _SPACE.sub(" ", " ".join(root.itertext())).strip()[:MAX_TEXT_CHARS]
