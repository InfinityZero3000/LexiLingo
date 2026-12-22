"""Shared, read-only discovery snapshots. Only the scheduled worker talks to Google."""

import json
import logging
import re
from datetime import UTC, datetime, timedelta

import httpx
from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import delete_cached, get_cached, set_cached
from app.core.config import settings
from app.models.api_cache import APICacheEntry
from app.models.app_setting import AppSetting
from app.services.quota_manager import Priority, QuotaManager
from app.services.youtube_upstream import ensure_available, key_rejected, remember_rejection

log = logging.getLogger(__name__)
SOURCES = "youtube_pool_channels"
POOL = "youtube_pool"
SNAPSHOT = "youtube:discovery:v2"
MAX_AGE = timedelta(days=28)
REFRESH_AGE = timedelta(hours=12)
LEGACY_THUMBNAILS = "youtube:channel_thumbnails:all:v5"
LEGACY_CHANNEL_PREFIX = "youtube:channel_videos:ch:"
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
    from app.core.youtube_catalog import CURATED_CHANNELS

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
        "thumbnail_url": (
            thumbs.get("high") or thumbs.get("medium") or thumbs.get("default") or {}
        ).get("url", ""),
        "topic": topic,
        "estimated_level": LEVELS.get(label, label.upper()),
        "has_captions": str(details.get("caption")).lower() == "true",
        "duration": details.get("duration", ""),
        "views": int(item.get("statistics", {}).get("viewCount", 0)),
    }


async def _items(client, resource, **params):
    await ensure_available()
    if not await QuotaManager.can_proceed("youtube", Priority.LOW):
        raise RuntimeError("YouTube background budget reached")
    # Count attempted calls, including upstream failures. Never log the keyed URL.
    await QuotaManager.record_request("youtube")
    response = await client.get(
        resource, params=params, headers={"X-Goog-Api-Key": settings.YOUTUBE_API_KEY}
    )
    if response.is_error:
        await remember_rejection(response)
    response.raise_for_status()
    items = response.json()["items"]
    if not isinstance(items, list):
        raise ValueError("Invalid YouTube items response")
    return items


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
    by_id = {video["video_id"]: video for item in details if (video := _video(item, cid))}
    # videos.list does not promise the order of the input IDs.
    videos = [by_id[vid] for vid in ids if vid in by_id]
    snippet = channel["snippet"]
    return {
        "name": snippet["title"],
        "thumbnail": (
            snippet.get("thumbnails", {}).get("medium")
            or snippet.get("thumbnails", {}).get("default")
            or snippet.get("thumbnails", {}).get("high")
            or {}
        ).get("url", ""),
        "videos": videos,
    }


async def _entries(db):
    rows = await db.scalars(select(APICacheEntry).where(APICacheEntry.api_name == POOL))
    return {row.cache_key.split(":")[-1]: row for row in rows}


def _failure_reason(exc: Exception) -> str:
    """Log a safe upstream reason without including credentials or request headers."""
    if isinstance(exc, httpx.HTTPStatusError):
        if key_rejected(exc.response):
            return "API_KEY_INVALID"
        return f"HTTP {exc.response.status_code}"
    return type(exc).__name__


def _snapshot(row, now: datetime) -> dict:
    if row is None or now - row.updated_at >= MAX_AGE:
        return {}
    try:
        data = json.loads(row.data)
        if (
            isinstance(data, dict)
            and isinstance(data.get("videos"), list)
            and all(
                isinstance(v, dict)
                and isinstance(v.get("video_id"), str)
                and isinstance(v.get("channel_id"), str)
                for v in data["videos"]
            )
        ):
            return data
    except (TypeError, ValueError):
        pass
    return {}


async def _legacy_cache(db, ids: list[str], now: datetime) -> tuple[dict, dict]:
    """Recover bounded, previously fetched browse content; never call Google.

    Legacy playlist results lack embeddability/caption verification and must
    not enter the personalized pool. This is only a temporary browse fallback.
    """
    keys = {f"{LEGACY_CHANNEL_PREFIX}{cid}:max:10": cid for cid in ids}
    rows = await db.scalars(
        select(APICacheEntry).where(
            APICacheEntry.cache_key.in_([LEGACY_THUMBNAILS, *keys]),
            APICacheEntry.updated_at > now - MAX_AGE,
        )
    )
    thumbs, videos = {}, {}
    for row in rows:
        try:
            data = json.loads(row.data)
            if not isinstance(data, dict):
                continue
            if row.cache_key == LEGACY_THUMBNAILS:
                thumbs = {k: v for k, v in data.items() if isinstance(v, str)}
                continue
            cid = keys[row.cache_key]
            items = data.get("videos", [])
            if not isinstance(items, list):
                continue
            valid = [
                v
                for v in items
                if isinstance(v, dict)
                and v.get("channel_id") == cid
                and isinstance(v.get("video_id"), str)
                and re.fullmatch(r"[A-Za-z0-9_-]{11}", v["video_id"])
                and isinstance(v.get("title"), str)
                and v["title"].strip().lower() not in ("", "private video", "deleted video")
            ]
            videos[cid] = [
                {
                    **{
                        k: v[k] if isinstance(v.get(k), str) else ""
                        for k in (
                            "video_id",
                            "title",
                            "channel_id",
                            "channel_title",
                            "published_at",
                            "thumbnail_url",
                            "thumbnail_medium",
                        )
                    },
                    "description": v["description"][:160]
                    if isinstance(v.get("description"), str)
                    else "",
                }
                for v in valid[:4]
            ]
        except (TypeError, ValueError):
            continue
    return thumbs, videos


async def sync_pool(db: AsyncSession) -> dict:
    from app.core.youtube_catalog import YOUTUBE_API_BASE

    summary = {"fetched": 0, "cached": 0, "errors": 0}
    if not settings.YOUTUBE_API_KEY:
        return {**summary, "disabled": True}
    if db.get_bind().dialect.name == "postgresql":
        if not await db.scalar(text("SELECT pg_try_advisory_xact_lock(174203051)")):
            return {**summary, "busy": True}
    now = datetime.now(UTC)
    ids = await sources(db)
    rows = await _entries(db)
    removed = False
    for cid, row in list(rows.items()):
        if cid not in ids or now - row.updated_at >= MAX_AGE:
            await db.delete(row)
            del rows[cid]
            removed = True
    await db.flush()
    due = [
        cid
        for cid in ids
        if cid not in rows
        or now - rows[cid].updated_at >= REFRESH_AGE
        or not _snapshot(rows[cid], now)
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
            except (httpx.HTTPError, HTTPException, KeyError, ValueError, RuntimeError) as exc:
                log.warning("Channel sync unavailable (%s)", _failure_reason(exc))
                channels = []
            for channel in channels:
                cid = channel.get("id") if isinstance(channel, dict) else None
                if cid not in due:
                    continue
                try:
                    snapshot = await _collect(client, channel)
                except (httpx.HTTPError, HTTPException, KeyError, ValueError, RuntimeError) as exc:
                    log.warning("Keeping prior YouTube snapshot %s (%s)", cid, _failure_reason(exc))
                    if isinstance(exc, (RuntimeError, HTTPException)) or (
                        isinstance(exc, httpx.HTTPStatusError)
                        and (
                            exc.response.status_code in (403, 429)
                            or _failure_reason(exc) == "API_KEY_INVALID"
                        )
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
    if due or removed:
        await delete_cached(SNAPSHOT)
    return summary


async def discovery(db: AsyncSession) -> dict:
    from app.core.youtube_catalog import CURATED_CHANNELS

    cached = await get_cached(SNAPSHOT)
    if cached is not None:
        return cached
    default = {c["id"]: c for c in CURATED_CHANNELS}
    rows = await _entries(db)
    now = datetime.now(UTC)
    ids = await sources(db)
    data_by_id = {cid: _snapshot(rows.get(cid), now) for cid in ids}
    incomplete = [cid for cid, data in data_by_id.items() if not data]
    missing_thumbs = any(not data.get("thumbnail") for data in data_by_id.values())
    thumbs, legacy = (
        await _legacy_cache(db, incomplete, now) if incomplete or missing_thumbs else ({}, {})
    )
    channels, videos, fallback = [], [], []
    for cid in ids:
        row = rows.get(cid)
        data = data_by_id[cid]
        channel = default.get(
            cid, {"id": cid, "category": "general", "level": "", "description": ""}
        )
        channels.append(
            {
                **channel,
                "name": data.get("name", channel.get("name", cid)),
                "thumbnail": data.get("thumbnail") or thumbs.get(cid, ""),
                "synced_at": row.updated_at.isoformat() if data else None,
                "count": len(data.get("videos", [])),
            }
        )
        videos.extend({**v, "channel_range": channel["level"]} for v in data.get("videos", []))
        fallback.extend(legacy.get(cid, []))
    fallback = fallback[:24]
    # A legitimate empty snapshot is different from a cold/failed worker.
    status = (
        "unavailable"
        if not videos and incomplete
        else "partial"
        if incomplete
        else "stale"
        if videos and any(now - rows[cid].updated_at >= REFRESH_AGE for cid in ids)
        else "ready"
        if videos
        else "empty"
    )
    result = {"channels": channels, "videos": videos, "fallback_videos": fallback, "status": status}
    await set_cached(SNAPSHOT, result, ttl=30 if incomplete else 600)
    return result


async def channel_snapshot_page(db, channel_id: str, limit: int, token: str | None) -> dict | None:
    """Serve the same validated recent uploads used by discovery, without quota.

    Pool continuation tokens are scoped to a particular snapshot. Never pass
    them to Google or silently restart when the snapshot changed.
    """
    feed = await discovery(db)
    channel = next((c for c in feed["channels"] if c["id"] == channel_id), None)
    if not channel or not channel.get("synced_at") or not channel["count"]:
        return None
    videos = [v for v in feed["videos"] if v["channel_id"] == channel_id]
    version = channel["synced_at"]
    # ISO timestamps contain colons, so split only from the right.
    offset = 0
    if token:
        match = re.fullmatch(r"pool:([^:]+):(.+):(\d{1,3})", token)
        if not match or match[1] != channel_id or match[2] != version:
            return None
        offset = int(match[3])
    if offset >= len(videos):
        return None
    end = offset + limit
    return {
        "videos": videos[offset:end],
        "next_page_token": f"pool:{channel_id}:{version}:{end}" if end < len(videos) else None,
        "prev_page_token": None,
        "total_results": len(videos),
        "_is_stale": datetime.now(UTC) - datetime.fromisoformat(version) >= REFRESH_AGE,
    }
