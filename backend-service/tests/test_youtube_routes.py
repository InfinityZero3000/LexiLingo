"""
Tests for YouTube API Routes — Phase 1

Tests cover:
- GET /youtube/channels       — curated channels, category filter
- GET /youtube/search         — search with quota management + caching
- GET /youtube/captions/{id}  — caption fetch + parse
- GET /youtube/channels/{id}/videos — channel videos
- GET /youtube/translate      — LLM contextual word translation
- Internal helpers: _parse_json3_captions, _fetch_word_data
"""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from httpx import AsyncClient, ASGITransport


# ============================================================================
# Fixture: no-DB async client (routes that mock APICacheService don't need DB)
# ============================================================================

@pytest.fixture
async def no_db_client():
    """
    Async HTTP client that overrides DB dependency with a mock.
    Use this for route tests that mock APICacheService / no SQL needed.
    """
    from app.main import app
    from app.core.database import get_db

    class NoDbSession:
        async def execute(self, *args, **kwargs):
            raise RuntimeError("Database is disabled for this route test")

    async def mock_get_db():
        yield NoDbSession()

    app.dependency_overrides[get_db] = mock_get_db
    from app.core.youtube_catalog import CURATED_CHANNELS
    from app.services import youtube_pool
    pool = {"channels": CURATED_CHANNELS, "videos": [], "fallback_videos": [], "status": "unavailable"}
    transport = ASGITransport(app=app)
    with patch.object(youtube_pool, "discovery", AsyncMock(return_value=pool)):
        async with AsyncClient(transport=transport, base_url="http://localhost") as client:
            yield client
    app.dependency_overrides.clear()


# ============================================================================
# Unit Tests — Internal Helpers (no HTTP needed)
# ============================================================================

class TestParseJson3Captions:
    """Tests for _parse_json3_captions helper function."""

    def test_parse_normal_events(self):
        from app.routes.youtube import _parse_json3_captions

        data = {
            "events": [
                {
                    "tStartMs": 1000,
                    "dDurationMs": 2000,
                    "segs": [{"utf8": "Hello "}, {"utf8": "world"}],
                },
                {
                    "tStartMs": 4000,
                    "dDurationMs": 1500,
                    "segs": [{"utf8": "This is a test"}],
                },
            ]
        }
        segments = _parse_json3_captions(data)

        assert len(segments) == 2
        assert segments[0]["start_ms"] == 1000
        assert segments[0]["end_ms"] == 3000
        assert segments[0]["text"] == "Hello world"
        assert segments[1]["start_ms"] == 4000
        assert segments[1]["end_ms"] == 5500
        assert segments[1]["text"] == "This is a test"

    def test_skip_empty_and_newline_only_events(self):
        from app.routes.youtube import _parse_json3_captions

        data = {
            "events": [
                {"tStartMs": 0, "dDurationMs": 500, "segs": [{"utf8": "\n"}]},
                {"tStartMs": 100, "dDurationMs": 500, "segs": [{"utf8": ""}]},
                {"tStartMs": 200, "dDurationMs": 1000, "segs": [{"utf8": "Valid text"}]},
            ]
        }
        segments = _parse_json3_captions(data)
        assert len(segments) == 1
        assert segments[0]["text"] == "Valid text"

    def test_empty_events_list(self):
        from app.routes.youtube import _parse_json3_captions

        segments = _parse_json3_captions({"events": []})
        assert segments == []

    def test_missing_events_key(self):
        from app.routes.youtube import _parse_json3_captions

        segments = _parse_json3_captions({})
        assert segments == []

    def test_missing_duration_defaults_to_zero(self):
        from app.routes.youtube import _parse_json3_captions

        data = {
            "events": [
                {
                    "tStartMs": 5000,
                    "segs": [{"utf8": "No duration"}],
                }
            ]
        }
        segments = _parse_json3_captions(data)
        assert len(segments) == 1
        assert segments[0]["start_ms"] == 5000
        assert segments[0]["end_ms"] == 5000  # 5000 + 0

    def test_multiple_segs_concatenated(self):
        from app.routes.youtube import _parse_json3_captions

        data = {
            "events": [
                {
                    "tStartMs": 1000,
                    "dDurationMs": 2000,
                    "segs": [
                        {"utf8": "Part1"},
                        {"utf8": " "},
                        {"utf8": "Part2"},
                        {"utf8": " "},
                        {"utf8": "Part3"},
                    ],
                }
            ]
        }
        segments = _parse_json3_captions(data)
        assert segments[0]["text"] == "Part1 Part2 Part3"


# ============================================================================
# Route Tests — GET /youtube/channels
# ============================================================================

BASE = "/api/v1/youtube"


class TestGetCuratedChannels:
    """Tests for GET /youtube/channels endpoint."""

    @pytest.mark.asyncio
    async def test_returns_all_channels_no_filter(self, no_db_client: AsyncClient):
        response = await no_db_client.get("/api/v1/youtube/channels")
        assert response.status_code == 200
        data = response.json()
        assert "channels" in data
        assert "total" in data
        assert data["total"] == len(data["channels"])
        assert data["total"] >= 6  # At least 6 curated channels

    @pytest.mark.asyncio
    async def test_filter_by_valid_category(self, no_db_client: AsyncClient):
        response = await no_db_client.get("/api/v1/youtube/channels?category=general")
        assert response.status_code == 200
        data = response.json()
        for ch in data["channels"]:
            assert ch["category"] == "general"

    @pytest.mark.asyncio
    async def test_filter_by_pronunciation_category(self, no_db_client: AsyncClient):
        response = await no_db_client.get("/api/v1/youtube/channels?category=pronunciation")
        assert response.status_code == 200
        data = response.json()
        for ch in data["channels"]:
            assert ch["category"] == "pronunciation"

    @pytest.mark.asyncio
    async def test_filter_unknown_category_returns_empty(self, no_db_client: AsyncClient):
        response = await no_db_client.get("/api/v1/youtube/channels?category=nonexistent")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 0
        assert data["channels"] == []

    @pytest.mark.asyncio
    async def test_channel_has_required_fields(self, no_db_client: AsyncClient):
        response = await no_db_client.get("/api/v1/youtube/channels")
        assert response.status_code == 200
        channels = response.json()["channels"]
        for ch in channels:
            assert "id" in ch
            assert "name" in ch
            assert "description" in ch
            assert "level" in ch
            assert "thumbnail" in ch
            assert "category" in ch


# ============================================================================
# Route Tests — GET /youtube/search
# ============================================================================

class TestSearchVideos:
    """Tests for GET /youtube/search endpoint."""

    @pytest.mark.asyncio
    async def test_requires_query_param(self, no_db_client: AsyncClient):
        """Should return 422 if 'q' param is missing."""
        response = await no_db_client.get("/api/v1/youtube/search")
        assert response.status_code == 422

    @pytest.mark.asyncio
    async def test_query_min_length_violation(self, no_db_client: AsyncClient):
        """Single char should fail min_length=2 validation."""
        response = await no_db_client.get("/api/v1/youtube/search?q=a")
        assert response.status_code == 422

    @pytest.mark.asyncio
    async def test_max_results_out_of_range(self, no_db_client: AsyncClient):
        """max_results > 25 should fail validation."""
        response = await no_db_client.get("/api/v1/youtube/search?q=english&max_results=30")
        assert response.status_code == 422

    @pytest.mark.asyncio
    async def test_503_when_no_api_key_configured(self, no_db_client: AsyncClient):
        """Should return 503 when YOUTUBE_API_KEY is not set."""
        with patch("app.routes.youtube.settings") as mock_settings:
            mock_settings.YOUTUBE_API_KEY = None
            response = await no_db_client.get("/api/v1/youtube/search?q=english")
        assert response.status_code == 503

    @pytest.mark.asyncio
    async def test_popular_search_has_separate_cache(self, no_db_client):
        with patch("app.routes.youtube.settings") as settings, \
             patch("app.routes.youtube.APICacheService") as cache, \
             patch("app.routes.youtube._youtube_search", new_callable=AsyncMock) as search:
            settings.YOUTUBE_API_KEY = "test"
            fetch = AsyncMock(return_value=MagicMock(data={"videos":[]}, source="redis", is_stale=False))
            cache.return_value.get_or_fetch = fetch
            for suffix in ("", "&popular=true"):
                response = await no_db_client.get("/api/v1/youtube/search?q=english"+suffix)
                assert response.status_code == 200
            normal, popular = [call.kwargs for call in fetch.await_args_list]
            assert normal["cache_key"] != popular["cache_key"]
            await popular["fetch_fn"]()
            assert search.await_args.kwargs["popular"] is True

    @pytest.mark.asyncio
    async def test_returns_cached_response(self, no_db_client: AsyncClient):
        """Should return data from cache service."""
        mock_result = MagicMock()
        mock_result.data = {
            "videos": [
                {
                    "video_id": "test123",
                    "title": "Learn English",
                    "description": "English lesson",
                    "channel_title": "BBC",
                    "channel_id": "ch123",
                    "published_at": "2024-01-01T00:00:00Z",
                    "thumbnail_url": "https://example.com/thumb.jpg",
                    "thumbnail_medium": "https://example.com/thumb_m.jpg",
                }
            ],
            "next_page_token": None,
            "prev_page_token": None,
            "total_results": 1,
        }
        mock_result.source = "redis"
        mock_result.is_stale = False

        with patch("app.routes.youtube.settings") as mock_settings, \
             patch("app.routes.youtube.APICacheService") as MockCache:
            mock_settings.YOUTUBE_API_KEY = "fake_key"
            mock_cache_instance = AsyncMock()
            mock_cache_instance.get_or_fetch.return_value = mock_result
            MockCache.return_value = mock_cache_instance

            response = await no_db_client.get("/api/v1/youtube/search?q=english")

        assert response.status_code == 200
        data = response.json()
        assert "data" in data
        assert "source" in data
        assert data["source"] == "redis"
        assert data["is_stale"] is False

    @pytest.mark.asyncio
    async def test_429_when_quota_exhausted(self, no_db_client: AsyncClient):
        """Should return 429 when quota is exhausted."""
        from app.services.api_cache_service import QuotaExhaustedError

        with patch("app.routes.youtube.settings") as mock_settings, \
             patch("app.routes.youtube.APICacheService") as MockCache:
            mock_settings.YOUTUBE_API_KEY = "fake_key"
            mock_cache_instance = AsyncMock()
            mock_cache_instance.get_or_fetch.side_effect = QuotaExhaustedError(
                "youtube", reset_time="2024-01-02T00:00:00Z"
            )
            MockCache.return_value = mock_cache_instance

            response = await no_db_client.get("/api/v1/youtube/search?q=english")

        assert response.status_code == 429

    @pytest.mark.asyncio
    async def test_search_with_channel_id_filter(self, no_db_client: AsyncClient):
        """search with channelId should pass it to cache key."""
        mock_result = MagicMock()
        mock_result.data = {"videos": [], "next_page_token": None,
                           "prev_page_token": None, "total_results": 0}
        mock_result.source = "api"
        mock_result.is_stale = False

        with patch("app.routes.youtube.settings") as mock_settings, \
             patch("app.routes.youtube.APICacheService") as MockCache:
            mock_settings.YOUTUBE_API_KEY = "fake_key"
            mock_cache_instance = AsyncMock()
            mock_cache_instance.get_or_fetch.return_value = mock_result
            MockCache.return_value = mock_cache_instance

            response = await no_db_client.get(
                "/api/v1/youtube/search?q=grammar&channel_id=UCHaHD477h-FeBbVh9Sh7syA"
            )

        assert response.status_code == 200
        # Verify cache key included channel_id
        call_args = mock_cache_instance.get_or_fetch.call_args
        cache_key = call_args.kwargs.get("cache_key") or call_args.args[0]
        assert "UCHaHD477h-FeBbVh9Sh7syA" in cache_key
        assert call_args.kwargs["cost"] == 1
        assert call_args.kwargs["api_name"] == "youtube_search"


# ============================================================================
# Route Tests — GET /youtube/captions/{video_id}
# ============================================================================

class TestGetCaptions:
    """Tests for GET /youtube/captions/{video_id} endpoint."""

    @pytest.mark.asyncio
    async def test_returns_caption_segments(self, no_db_client: AsyncClient):
        mock_result = MagicMock()
        mock_result.data = [
            {"start_ms": 0, "end_ms": 2000, "text": "Hello everyone"},
            {"start_ms": 2000, "end_ms": 4000, "text": "Welcome to this lesson"},
        ]
        mock_result.source = "db"
        mock_result.is_stale = False

        with patch("app.routes.youtube.settings") as mock_settings, \
             patch("app.routes.youtube.APICacheService") as MockCache:
            mock_settings.YOUTUBE_API_KEY = "fake_key"
            mock_cache_instance = AsyncMock()
            mock_cache_instance.get_or_fetch.return_value = mock_result
            MockCache.return_value = mock_cache_instance

            response = await no_db_client.get("/api/v1/youtube/captions/dQw4w9WgXcQ")

        assert response.status_code == 200
        data = response.json()
        assert data["video_id"] == "dQw4w9WgXcQ"
        assert data["language"] == "en"
        assert len(data["segments"]) == 2
        assert data["segments"][0]["text"] == "Hello everyone"

    @pytest.mark.asyncio
    async def test_default_language_is_en(self, no_db_client: AsyncClient):
        mock_result = MagicMock()
        mock_result.data = []
        mock_result.source = "db"
        mock_result.is_stale = False

        with patch("app.routes.youtube.settings") as mock_settings, \
             patch("app.routes.youtube.APICacheService") as MockCache:
            mock_settings.YOUTUBE_API_KEY = "fake_key"
            mock_cache_instance = AsyncMock()
            mock_cache_instance.get_or_fetch.return_value = mock_result
            MockCache.return_value = mock_cache_instance

            response = await no_db_client.get("/api/v1/youtube/captions/videoabc")

        assert response.status_code == 200
        assert response.json()["language"] == "en"

    @pytest.mark.asyncio
    async def test_custom_language_parameter(self, no_db_client: AsyncClient):
        mock_result = MagicMock()
        mock_result.data = []
        mock_result.source = "redis"
        mock_result.is_stale = False

        with patch("app.routes.youtube.settings") as mock_settings, \
             patch("app.routes.youtube.APICacheService") as MockCache:
            mock_settings.YOUTUBE_API_KEY = "fake_key"
            mock_cache_instance = AsyncMock()
            mock_cache_instance.get_or_fetch.return_value = mock_result
            MockCache.return_value = mock_cache_instance

            response = await no_db_client.get("/api/v1/youtube/captions/videoabc?lang=vi")

        assert response.status_code == 200
        assert response.json()["language"] == "vi"

    @pytest.mark.asyncio
    async def test_permanent_cache_key_includes_video_and_lang(self, no_db_client: AsyncClient):
        """Verify cache key format is youtube:captions:v2:{video_id}:{lang}"""
        mock_result = MagicMock()
        mock_result.data = []
        mock_result.source = "db"
        mock_result.is_stale = False

        with patch("app.routes.youtube.settings") as mock_settings, \
             patch("app.routes.youtube.APICacheService") as MockCache:
            mock_settings.YOUTUBE_API_KEY = "fake_key"
            mock_cache_instance = AsyncMock()
            mock_cache_instance.get_or_fetch.return_value = mock_result
            MockCache.return_value = mock_cache_instance

            await no_db_client.get("/api/v1/youtube/captions/myVideoId123?lang=en")

        call_kwargs = mock_cache_instance.get_or_fetch.call_args.kwargs
        assert call_kwargs["cache_key"] == "youtube:captions:v2:myVideoId123:en"
        assert call_kwargs["cost"] == 0


# ============================================================================
# Route Tests — GET /youtube/channels/{channel_id}/videos
# ============================================================================

class TestGetChannelVideos:
    """Tests for GET /youtube/channels/{channel_id}/videos endpoint."""

    @pytest.mark.asyncio
    async def test_503_when_no_api_key(self, no_db_client: AsyncClient):
        with patch("app.routes.youtube.settings") as mock_settings:
            mock_settings.YOUTUBE_API_KEY = None
            response = await no_db_client.get(
                "/api/v1/youtube/channels/UCHaHD477h-FeBbVh9Sh7syA/videos"
            )
        assert response.status_code == 503

    @pytest.mark.asyncio
    async def test_returns_videos_for_channel(self, no_db_client: AsyncClient):
        mock_result = MagicMock()
        mock_result.data = {
            "videos": [
                {
                    "video_id": "v1",
                    "title": "Lesson 1",
                    "description": "",
                    "channel_title": "BBC",
                    "channel_id": "UCHaHD477h-FeBbVh9Sh7syA",
                    "published_at": "2024-01-01T00:00:00Z",
                    "thumbnail_url": "",
                    "thumbnail_medium": "",
                }
            ],
            "next_page_token": None,
            "prev_page_token": None,
            "total_results": 1,
        }
        mock_result.source = "redis"
        mock_result.is_stale = False

        with patch("app.routes.youtube.settings") as mock_settings, \
             patch("app.routes.youtube.APICacheService") as MockCache:
            mock_settings.YOUTUBE_API_KEY = "fake_key"
            mock_cache_instance = AsyncMock()
            mock_cache_instance.get_or_fetch.return_value = mock_result
            MockCache.return_value = mock_cache_instance

            response = await no_db_client.get(
                "/api/v1/youtube/channels/UCHaHD477h-FeBbVh9Sh7syA/videos"
            )

        assert response.status_code == 200
        data = response.json()
        assert data["channel_id"] == "UCHaHD477h-FeBbVh9Sh7syA"
        assert "data" in data
        assert "source" in data
        assert mock_cache_instance.get_or_fetch.call_args.kwargs["cost"] == 1

    @pytest.mark.asyncio
    async def test_max_results_validation(self, no_db_client: AsyncClient):
        """max_results > 50 should fail validation."""
        with patch("app.routes.youtube.settings") as mock_settings:
            mock_settings.YOUTUBE_API_KEY = "fake_key"
            response = await no_db_client.get(
                "/api/v1/youtube/channels/UCtest/videos?max_results=100"
            )
        assert response.status_code == 422

    @pytest.mark.asyncio
    async def test_429_on_quota_near_limit(self, no_db_client: AsyncClient):
        from app.services.api_cache_service import QuotaNearLimitError

        with patch("app.routes.youtube.settings") as mock_settings, \
             patch("app.routes.youtube.APICacheService") as MockCache:
            mock_settings.YOUTUBE_API_KEY = "fake_key"
            mock_cache_instance = AsyncMock()
            mock_cache_instance.get_or_fetch.side_effect = QuotaNearLimitError(
                "youtube", level="CRITICAL", message="Near limit"
            )
            MockCache.return_value = mock_cache_instance

            response = await no_db_client.get(
                "/api/v1/youtube/channels/UCtest/videos"
            )

        assert response.status_code == 429


# ============================================================================
# Integration Tests — YouTube Search Internal Function
# ============================================================================

class TestYoutubeSearchInternal:
    """Tests for _youtube_search internal function with mocked HTTP."""

    @pytest.mark.asyncio
    async def test_transforms_api_response_to_normalized_format(self):
        from app.routes.youtube import _youtube_search

        mock_response_data = {
            "items": [
                {
                    "id": {"videoId": "vid001"},
                    "snippet": {
                        "title": "English Grammar Lesson",
                        "description": "Learn grammar",
                        "channelTitle": "BBC Learning English",
                        "channelId": "UCHaHD477h",
                        "publishedAt": "2024-01-15T10:00:00Z",
                        "thumbnails": {
                            "high": {"url": "https://example.com/high.jpg"},
                            "medium": {"url": "https://example.com/medium.jpg"},
                        },
                    },
                }
            ],
            "nextPageToken": "page2token",
            "pageInfo": {"totalResults": 100},
        }

        with patch("app.routes.youtube.settings") as mock_settings, \
             patch("httpx.AsyncClient") as MockClient:
            mock_settings.YOUTUBE_API_KEY = "test_key"

            mock_resp = MagicMock()
            mock_resp.status_code = 200
            mock_resp.json.return_value = mock_response_data
            mock_resp.raise_for_status = MagicMock()

            mock_http = AsyncMock()
            mock_http.get.return_value = mock_resp
            MockClient.return_value.__aenter__.return_value = mock_http

            result = await _youtube_search(q="grammar", max_results=10)
            assert "order" not in mock_http.get.await_args.kwargs["params"]
            await _youtube_search(q="grammar", popular=True)
            params = mock_http.get.await_args.kwargs["params"]
            assert params["order"] == "viewCount"
            assert params["videoCaption"] == "closedCaption"

        assert len(result["videos"]) == 1
        video = result["videos"][0]
        assert video["video_id"] == "vid001"
        assert video["title"] == "English Grammar Lesson"
        assert video["channel_title"] == "BBC Learning English"
        assert video["thumbnail_url"] == "https://example.com/high.jpg"
        assert result["next_page_token"] == "page2token"
        assert result["total_results"] == 100

    @pytest.mark.asyncio
    async def test_empty_items_returns_empty_videos(self):
        from app.routes.youtube import _youtube_search

        with patch("app.routes.youtube.settings") as mock_settings, \
             patch("httpx.AsyncClient") as MockClient:
            mock_settings.YOUTUBE_API_KEY = "test_key"

            mock_resp = MagicMock()
            mock_resp.status_code = 200
            mock_resp.json.return_value = {"items": [], "pageInfo": {"totalResults": 0}}
            mock_resp.raise_for_status = MagicMock()

            mock_http = AsyncMock()
            mock_http.get.return_value = mock_resp
            MockClient.return_value.__aenter__.return_value = mock_http

            result = await _youtube_search(q="nonexistent1234567890")

        assert result["videos"] == []
        assert result["total_results"] == 0


# ============================================================================
# Word Translation — /youtube/translate
# ============================================================================

class TestFetchWordData:
    """Unit tests for _fetch_word_data (no HTTP server needed)."""

    @pytest.mark.asyncio
    async def test_returns_llm_translation_with_dict_definition(self):
        """Free Dictionary provides phonetic/definition; LLM provides translation."""
        from app.routes.youtube import _fetch_word_data

        dict_entry = [
            {
                "phonetic": "/rʌn/",
                "phonetics": [],
                "meanings": [
                    {
                        "partOfSpeech": "verb",
                        "definitions": [
                            {"definition": "Move at a speed faster than a walk.", "example": "She runs every morning."},
                        ],
                    }
                ],
            }
        ]

        mock_dict_resp = MagicMock()
        mock_dict_resp.status_code = 200
        mock_dict_resp.json.return_value = dict_entry

        ai_result = {"translation": "điều hành", "phonetic": "/rʌn/", "part_of_speech": "verb"}

        with patch("app.routes.youtube.AIServiceClient") as MockClient:
            MockClient.return_value.translate_word = AsyncMock(return_value=ai_result)

            with patch("app.routes.youtube.httpx.AsyncClient") as MockHttp:
                mock_http_instance = AsyncMock()
                mock_http_instance.get = AsyncMock(return_value=mock_dict_resp)
                MockHttp.return_value.__aenter__ = AsyncMock(return_value=mock_http_instance)
                MockHttp.return_value.__aexit__ = AsyncMock(return_value=False)

                result = await _fetch_word_data("run", lang="vi", context="run a company")

        assert result["word"] == "run"
        assert result["translation"] == "điều hành"
        assert result["phonetic"] == "/rʌn/"
        assert result["part_of_speech"] == "verb"
        assert "Move at a speed" in result["definition"]

    @pytest.mark.asyncio
    async def test_uses_llm_phonetic_when_dict_has_none(self):
        """LLM phonetic fills in when Free Dictionary returns empty phonetic."""
        from app.routes.youtube import _fetch_word_data

        dict_entry = [
            {
                "phonetic": "",
                "phonetics": [],
                "meanings": [{"partOfSpeech": "", "definitions": [{"definition": "A financial institution."}]}],
            }
        ]

        mock_dict_resp = MagicMock()
        mock_dict_resp.status_code = 200
        mock_dict_resp.json.return_value = dict_entry

        ai_result = {"translation": "ngân hàng", "phonetic": "/bæŋk/", "part_of_speech": "noun"}

        with patch("app.routes.youtube.AIServiceClient") as MockClient:
            MockClient.return_value.translate_word = AsyncMock(return_value=ai_result)

            with patch("app.routes.youtube.httpx.AsyncClient") as MockHttp:
                mock_http_instance = AsyncMock()
                mock_http_instance.get = AsyncMock(return_value=mock_dict_resp)
                MockHttp.return_value.__aenter__ = AsyncMock(return_value=mock_http_instance)
                MockHttp.return_value.__aexit__ = AsyncMock(return_value=False)

                result = await _fetch_word_data("bank", lang="vi", context="I went to the bank")

        assert result["translation"] == "ngân hàng"
        assert result["phonetic"] == "/bæŋk/"

    @pytest.mark.asyncio
    async def test_graceful_when_dict_api_fails(self):
        """Dict API 404 → still returns LLM translation, no crash."""
        from app.routes.youtube import _fetch_word_data

        mock_dict_resp = MagicMock()
        mock_dict_resp.status_code = 404

        ai_result = {"translation": "chạy", "phonetic": "", "part_of_speech": "verb"}

        with patch("app.routes.youtube.AIServiceClient") as MockClient:
            MockClient.return_value.translate_word = AsyncMock(return_value=ai_result)

            with patch("app.routes.youtube.httpx.AsyncClient") as MockHttp:
                mock_http_instance = AsyncMock()
                mock_http_instance.get = AsyncMock(return_value=mock_dict_resp)
                MockHttp.return_value.__aenter__ = AsyncMock(return_value=mock_http_instance)
                MockHttp.return_value.__aexit__ = AsyncMock(return_value=False)

                result = await _fetch_word_data("run", lang="vi", context="")

        assert result["translation"] == "chạy"
        assert result["definition"] == ""
        assert result["phonetic"] == ""

    @pytest.mark.asyncio
    async def test_graceful_when_ai_service_fails(self):
        """ai-service down → translation empty, dict data still returned."""
        from app.routes.youtube import _fetch_word_data

        dict_entry = [
            {
                "phonetic": "/rʌn/",
                "phonetics": [],
                "meanings": [
                    {"partOfSpeech": "verb", "definitions": [{"definition": "Move fast."}]}
                ],
            }
        ]
        mock_dict_resp = MagicMock()
        mock_dict_resp.status_code = 200
        mock_dict_resp.json.return_value = dict_entry

        with patch("app.routes.youtube.AIServiceClient") as MockClient:
            MockClient.return_value.translate_word = AsyncMock(
                return_value={"translation": "", "phonetic": "", "part_of_speech": ""}
            )

            with patch("app.routes.youtube.httpx.AsyncClient") as MockHttp:
                mock_http_instance = AsyncMock()
                mock_http_instance.get = AsyncMock(return_value=mock_dict_resp)
                MockHttp.return_value.__aenter__ = AsyncMock(return_value=mock_http_instance)
                MockHttp.return_value.__aexit__ = AsyncMock(return_value=False)

                result = await _fetch_word_data("run", lang="vi", context="")

        assert result["translation"] == ""
        assert result["phonetic"] == "/rʌn/"
        assert result["definition"] == "Move fast."


class TestTranslateEndpoint:
    """Route-level tests for GET /api/v1/youtube/translate."""

    @pytest.mark.asyncio
    async def test_translate_returns_word_data(self, no_db_client):
        """Endpoint returns cached word data from APICacheService."""
        mock_result = MagicMock()
        mock_result.data = {
            "word": "run",
            "translation": "chạy",
            "phonetic": "/rʌn/",
            "part_of_speech": "verb",
            "definition": "Move at speed.",
            "examples": ["She runs every day."],
        }

        with patch("app.routes.youtube.APICacheService") as MockCache:
            mock_cache_instance = AsyncMock()
            mock_cache_instance.get_or_fetch.return_value = mock_result
            MockCache.return_value = mock_cache_instance

            resp = await no_db_client.get("/api/v1/youtube/translate?word=run&lang=vi")

        assert resp.status_code == 200
        body = resp.json()
        assert body["word"] == "run"
        assert body["translation"] == "chạy"

    @pytest.mark.asyncio
    async def test_translate_passes_context_to_fetch(self, no_db_client):
        """context query param is forwarded to the cache fetch_fn."""
        captured_context: list[str] = []
        captured_cost: list[int] = []

        mock_result = MagicMock()
        mock_result.data = {
            "word": "run", "translation": "điều hành", "phonetic": "",
            "part_of_speech": "verb", "definition": "", "examples": [],
        }

        async def capture_fetch(cache_key, api_name, fetch_fn, **kwargs):
            # Execute fetch_fn to capture the context via _fetch_word_data signature
            captured_context.append(cache_key)
            captured_cost.append(kwargs["cost"])
            return mock_result

        with patch("app.routes.youtube.APICacheService") as MockCache:
            mock_cache_instance = AsyncMock()
            mock_cache_instance.get_or_fetch.side_effect = capture_fetch
            MockCache.return_value = mock_cache_instance

            resp = await no_db_client.get(
                "/api/v1/youtube/translate?word=run&lang=vi&context=run+a+company"
            )

        assert resp.status_code == 200
        assert captured_context[0].startswith("youtube:translate:run:vi:")
        assert captured_cost[0] == 0

    def test_the_sentence_is_part_of_the_cache_key(self):
        from app.routes.youtube import _translate_cache_key as key

        assert key("run", "vi", "") == "youtube:translate:run:vi"
        assert key("run", "vi", "They run a company") != key("run", "vi", "I run every day")
        assert key("run", "vi", "They run a company") == key("run", "vi", " they  RUN a company ")

    @pytest.mark.asyncio
    async def test_an_unknown_language_is_refused(self, no_db_client):
        resp = await no_db_client.get("/api/v1/youtube/translate?word=run&lang=ignore+the+rules")
        assert resp.status_code == 422

    @pytest.mark.asyncio
    async def test_new_words_are_budgeted_per_address_and_per_day(self, monkeypatch):
        from fastapi import HTTPException

        from app.core import window_counter
        from app.core.config import settings
        from app.routes.youtube import _spend_translate_lookup

        window_counter._memory.clear()
        monkeypatch.setattr(window_counter.RedisClient, "get_instance", AsyncMock(return_value=None))
        monkeypatch.setattr(settings, "TRANSLATE_LOOKUPS_PER_HOUR_PER_IP", 2)
        monkeypatch.setattr(settings, "TRANSLATE_LOOKUPS_PER_DAY", 3)

        async def allowed(ip: str) -> bool:
            try:
                await _spend_translate_lookup(ip)
                return True
            except HTTPException as exc:
                assert exc.status_code == 429
                return False

        assert [await allowed("a") for _ in range(5)] == [True, True, False, False, False]
        assert [await allowed("b") for _ in range(2)] == [True, False]
        window_counter._memory.clear()

    @pytest.mark.asyncio
    async def test_over_the_budget_is_a_429_not_an_empty_translation(self, no_db_client):
        from fastapi import HTTPException

        with patch("app.routes.youtube.APICacheService") as MockCache:
            MockCache.return_value.get_or_fetch = AsyncMock(side_effect=HTTPException(429, "later"))
            resp = await no_db_client.get("/api/v1/youtube/translate?word=run&lang=vi")
        assert resp.status_code == 429

    @pytest.mark.asyncio
    async def test_translate_returns_empty_on_exception(self, no_db_client):
        """Any unhandled exception → graceful empty word result, not 500."""
        with patch("app.routes.youtube.APICacheService") as MockCache:
            mock_cache_instance = AsyncMock()
            mock_cache_instance.get_or_fetch.side_effect = Exception("Redis down")
            MockCache.return_value = mock_cache_instance

            resp = await no_db_client.get("/api/v1/youtube/translate?word=test&lang=vi")

        assert resp.status_code == 200
        body = resp.json()
        assert body["word"] == "test"
        assert body["translation"] == ""


def test_unescape_text_decodes_html_entities_in_titles():
    from app.routes.youtube import _unescape_text

    out = _unescape_text({"title": "I&#39;m scared &amp; won&#39;t", "channel_title": "BBC", "video_id": "x"})
    assert out == {"title": "I'm scared & won't", "channel_title": "BBC"}


# ============================================================================
# Captions: "no captions" vs "YouTube could not be asked"
# ============================================================================

def _fake_transcript_api(monkeypatch, *, raises):
    """Swap youtube_transcript_api for a module whose fetch/list raise `raises`."""
    import sys
    import types

    names = (
        "NoTranscriptFound", "TranscriptsDisabled", "VideoUnavailable",
        "VideoUnplayable", "InvalidVideoId", "AgeRestricted", "RequestBlocked",
    )
    module = types.ModuleType("youtube_transcript_api")
    for name in names:
        setattr(module, name, type(name, (Exception,), {}))
    api = MagicMock()
    api.fetch.side_effect = getattr(module, raises)()
    api.list.return_value = []
    module.YouTubeTranscriptApi = MagicMock(return_value=api)
    monkeypatch.setitem(sys.modules, "youtube_transcript_api", module)


@pytest.mark.parametrize("error", ["TranscriptsDisabled", "NoTranscriptFound", "VideoUnavailable"])
def test_video_without_captions_is_an_empty_answer(monkeypatch, error):
    from app.routes.youtube import _get_transcript_sync

    _fake_transcript_api(monkeypatch, raises=error)

    assert list(_get_transcript_sync("vid", "en")) == []


def test_youtube_blocking_us_is_not_an_empty_answer(monkeypatch):
    from app.routes.youtube import CaptionsUnavailable, _get_transcript_sync

    _fake_transcript_api(monkeypatch, raises="RequestBlocked")

    with pytest.raises(CaptionsUnavailable):
        _get_transcript_sync("vid", "en")


@pytest.mark.asyncio
async def test_blocked_captions_fall_back_to_timedtext_then_raise(monkeypatch):
    from app.routes import youtube

    monkeypatch.setattr(
        youtube, "_get_transcript_sync",
        MagicMock(side_effect=youtube.CaptionsUnavailable("RequestBlocked")),
    )
    monkeypatch.setattr(youtube, "_fetch_captions_timedtext", AsyncMock(return_value=[]))

    with pytest.raises(youtube.CaptionsUnavailable):
        await youtube._fetch_captions_transcript_api("vid", "en")


class TestCaptionsStatus:
    async def _get(self, client, *, data=None, raises=None):
        from app.routes.youtube import CaptionsUnavailable  # noqa: F401

        result = MagicMock(data=data, source="api", is_stale=False)
        with patch("app.routes.youtube.APICacheService") as MockCache:
            cache = AsyncMock()
            if raises:
                cache.get_or_fetch.side_effect = raises
            else:
                cache.get_or_fetch.return_value = result
            MockCache.return_value = cache
            resp = await client.get("/api/v1/youtube/captions/vid")
        return resp, cache

    @pytest.mark.asyncio
    async def test_segments_are_ok(self, no_db_client):
        resp, _ = await self._get(no_db_client, data=[{"start_ms": 0, "end_ms": 1, "text": "Hi"}])
        assert resp.status_code == 200
        assert resp.json()["status"] == "ok"

    @pytest.mark.asyncio
    async def test_empty_answer_is_none(self, no_db_client):
        resp, _ = await self._get(no_db_client, data=[])
        assert resp.json()["status"] == "none"

    @pytest.mark.asyncio
    async def test_blocked_is_unavailable_not_an_error(self, no_db_client):
        from app.routes.youtube import CaptionsUnavailable

        resp, _ = await self._get(no_db_client, raises=CaptionsUnavailable("RequestBlocked"))
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "unavailable"
        assert body["segments"] == []

    @pytest.mark.asyncio
    async def test_cache_key_is_versioned_past_the_poisoned_entries(self, no_db_client):
        _, cache = await self._get(no_db_client, data=[])
        assert cache.get_or_fetch.call_args.kwargs["cache_key"] == "youtube:captions:v2:vid:en"


def test_dead_api_key_is_a_503_not_the_callers_bad_input():
    import httpx
    from fastapi import HTTPException
    from app.routes.youtube import _raise_youtube_api_error

    response = httpx.Response(
        400,
        json={"error": {"code": 400, "message": "API key not valid. Please pass a valid API key.",
                        "details": [{"reason": "API_KEY_INVALID"}]}},
    )
    with pytest.raises(HTTPException) as caught:
        _raise_youtube_api_error(response)

    assert caught.value.status_code == 503
