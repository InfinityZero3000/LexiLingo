"""Quota-free discovery reads and scheduled YouTube uploads snapshots."""

from datetime import timedelta
from unittest.mock import AsyncMock

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.models.api_cache import APICacheEntry
from app.models.app_setting import AppSetting
from app.core.youtube_catalog import CURATED_CHANNELS
from app.services import youtube_pool as pool

CID = "UC" + "x" * 22
VID = "abcdefghijk"
ADMIN = "/api/v1/admin/youtube-pool"


def _item():
    return {
        "id": VID,
        "snippet": {
            "channelId": CID,
            "title": "B2 grammar practice",
            "defaultAudioLanguage": "en-GB",
        },
        "status": {"privacyStatus": "public", "embeddable": True},
        "contentDetails": {"caption": "true", "duration": "PT5M"},
        "statistics": {"viewCount": "101"},
    }


@pytest.mark.parametrize(
    "section,field,value",
    [
        ("status", "privacyStatus", "private"),
        ("status", "embeddable", False),
        ("snippet", "channelId", "other"),
        ("snippet", "defaultAudioLanguage", "fr"),
        ("snippet", "liveBroadcastContent", "live"),
        ("contentDetails", "contentRating", {"ytRating": "ytAgeRestricted"}),
    ],
)
def test_filters_ineligible_videos(section, field, value):
    item = _item()
    item[section][field] = value
    assert pool._video(item, CID) is None


@pytest.fixture
def upstream(monkeypatch):
    calls = []

    def handle(request):
        assert request.headers["x-goog-api-key"] == "mock-key"
        assert "key" not in request.url.params
        resource = request.url.path.split("/")[-1]
        calls.append(resource)
        if resource == "channels":
            items = [
                {
                    "id": CID,
                    "snippet": {"title": "Test Channel"},
                    "contentDetails": {"relatedPlaylists": {"uploads": "uploads-id"}},
                }
            ]
        elif resource == "playlistItems":
            assert request.url.params["playlistId"] == "uploads-id"
            items = [{"contentDetails": {"videoId": VID}}] * 2
        else:
            assert resource == "videos"
            assert request.url.params["id"] == VID
            items = [_item()]
        return httpx.Response(200, json={"items": items})

    client = httpx.AsyncClient
    monkeypatch.setattr(
        pool.httpx,
        "AsyncClient",
        lambda **kw: client(
            transport=httpx.MockTransport(handle),
            **kw,
        ),
    )
    monkeypatch.setattr(pool.settings, "YOUTUBE_API_KEY", "mock-key")
    monkeypatch.setattr(pool.QuotaManager, "can_proceed", AsyncMock(return_value=True))
    monkeypatch.setattr(pool.QuotaManager, "record_request", AsyncMock())
    monkeypatch.setattr(pool, "get_cached", AsyncMock(return_value=None))
    monkeypatch.setattr(pool, "set_cached", AsyncMock())
    monkeypatch.setattr(pool, "delete_cached", AsyncMock())
    return calls


@pytest.fixture
async def synced(db_session, upstream):
    db_session.add(AppSetting(key=pool.SOURCES, value=[CID]))
    await db_session.commit()
    assert (await pool.sync_pool(db_session))["fetched"] == 1
    assert upstream == ["channels", "playlistItems", "videos"]
    return await db_session.scalar(select(APICacheEntry).where(APICacheEntry.api_name == pool.POOL))


async def test_reads_and_repeat_sync_use_no_quota(
    db_session, async_client, auth_headers, synced, upstream
):
    assert (await pool.sync_pool(db_session))["cached"] == 1
    for _ in range(2):
        response = await async_client.get("/api/v1/youtube/discovery", headers=auth_headers)
        assert response.status_code == 200, response.text
        data = response.json()
        payload = data.get("data", data)
        assert payload["channels"][0]["count"] == 1
        (video,) = payload["videos"]
        assert video["video_id"] == VID
        assert video["estimated_level"] == "B2"
        assert video["topic"] == "grammar"
        assert video["has_captions"] and video["views"] == 101
    assert len(upstream) == pool.QuotaManager.record_request.await_count == 3
    assert pool.QuotaManager.can_proceed.await_count == 3


async def test_failure_keeps_last_good_snapshot_until_expiry(db_session, synced, upstream):
    synced.updated_at -= timedelta(days=1)
    await db_session.commit()
    pool.QuotaManager.can_proceed.return_value = False
    assert (await pool.sync_pool(db_session))["errors"] == 1
    assert (await pool.discovery(db_session))["videos"][0]["video_id"] == VID
    synced.updated_at -= pool.MAX_AGE
    await db_session.commit()
    assert (await pool.discovery(db_session))["videos"] == []
    await pool.sync_pool(db_session)
    assert await db_session.get(APICacheEntry, synced.id) is None
    assert len(upstream) == 3


def test_admin_rejects_non_channel_ids():
    from app.routes.admin_system import YouTubeSources

    valid = [f"UC{i:022d}" for i in range(51)]
    assert len(YouTubeSources(channel_ids=valid[:50]).channel_ids) == 50
    for ids in [[], [CID, CID], valid]:
        with pytest.raises(ValidationError):
            YouTubeSources(channel_ids=ids)
    for invalid in ["@handle", "https://youtube.com/" + CID, CID[:-1]]:
        with pytest.raises(ValidationError):
            YouTubeSources(channel_ids=[invalid])


async def test_source_removal_and_reset(
    db_session, async_client, super_admin_headers, synced, monkeypatch
):
    from app.tasks.content_prefetch_schedule import prefetch_youtube_task

    monkeypatch.setattr(prefetch_youtube_task, "apply_async", lambda **kwargs: None)
    status = await async_client.get(ADMIN, headers=super_admin_headers)
    assert status.status_code == 200
    assert status.json()["videos"] == status.json()["captioned"] == 1
    other = "UC" + "y" * 22
    response = await async_client.put(
        ADMIN, headers=super_admin_headers, json={"channel_ids": [other]}
    )
    assert response.status_code == 200, response.text
    assert response.json()["queued"] is True
    assert await pool.sources(db_session) == [other]
    assert (await pool.discovery(db_session))["videos"] == []
    await pool.sync_pool(db_session)
    assert await db_session.get(APICacheEntry, synced.id) is None
    await db_session.delete(await db_session.get(AppSetting, pool.SOURCES))
    await db_session.commit()
    assert await pool.sources(db_session) == [c["id"] for c in CURATED_CHANNELS]
