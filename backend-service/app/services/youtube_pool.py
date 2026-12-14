"""Shared, read-only discovery snapshots. Only the scheduled worker talks to Google."""

import json
import logging
import re
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import delete_cached, get_cached, set_cached
from app.core.config import settings
from app.models.api_cache import APICacheEntry
from app.models.app_setting import AppSetting
from app.services.quota_manager import Priority, QuotaManager

log = logging.getLogger(__name__)
SOURCES = "youtube_pool_channels"
POOL = "youtube_pool"
SNAPSHOT = "youtube:discovery:v1"
MAX_AGE = timedelta(days=28)
TOPICS = {
    "pronunciation": r"pronunciation|accent|phonetic|shadowing",
    "business": r"interview|business|office|meeting",
    "grammar": r"grammar|tenses?|preposition|conditional|verbs?",
    "conversation": r"conversation|dialogue|speaking|travel",
    "vocabulary": r"vocabulary|idioms?|phrases?|words?",
    "listening": r"listening|podcast|news|stories",
}
LEVELS = {"beginner": "A1", "intermediate": "B1", "advanced": "C1"}


async def sources(db: AsyncSession) -> list[str]:
    from app.routes.youtube import CURATED_CHANNELS

    config = await db.get(AppSetting, SOURCES)
    return config.value if config else [c["id"] for c in CURATED_CHANNELS]


def _video(item: dict, channel: str) -> dict | None:
    snippet = item.get("snippet", {})
    status = item.get("status", {})
    details = item.get("contentDetails", {})
    language = snippet.get("defaultAudioLanguage", "")
    if (
        not item.get("id")
        or not snippet.get("title")
        or snippet.get("channelId") != channel
        or status.get("privacyStatus") != "public"
        or not status.get("embeddable")
        or snippet.get("liveBroadcastContent", "none") != "none"
        or (language and language.split("-")[0].lower() != "en")
        or details.get("contentRating", {}).get("ytRating") == "ytAgeRestricted"
    ):
        return None
    title = snippet["title"]
    match = re.search(r"\b([ABC][12]|beginner|intermediate|advanced)\b", title, re.I)
    label = match[1].lower() if match else ""
    topic = next((k for k, pattern in TOPICS.items() if re.search(pattern, title, re.I)), "")
    thumbs = snippet.get("thumbnails", {})
    return {
        "video_id": item["id"],
        "title": title,
        "channel_id": channel,
        "channel_title": snippet.get("channelTitle", ""),
        "description": snippet.get("description", "")[:160],
        "published_at": snippet.get("publishedAt", ""),
        "thumbnail_url": (thumbs.get("high") or thumbs.get("medium") or {}).get("url", ""),
        "topic": topic,
        "estimated_level": LEVELS.get(label, label.upper()),
        "has_captions": str(details.get("caption")).lower() == "true",
        "duration": details.get("duration", ""),
        "views": int(item.get("statistics", {}).get("viewCount", 0)),
    }


async def _items(client, resource, **params):
    if not await QuotaManager.can_proceed("youtube", Priority.LOW):
        raise RuntimeError("YouTube background budget reached")
    # Count attempted calls, including upstream failures. Never log the keyed URL.
    await QuotaManager.record_request("youtube")
    response = await client.get(
        resource, params=params, headers={"X-Goog-Api-Key": settings.YOUTUBE_API_KEY}
    )
    response.raise_for_status()
    return response.json()["items"]


async def _collect(client, channel):
    cid = channel["id"]
    playlist = channel["contentDetails"]["relatedPlaylists"]["uploads"]
    items = await _items(
        client, "playlistItems", part="contentDetails", playlistId=playlist, maxResults=50
    )
    ids = list(dict.fromkeys(i["contentDetails"]["videoId"] for i in items))
    details = (
        await _items(
            client, "videos", part="snippet,contentDetails,status,statistics", id=",".join(ids)
        )
        if ids
        else []
    )
    videos = [video for item in details if (video := _video(item, cid))]
    snippet = channel["snippet"]
    return {
        "name": snippet["title"],
        "thumbnail": snippet.get("thumbnails", {}).get("medium", {}).get("url", ""),
        "videos": videos,
    }


async def _entries(db):
    rows = await db.scalars(select(APICacheEntry).where(APICacheEntry.api_name == POOL))
    return {row.cache_key.split(":")[-1]: row for row in rows}


async def sync_pool(db: AsyncSession) -> dict:
    from app.routes.youtube import YOUTUBE_API_BASE

    summary = {"fetched": 0, "cached": 0, "errors": 0}
    if not settings.YOUTUBE_API_KEY:
        return {**summary, "disabled": True}
    if db.get_bind().dialect.name == "postgresql":
        if not await db.scalar(text("SELECT pg_try_advisory_xact_lock(174203051)")):
            return {**summary, "busy": True}
    now = datetime.now(UTC)
    ids = await sources(db)
    rows = await _entries(db)
    for cid, row in list(rows.items()):
        if cid not in ids or now - row.updated_at >= MAX_AGE:
            await db.delete(row)
            del rows[cid]
    await db.flush()
    due = [
        cid for cid in ids if cid not in rows or now - rows[cid].updated_at >= timedelta(hours=11)
    ]
    summary["cached"] = len(ids) - len(due)
    if due:
        async with httpx.AsyncClient(base_url=YOUTUBE_API_BASE + "/", timeout=10) as client:
            try:
                channels = await _items(
                    client,
                    "channels",
                    part="snippet,contentDetails",
                    id=",".join(due),
                    maxResults=50,
                )
            except (httpx.HTTPError, KeyError, ValueError, RuntimeError) as exc:
                log.warning("Channel sync unavailable (%s)", type(exc).__name__)
                channels = []
            for channel in channels:
                cid = channel["id"]
                if cid not in due:
                    continue
                try:
                    snapshot = await _collect(client, channel)
                except (httpx.HTTPError, KeyError, ValueError, RuntimeError) as exc:
                    log.warning("Keeping prior YouTube snapshot %s (%s)", cid, type(exc).__name__)
                    if isinstance(exc, RuntimeError) or (
                        isinstance(exc, httpx.HTTPStatusError)
                        and exc.response.status_code in (403, 429)
                    ):
                        break
                    continue
                row = rows.get(cid) or APICacheEntry(cache_key=f"youtube:pool:{cid}", api_name=POOL)
                row.data = json.dumps(snapshot, ensure_ascii=False)
                row.updated_at = now
                db.add(row)
                summary["fetched"] += 1
        summary["errors"] = len(due) - summary["fetched"]
    await db.commit()
    await delete_cached(SNAPSHOT)
    return summary


async def discovery(db: AsyncSession) -> dict:
    from app.routes.youtube import CURATED_CHANNELS

    cached = await get_cached(SNAPSHOT)
    if cached is not None:
        return cached
    default = {c["id"]: c for c in CURATED_CHANNELS}
    rows = await _entries(db)
    now = datetime.now(UTC)
    channels, videos = [], []
    for cid in await sources(db):
        row = rows.get(cid)
        data = json.loads(row.data) if row and now - row.updated_at < MAX_AGE else {}
        channel = default.get(
            cid, {"id": cid, "category": "general", "level": "", "description": ""}
        )
        channels.append(
            {
                **channel,
                "name": data.get("name", channel.get("name", cid)),
                "thumbnail": data.get("thumbnail", ""),
                "synced_at": row.updated_at.isoformat() if data else None,
                "count": len(data.get("videos", [])),
            }
        )
        videos.extend({**v, "channel_range": channel["level"]} for v in data.get("videos", []))
    result = {"channels": channels, "videos": videos}
    await set_cached(SNAPSHOT, result, ttl=600 if videos else 30)
    return result
