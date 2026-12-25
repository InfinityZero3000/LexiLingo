"""Whether a book id names a real book in the catalogs the reader browses.

Books are not stored here: `/books/search` and `/books/browse` mint ids from
Gutendex (`gutenberg-<n>`) and Open Library (`ol-OL<n>W`), so a book id is
checked against the same upstream, and the answer is cached.
"""

from __future__ import annotations

import logging
import re

import httpx

from app.core.cache import get_cached, set_cached

logger = logging.getLogger(__name__)

GUTENDEX_BASE = "https://gutendex.com/books"
OPEN_LIBRARY_BASE = "https://openlibrary.org"

BOOK_ID = re.compile(r"^(?:gutenberg-(?P<gid>\d{1,7})|ol-(?P<olid>OL\d{1,10}W))$")

_FOUND_TTL = 30 * 24 * 3600
_MISSING_TTL = 24 * 3600
_TIMEOUT = httpx.Timeout(4.0, connect=2.0)


def _catalog_url(book_id: str) -> str | None:
    match = BOOK_ID.match(book_id)
    if not match:
        return None
    if match["gid"]:
        return f"{GUTENDEX_BASE}/{match['gid']}"
    return f"{OPEN_LIBRARY_BASE}/works/{match['olid']}.json"


async def fetch_catalog_status(url: str) -> int | None:
    """HTTP status of the catalog entry, or None when the catalog is unreachable."""
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT, follow_redirects=True) as client:
            resp = await client.get(url, headers={"User-Agent": "LexiLingo/1.0 (book-check)"})
            return resp.status_code
    except httpx.HTTPError as exc:
        logger.warning("Book catalog unreachable for %s: %s", url, exc)
        return None


async def book_exists(book_id: str) -> bool | None:
    """True or False when the catalog answered; None when it could not be asked.

    An id the reader could never have opened (wrong shape) is False without a request.
    """
    url = _catalog_url(book_id)
    if url is None:
        return False
    key = f"books:exists:v1:{book_id}"
    cached = await get_cached(key)
    if isinstance(cached, dict) and isinstance(cached.get("ok"), bool):
        return cached["ok"]
    status = await fetch_catalog_status(url)
    if status == 200:
        await set_cached(key, {"ok": True}, ttl=_FOUND_TTL)
        return True
    if status in (404, 410):
        await set_cached(key, {"ok": False}, ttl=_MISSING_TTL)
        return False
    return None
