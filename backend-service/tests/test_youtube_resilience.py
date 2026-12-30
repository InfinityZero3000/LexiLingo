"""Regression tests for cold discovery, old cache and rejected API credentials."""

import json
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi import HTTPException, Request
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.api_cache import APICacheEntry
from app.routes import youtube
from app.services import api_cache_service, youtube_pool, youtube_upstream
from app.services.api_cache_service import APICacheService
from app.services.quota_manager import QuotaStatus
from app.core.youtube_catalog import CURATED_CHANNELS

CID, OTHER = [channel["id"] for channel in CURATED_CHANNELS[:2]]
VID = "abcdefghijk"
THUMB = "https://yt3.ggpht.com/a=b?x=one&y=two"


def video(cid=CID, vid=VID):
    return {
        "video_id": vid,
        "title": "English lesson",
        "channel_id": cid,
        "channel_title": "English channel",
        "thumbnail_url": "https://i.ytimg.com/vi/abcdefghijk/hqdefault.jpg",
        "has_captions": True,
    }


@pytest.fixture
async def cache_db(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(APICacheEntry.__table__.create)
    monkeypatch.setattr(youtube_pool, "sources", AsyncMock(return_value=[CID, OTHER]))
    monkeypatch.setattr(youtube_pool, "get_cached", AsyncMock(return_value=None))
    monkeypatch.setattr(youtube_pool, "set_cached", AsyncMock())
    monkeypatch.setattr(youtube_pool, "delete_cached", AsyncMock())
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions() as db:
        yield db
    await engine.dispose()


def row(key, data, *, api="youtube", days=1):
    return APICacheEntry(
        cache_key=key,
        api_name=api,
        data=json.dumps(data),
        updated_at=datetime.now(UTC) - timedelta(days=days),
    )


async def test_cold_discovery_recovers_only_recent_legacy_metadata(cache_db):
    cache_db.add_all(
        [
            row(youtube_pool.LEGACY_THUMBNAILS, {CID: THUMB}),
            row(
                f"{youtube_pool.LEGACY_CHANNEL_PREFIX}{CID}:max:10",
                {"videos": [video(), {**video(vid="bbbbbbbbbbb"), "title": "Private video"}]},
            ),
            row(
                f"{youtube_pool.LEGACY_CHANNEL_PREFIX}{OTHER}:max:10",
                {"videos": [video(OTHER)]},
                days=29,
            ),
        ]
    )
    await cache_db.commit()
    feed = await youtube_pool.discovery(cache_db)
    assert feed["status"] == "unavailable"
    assert feed["videos"] == []
    assert len(feed["fallback_videos"]) == 1
    assert feed["fallback_videos"][0]["video_id"] == VID
    assert "has_captions" not in feed["fallback_videos"][0]
    assert feed["channels"][0]["thumbnail"] == THUMB
    assert feed["channels"][1]["thumbnail"] == ""
    assert youtube_pool.set_cached.await_args.kwargs["ttl"] == 30
    req = Request(
        {
            "type": "http",
            "scheme": "https",
            "server": ("lexilingo.me", 443),
            "path": "/",
            "headers": [],
        }
    )
    payload = await youtube.discovery_feed(req, cache_db)
    url = httpx.URL(payload["channels"][0]["thumbnail"])
    assert url.path.endswith("/podcasts/proxy/image")
    assert url.params["url"] == THUMB
    assert payload["fallback_videos"][0]["thumbnail_url"].startswith("https://lexilingo.me/")


async def test_snapshot_channel_pagination_survives_disabled_key(cache_db, monkeypatch):
    videos = [video(vid=f"{i:011d}") for i in range(15)]
    snapshot = row(
        f"youtube:pool:{CID}",
        {"name": "BBC", "thumbnail": THUMB, "videos": videos},
        api=youtube_pool.POOL,
    )
    cache_db.add(snapshot)
    await cache_db.commit()
    monkeypatch.setattr(youtube.settings, "YOUTUBE_API_KEY", None)
    req = Request(
        {
            "type": "http",
            "scheme": "https",
            "server": ("lexilingo.me", 443),
            "path": "/",
            "headers": [],
        }
    )
    with patch.object(
        youtube.APICacheService, "get_or_fetch", AsyncMock(side_effect=HTTPException(503))
    ):
        first = await youtube.get_channel_videos(req, CID, 10, None, cache_db)
        assert first["source"] == "pool"
        assert first["is_stale"] is True
        assert len(first["data"]["videos"]) == 10
        token = first["data"]["next_page_token"]
        second = await youtube.get_channel_videos(req, CID, 10, token, cache_db)
        assert len(second["data"]["videos"]) == 5
        assert second["data"]["next_page_token"] is None
        snapshot.updated_at = datetime.now(UTC)
        await cache_db.commit()
        with pytest.raises(HTTPException) as expired:
            await youtube.get_channel_videos(req, CID, 10, token, cache_db)
        assert expired.value.status_code == 409


async def test_rejected_key_uses_shared_short_cooldown_and_recovers_on_rotation(monkeypatch):
    cache = {}

    async def store(key, value, ttl):
        assert ttl == 300
        assert "mock-key" not in key
        cache[key] = value

    monkeypatch.setattr(youtube_upstream, "set_cached", store)
    monkeypatch.setattr(youtube_upstream, "get_cached", AsyncMock(side_effect=cache.get))
    monkeypatch.setattr(youtube_upstream.settings, "YOUTUBE_API_KEY", "mock-key")
    await youtube_upstream.ensure_available()
    response = httpx.Response(
        400, json={"error": {"message": "API key not valid", "status": "INVALID_ARGUMENT"}}
    )
    await youtube_upstream.remember_rejection(response)
    with pytest.raises(HTTPException) as unavailable:
        await youtube_upstream.ensure_available()
    assert unavailable.value.status_code == 503
    monkeypatch.setattr(youtube_upstream.settings, "YOUTUBE_API_KEY", "new-key")
    await youtube_upstream.ensure_available()


async def test_guard_serves_stale_without_billing_and_never_extends_legacy_age(
    cache_db, monkeypatch
):
    entry = row("test:channel", {"videos": [video()]})
    cache_db.add(entry)
    await cache_db.commit()
    monkeypatch.setattr(api_cache_service.RedisClient, "get_instance", AsyncMock(return_value=None))
    monkeypatch.setattr(
        api_cache_service.QuotaManager, "check_status", AsyncMock(return_value=QuotaStatus.NORMAL)
    )
    record = AsyncMock()
    monkeypatch.setattr(api_cache_service.QuotaManager, "record_request", record)
    service = APICacheService(cache_db)
    fetch = AsyncMock(side_effect=AssertionError("No upstream call"))
    guard = AsyncMock(side_effect=HTTPException(503))
    kwargs = dict(
        cache_key=entry.cache_key,
        api_name="youtube",
        fetch_fn=fetch,
        cost=1,
        before_fetch=guard,
        db_ttl=60,
        max_stale_age=28 * 86400,
    )
    cached = await service.get_or_fetch(**kwargs)
    assert cached.source == "db_stale"
    assert cached.data["videos"] == [video()]
    assert record.await_count == fetch.await_count == 0
    original_timestamp = entry.updated_at
    await service._bump_hit_count(entry)
    await cache_db.refresh(entry)
    assert entry.updated_at == original_timestamp
    assert entry.hit_count == 1
    entry.updated_at -= timedelta(days=28)
    await cache_db.commit()
    with pytest.raises(HTTPException):
        await service.get_or_fetch(**kwargs)
    assert record.await_count == fetch.await_count == 0


async def test_failed_worker_preserves_prior_validated_snapshot(cache_db, monkeypatch):
    snapshot = row(
        f"youtube:pool:{CID}",
        {"name": "BBC", "thumbnail": THUMB, "videos": [video()]},
        api=youtube_pool.POOL,
    )
    cache_db.add(snapshot)
    await cache_db.commit()
    monkeypatch.setattr(youtube_pool.settings, "YOUTUBE_API_KEY", "mock-key")
    monkeypatch.setattr(youtube_pool, "ensure_available", AsyncMock())
    monkeypatch.setattr(youtube_pool.QuotaManager, "can_proceed", AsyncMock(return_value=True))
    attempted = AsyncMock()
    monkeypatch.setattr(youtube_pool.QuotaManager, "record_request", attempted)
    real_client = httpx.AsyncClient
    calls = []

    def rejected(request):
        calls.append(request.url.path)
        assert request.headers["x-goog-api-key"] == "mock-key"
        return httpx.Response(400, json={"error": {"message": "API key not valid"}})

    monkeypatch.setattr(
        youtube_pool.httpx,
        "AsyncClient",
        lambda **kw: real_client(transport=httpx.MockTransport(rejected), **kw),
    )
    summary = await youtube_pool.sync_pool(cache_db)
    assert summary["errors"] == 2
    assert len(calls) == attempted.await_count == 1
    feed = await youtube_pool.discovery(cache_db)
    assert feed["status"] == "partial"
    assert feed["videos"][0]["video_id"] == VID


async def test_healthy_channel_preserves_google_pagination(cache_db):
    cache_db.add(
        row(
            f"youtube:pool:{CID}",
            {"name": "BBC", "thumbnail": THUMB, "videos": [video()]},
            api=youtube_pool.POOL,
            days=0,
        )
    )
    await cache_db.commit()
    req = Request(
        {
            "type": "http",
            "scheme": "https",
            "server": ("lexilingo.me", 443),
            "path": "/",
            "headers": [],
        }
    )
    from app.services.api_cache_service import CacheResult

    data = {"videos": [video()], "next_page_token": "google-page", "total_results": 400}
    with patch.object(
        youtube.APICacheService,
        "get_or_fetch",
        AsyncMock(return_value=CacheResult(data=data, source="redis", is_stale=False)),
    ):
        result = await youtube.get_channel_videos(req, CID, 10, None, cache_db)
        assert result["data"]["next_page_token"] == "google-page"
        assert result["data"]["total_results"] == 400
        assert result["source"] == "redis"
