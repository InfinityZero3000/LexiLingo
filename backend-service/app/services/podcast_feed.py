"""Episodes of a podcast, read from its RSS feed."""

import calendar
import hashlib
import logging
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Optional

import httpx
from fastapi import HTTPException, status

from app.core.bounded_pool import BoundedPool
from app.core.safe_http import safe_get as _safe_get
from app.services.html_text import feed_utf8
from app.services.html_text import strip_tags as _strip_html

logger = logging.getLogger(__name__)

# Parsing a feed anyone can name costs CPU.
_FEED_POOL = BoundedPool(2, "feed")


def episodes_cache_key(feed_url: str, limit: int) -> str:
    """One key per feed and page length, the same in every process."""
    return f"podcasts:episodes:{hashlib.md5(f'{feed_url}:{limit}'.encode()).hexdigest()[:16]}"


async def fetch_rss_episodes(feed_url: str, limit: int) -> dict:
    """
    Fetch and parse a podcast RSS feed.

    Tries feedparser first (richer parsing); falls back to httpx +
    xml.etree.ElementTree when feedparser is not installed.
    """
    try:
        import feedparser  # type: ignore  # noqa: F401
        return await _parse_with_feedparser(feed_url, limit)
    except ImportError:
        logger.debug("feedparser not available, using xml.etree.ElementTree fallback")
        return await _parse_with_elementtree(feed_url, limit)


async def _parse_with_feedparser(feed_url: str, limit: int) -> dict:
    """Parse RSS feed using feedparser library.

    feedparser.parse(url) does its own fetching (urllib) if handed a URL
    string, bypassing the SSRF-safe pinned fetch entirely — including
    following redirects with no revalidation. Fetch the bytes ourselves via
    safe_get and hand feedparser the content instead of the URL.
    """
    import feedparser  # type: ignore

    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await _safe_get(
            client, feed_url, headers={"User-Agent": "LexiLingo/1.0 RSS Reader"}
        )
        response.raise_for_status()
        feed_bytes = response.content

    charset = response.charset_encoding
    return await _FEED_POOL.run(
        lambda: _feed_result(feedparser.parse(feed_utf8(feed_bytes, charset)), limit)
    )


def _feed_result(feed, limit: int) -> dict:
    podcast_title = feed.feed.get("title", "")
    podcast_description = _strip_html(feed.feed.get("summary", "") or feed.feed.get("description", ""))

    episodes = []
    for entry in feed.entries[:limit]:
        # Locate audio enclosure
        audio_url = ""
        for enc in entry.get("enclosures", []):
            if enc.get("type", "").startswith("audio"):
                audio_url = enc.get("href", "") or enc.get("url", "")
                break

        # Duration
        duration_str = entry.get("itunes_duration", "") or ""
        duration_seconds = _parse_duration(duration_str)

        # Published date
        published_at = ""
        if entry.get("published_parsed"):
            try:
                epoch = calendar.timegm(entry.published_parsed)
                published_at = datetime.fromtimestamp(epoch, tz=timezone.utc).isoformat()
            except Exception:
                pass

        if not published_at and entry.get("updated_parsed"):
            try:
                epoch = calendar.timegm(entry.updated_parsed)
                published_at = datetime.fromtimestamp(epoch, tz=timezone.utc).isoformat()
            except Exception:
                pass

        if not published_at:
            raw_date = entry.get("published") or entry.get("updated") or ""
            if raw_date:
                try:
                    dt = parsedate_to_datetime(raw_date)
                    published_at = dt.isoformat()
                except Exception:
                    published_at = raw_date

        # Episode number
        episode_number = _parse_episode_number(entry.get("itunes_episode"))

        episodes.append({
            "guid": entry.get("id", "") or entry.get("link", ""),
            "title": entry.get("title", ""),
            "audio_url": audio_url,
            "duration_seconds": duration_seconds,
            "published_at": published_at,
            "description": _strip_html(entry.get("summary", "") or entry.get("description", "")),
            "episode_number": episode_number,
            "image_url": entry.get("image", {}).get("href", "") if isinstance(entry.get("image"), dict) else None,
            "cefr_level": None,
        })

    return {
        "episodes": episodes,
        "podcast_title": podcast_title,
        "podcast_description": podcast_description,
    }


async def _parse_with_elementtree(feed_url: str, limit: int) -> dict:
    """Parse RSS feed using httpx fetch + xml.etree.ElementTree fallback."""
    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await _safe_get(
            client,
            feed_url,
            headers={"User-Agent": "LexiLingo/1.0 RSS Reader"},
        )
        response.raise_for_status()
        xml_content = response.content

    try:
        root = await _FEED_POOL.run(ET.fromstring, feed_utf8(xml_content, None))
    except ET.ParseError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to parse RSS feed XML: {exc}",
        )

    # Namespaces commonly found in podcast RSS
    ns = {
        "itunes": "http://www.itunes.com/dtds/podcast-1.0.dtd",
        "content": "http://purl.org/rss/1.0/modules/content/",
    }

    channel = root.find("channel")
    if channel is None:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="RSS feed does not contain a <channel> element.",
        )

    podcast_title = _elem_text(channel, "title")
    podcast_description = _strip_html(
        _elem_text(channel, "description")
        or _elem_text(channel, "itunes:summary", ns)
    )

    episodes = []
    for item in channel.findall("item")[:limit]:
        # Enclosure (audio URL)
        audio_url = ""
        enclosure = item.find("enclosure")
        if enclosure is not None:
            mime = enclosure.get("type", "")
            if "audio" in mime or not mime:
                audio_url = enclosure.get("url", "")

        # Duration
        duration_str = _elem_text(item, "itunes:duration", ns) or ""
        duration_seconds = _parse_duration(duration_str)

        # Episode number
        episode_number = _parse_episode_number(_elem_text(item, "itunes:episode", ns))

        # Image
        image_elem = item.find("itunes:image", ns)
        image_url = image_elem.get("href", "") if image_elem is not None else None

        # Description — prefer itunes:summary over description for plain text
        raw_desc = (
            _elem_text(item, "itunes:summary", ns)
            or _elem_text(item, "description")
            or ""
        )

        raw_date = _elem_text(item, "pubDate") or ""
        published_at = ""
        if raw_date:
            try:
                dt = parsedate_to_datetime(raw_date)
                published_at = dt.isoformat()
            except Exception:
                published_at = raw_date

        episodes.append({
            "guid": _elem_text(item, "guid") or _elem_text(item, "link") or "",
            "title": _elem_text(item, "title") or "",
            "audio_url": audio_url,
            "duration_seconds": duration_seconds,
            "published_at": published_at,
            "description": _strip_html(raw_desc),
            "episode_number": episode_number,
            "image_url": image_url or None,
            "cefr_level": None,
        })

    return {
        "episodes": episodes,
        "podcast_title": podcast_title,
        "podcast_description": podcast_description,
    }


def _elem_text(element, tag: str, ns: Optional[dict] = None) -> str:
    """Safely extract text from an XML element child."""
    child = element.find(tag, ns) if ns else element.find(tag)
    if child is not None and child.text:
        return child.text.strip()
    return ""


def _parse_episode_number(raw: Optional[str]) -> Optional[int]:
    """Publishers also write "S1E2" or "bonus" here; that is no number, not a broken feed."""
    try:
        return int(raw) if raw else None
    except ValueError:
        return None


def _parse_duration(duration_str: str) -> int:
    """
    Convert podcast duration string to total seconds.

    Accepts:
      "HH:MM:SS"  →  hours * 3600 + minutes * 60 + seconds
      "MM:SS"     →  minutes * 60 + seconds
      "SSS"       →  integer seconds (some feeds use bare seconds)
    """
    if not duration_str:
        return 0
    duration_str = duration_str.strip()
    parts = duration_str.split(":")
    try:
        if len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
        elif len(parts) == 2:
            return int(parts[0]) * 60 + int(parts[1])
        elif len(parts) == 1:
            return int(parts[0])
    except (ValueError, IndexError):
        pass
    return 0
