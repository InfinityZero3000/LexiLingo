"""
YouTube API Routes — Video Search, Captions, and Curated Channels

Proxy endpoints that hide the YouTube Data API v3 key from the client.
All responses are cached via the 3-layer APICacheService.

Phase 1: YouTube Video Integration with Auto Subtitles.
"""

import asyncio
import hashlib
import ipaddress
import html
import logging
from typing import Literal, Optional
from urllib.parse import quote, urlsplit

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.ai_service_client import AIServiceClient
from app.core.config import settings
from app.core.database import get_db
from app.core.middleware import RateLimitMiddleware
from app.core.window_counter import count_in_window
from app.services.api_cache_service import (
    APICacheService,
    CacheResult,
    QuotaExhaustedError,
    QuotaNearLimitError,
)
from app.services.quota_manager import Priority
from app.services.youtube_upstream import ensure_available, remember_rejection
from app.core.youtube_catalog import YOUTUBE_API_BASE

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/youtube", tags=["YouTube"])

_YOUTUBE_API_ERROR_CODES = {
    400: status.HTTP_400_BAD_REQUEST,
    401: status.HTTP_401_UNAUTHORIZED,
    403: status.HTTP_503_SERVICE_UNAVAILABLE,
    404: status.HTTP_404_NOT_FOUND,
}

YOUTUBE_SEARCH_COST = 1
YOUTUBE_NO_DATA_API_COST = 0


def _unescape_text(video: dict) -> dict:
    # search.list returns HTML-escaped snippet text ("I&#39;m"); cached rows hold it too.
    return {k: html.unescape(video[k]) if isinstance(video.get(k), str) else video.get(k)
            for k in ("title", "description", "channel_title") if k in video}


def _raise_youtube_api_error(response: httpx.Response) -> None:
    """Convert a non-200 YouTube API response into an HTTPException."""
    try:
        detail_json = response.json()
        msg = (
            detail_json.get("error", {}).get("message")
            or detail_json.get("error", {}).get("errors", [{}])[0].get("reason")
            or response.text[:200]
        )
    except Exception:
        msg = response.text[:200] or f"HTTP {response.status_code}"

    http_code = _YOUTUBE_API_ERROR_CODES.get(
        response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE
    )
    if "API key not valid" in msg or "API_KEY_INVALID" in response.text:
        # Our key is dead, not the caller's input: say 503 and make ops see it.
        logger.error("YouTube API credential rejected by Google (API_KEY_INVALID)")
        http_code = status.HTTP_503_SERVICE_UNAVAILABLE
    else:
        logger.warning(f"YouTube API error {response.status_code}: {msg}")
    raise HTTPException(status_code=http_code, detail=f"YouTube API: {msg}")



@router.get("/channels")
async def get_curated_channels(
    request: Request,
    category: Optional[str] = Query(None, description="Filter by category"),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Compatibility endpoint backed by the same quota-free worker snapshot."""
    from app.services.youtube_pool import discovery

    pool = await discovery(db)
    channels = [
        {**ch, "thumbnail": _proxy_url(ch["thumbnail"], request)}
        for ch in pool["channels"]
        if not category or ch["category"] == category
    ]
    return {"channels": channels, "total": len(channels)}


# ============================================================================
# Video Search (1 call from the dedicated search budget)
# ============================================================================

def _proxy_url(url: str, request: Request) -> str:
    if not url:
        return ""
    try:
        parsed = urlsplit(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return ""
        host = parsed.hostname
    except (TypeError, ValueError):
        return ""
    if any(host == domain or host.endswith("." + domain)
           for domain in ("youtube.com", "ytimg.com", "googleusercontent.com", "ggpht.com")):
        base_url = str(request.base_url).rstrip("/")
        api_prefix = settings.API_V1_PREFIX.strip("/")
        return f"{base_url}/{api_prefix}/podcasts/proxy/image?url={quote(url, safe='')}"
    return url


def _video_payload(video: dict, request: Request) -> dict:
    return {
        **video, **_unescape_text(video),
        "thumbnail_url": _proxy_url(video.get("thumbnail_url") or video.get("thumbnail_medium", ""), request),
        "thumbnail_medium": _proxy_url(video.get("thumbnail_medium", ""), request),
    }


@router.get("/discovery")
async def discovery_feed(request: Request, db: AsyncSession = Depends(get_db, scope="function")):
    """Read the worker snapshot. Even a cold miss never fetches from YouTube."""
    from app.services.youtube_pool import discovery

    pool = await discovery(db)
    return {
        "channels": [{**ch, "thumbnail": _proxy_url(ch["thumbnail"], request)}
                     for ch in pool["channels"]],
        "videos": [_video_payload(video, request) for video in pool["videos"]],
        "fallback_videos": [_video_payload(video, request) for video in pool["fallback_videos"]],
        "status": pool["status"],
    }


@router.get("/search")
async def search_videos(
    request: Request,
    q: str = Query(..., min_length=2, max_length=200, description="Search query"),
    max_results: int = Query(10, ge=1, le=25),
    channel_id: Optional[str] = Query(None, description="Filter by channel ID"),
    page_token: Optional[str] = Query(None, description="Pagination token"),
    popular: bool = Query(False, description="Order by view count instead of relevance"),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """
    Search YouTube videos (proxied through backend to hide API key).

    Quota cost: 1 call from the dedicated search budget.
    Cache: Redis 6h, DB 12h, SQLite 24h on client.
    """
    cache_parts = [f"q:{q}", f"max:{max_results}"]
    if channel_id:
        cache_parts.append(f"ch:{channel_id}")
    if page_token:
        cache_parts.append(f"page:{page_token}")
    if popular:
        cache_parts.append("order:viewCount")
    cache_key = f"youtube:search:{':'.join(cache_parts)}"

    cache_service = APICacheService(db)

    try:
        result = await cache_service.get_or_fetch(
            cache_key=cache_key,
            api_name="youtube_search",
            fetch_fn=lambda: _youtube_search(
                q=q,
                popular=popular,
                max_results=max_results,
                channel_id=channel_id,
                page_token=page_token,
            ),
            priority=Priority.HIGH,
            cost=YOUTUBE_SEARCH_COST if settings.YOUTUBE_API_KEY else 0,
            redis_ttl=21600,    # 6 hours
            db_ttl=43200,       # 12 hours
            before_fetch=ensure_available,
            max_stale_age=28 * 86400,
        )
        data_copy = dict(result.data) if result and result.data else {}
        if "videos" in data_copy:
            data_copy["videos"] = [
                _video_payload(video, request) for video in data_copy["videos"]
            ]
        return {
            "data": data_copy,
            "source": result.source,
            "is_stale": result.is_stale,
        }
    except QuotaExhaustedError as e:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(e),
            headers={"Retry-After": e.reset_time},
        )
    except QuotaNearLimitError as e:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(e),
        )
    except HTTPException:
        raise
    except httpx.TimeoutException:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="YouTube API request timed out.",
        )
    except Exception as e:
        logger.error(f"Unexpected error in YouTube search: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="YouTube service temporarily unavailable.",
        )


# ============================================================================
# Video Captions — via youtube-transcript-api (no OAuth needed)
# ============================================================================

@router.get("/captions/{video_id}")
async def get_captions(
    video_id: str,
    lang: str = Query("en", description="Caption language code"),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """
    Fetch captions/subtitles for a YouTube video.

    Uses youtube-transcript-api (no OAuth, no quota cost).
    Cache: 7 days Redis, 1 year DB (captions rarely change).

    Returns list of caption segments with start/end times.
    """
    # v2: v1 entries cached YouTube blocking as "no captions" for 7 days / 1 year
    cache_key = f"youtube:captions:v2:{video_id}:{lang}"
    cache_service = APICacheService(db)

    try:
        result = await cache_service.get_or_fetch(
            cache_key=cache_key,
            api_name="youtube",
            fetch_fn=lambda: _fetch_captions_transcript_api(video_id, lang),
            priority=Priority.HIGH,
            cost=YOUTUBE_NO_DATA_API_COST,
            redis_ttl=604800,       # 7 days
            db_ttl=31536000,        # 1 year
        )
        segments = result.data if result else []
        return {
            "video_id": video_id,
            "language": lang,
            "segments": segments,
            "status": "ok" if segments else "none",
            "source": result.source if result else "error",
            "is_stale": result.is_stale if result else False,
        }
    except CaptionsUnavailable:
        return {
            "video_id": video_id,
            "language": lang,
            "segments": [],
            "status": "unavailable",
            "source": "error",
            "is_stale": False,
        }
    except QuotaExhaustedError as e:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(e),
        )


# ============================================================================
# Channel Videos (1 unit per playlistItems.list)
# ============================================================================

async def _fetch_channel_videos_from_playlist(
    channel_id: str,
    max_results: int = 10,
    page_token: Optional[str] = None,
) -> dict:
    """
    Fetch channel videos from its uploads playlist (much cheaper than search).
    """
    if not settings.YOUTUBE_API_KEY:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="YouTube API key not configured.",
        )

    if len(channel_id) > 1 and channel_id[1] == 'C':
        playlist_id = channel_id[0] + 'U' + channel_id[2:]
    else:
        playlist_id = channel_id

    params = {
        "part": "snippet",
        "playlistId": playlist_id,
        "maxResults": max_results,
    }
    if page_token:
        params["pageToken"] = page_token

    async with httpx.AsyncClient(timeout=15.0) as client:
        response = await client.get(f"{YOUTUBE_API_BASE}/playlistItems", params=params, headers={"X-Goog-Api-Key": settings.YOUTUBE_API_KEY})
        if response.status_code != 200:
            await remember_rejection(response)
            # A channel browse must not silently spend the separate search budget.
            _raise_youtube_api_error(response)
        data = response.json()

    videos = []
    for item in data.get("items", []):
        snippet = item.get("snippet", {})
        video_id = snippet.get("resourceId", {}).get("videoId", "")
        if not video_id or snippet.get("title", "").strip().lower() in ("", "private video", "deleted video"):
            continue
        videos.append({
            "video_id": video_id,
            "title": snippet.get("title", ""),
            "description": snippet.get("description", ""),
            "channel_title": snippet.get("channelTitle", ""),
            "channel_id": snippet.get("channelId", ""),
            "published_at": snippet.get("publishedAt", ""),
            "thumbnail_url": (snippet.get("thumbnails", {}).get("high") or snippet.get("thumbnails", {}).get("medium") or snippet.get("thumbnails", {}).get("default") or {}).get("url", ""),
            "thumbnail_medium": snippet.get("thumbnails", {}).get("medium", {}).get("url", ""),
        })

    return {
        "videos": videos,
        "next_page_token": data.get("nextPageToken"),
        "prev_page_token": data.get("prevPageToken"),
        "total_results": data.get("pageInfo", {}).get("totalResults", 0),
    }


@router.get("/channels/{channel_id}/videos")
async def get_channel_videos(
    request: Request,
    channel_id: str,
    max_results: int = Query(10, ge=1, le=50),
    page_token: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """
    Get latest videos from a specific YouTube channel.

    Quota cost: 1 unit.
    Cache: Redis 12h, DB 24h.
    """
    cache_parts = [f"ch:{channel_id}", f"max:{max_results}"]
    if page_token:
        cache_parts.append(f"page:{page_token}")
    cache_key = f"youtube:channel_videos:{':'.join(cache_parts)}"

    cache_service = APICacheService(db)

    try:
        from app.services.youtube_pool import channel_snapshot_page

        pool_token = bool(page_token and page_token.startswith("pool:"))

        async def pool_result() -> CacheResult | None:
            # The optional fallback must not break an otherwise usable legacy
            # cache when the worker snapshot store is temporarily unavailable.
            try:
                data = await channel_snapshot_page(db, channel_id, max_results, page_token)
            except Exception as exc:
                logger.warning("YouTube pool read unavailable (%s)", type(exc).__name__)
                return None
            if data is None:
                return None
            return CacheResult(
                data={k: v for k, v in data.items() if k != "_is_stale"},
                source="pool",
                is_stale=data["_is_stale"],
            )

        if pool_token:
            result = await pool_result()
            if result is None:
                raise HTTPException(status_code=409, detail="Video list updated. Reload this channel.")
        else:
            # Preserve normal upstream pagination. Only consult the bounded
            # worker snapshot when the initial live/cache request fails or is stale.
            try:
                result = await cache_service.get_or_fetch(
                    cache_key=cache_key,
                    api_name="youtube",
                    fetch_fn=lambda: _fetch_channel_videos_from_playlist(
                        channel_id=channel_id,
                        max_results=max_results,
                        page_token=page_token,
                    ),
                    priority=Priority.MEDIUM,
                    cost=1 if settings.YOUTUBE_API_KEY else 0,
                    redis_ttl=43200,    # 12 hours
                    db_ttl=86400,       # 24 hours
                    before_fetch=ensure_available,
                    max_stale_age=28 * 86400,
                )
            except (HTTPException, httpx.HTTPError, QuotaExhaustedError, QuotaNearLimitError):
                fallback = await pool_result() if not page_token else None
                if fallback is None:
                    raise
                result = fallback
            else:
                if result.is_stale and not page_token:
                    result = await pool_result() or result
        data_copy = dict(result.data) if result and result.data else {}
        if "videos" in data_copy:
            data_copy["videos"] = [
                _video_payload(video, request) for video in data_copy["videos"]
            ]
        return {
            "channel_id": channel_id,
            "data": data_copy,
            "source": result.source,
            "is_stale": result.is_stale,
        }
    except (QuotaExhaustedError, QuotaNearLimitError) as e:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(e),
        )
    except HTTPException:
        raise
    except httpx.TimeoutException:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="YouTube API request timed out.",
        )
    except Exception as e:
        logger.error(f"Unexpected error fetching channel videos {channel_id}: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="YouTube service temporarily unavailable.",
        )


# ============================================================================
# Word Translate / Dictionary Lookup (Free — no API key needed)
# ============================================================================

def _translate_cache_key(word: str, lang: str, context: str) -> str:
    """The sentence decides the meaning ("run a company"), so it is part of the key."""
    key = f"youtube:translate:{word}:{lang}"
    sentence = " ".join(context.lower().split())
    return f"{key}:{hashlib.sha256(sentence.encode()).hexdigest()[:16]}" if sentence else key


def _network(client_ip: str) -> str:
    """One home or phone owns a whole IPv6 /64, so its addresses share one allowance."""
    try:
        address = ipaddress.ip_address(client_ip)
    except ValueError:
        return client_ip
    if address.version == 4:
        return client_ip
    return str(ipaddress.ip_network((address, 64), strict=False))


async def _spend_translate_lookup(client_ip: str) -> None:
    """429 once this address, or everyone together, used up the lookups that cost an LLM call."""
    client_ip = _network(client_ip)
    per_ip = await count_in_window(f"rl:translate:{client_ip}", 3600)
    # Counted after the per-address checks, so one address cannot use up everyone's day.
    if (
        per_ip <= settings.TRANSLATE_LOOKUPS_PER_HOUR_PER_IP
        and await count_in_window(f"rl:translate:day:{client_ip}", 86400)
        <= settings.TRANSLATE_LOOKUPS_PER_DAY_PER_IP
    ):
        if await count_in_window("rl:translate:all", 86400) <= settings.TRANSLATE_LOOKUPS_PER_DAY:
            return
        logger.warning("Daily translate lookups used up (%s)", settings.TRANSLATE_LOOKUPS_PER_DAY)
    raise HTTPException(
        status.HTTP_429_TOO_MANY_REQUESTS,
        "Too many new words looked up; try again later",
        headers={"Retry-After": "600"},
    )


@router.get("/translate")
async def translate_word(
    request: Request,
    word: str = Query(..., min_length=1, max_length=100),
    lang: Literal["vi", "en", "es", "fr", "ja", "ko", "zh"] = Query("vi", description="Target language code"),
    context: str = Query("", max_length=500, description="Caption sentence the word appears in"),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """
    Look up an English word: phonetic + definition + contextual translation.

    Sources:
    - https://api.dictionaryapi.dev  — English definition, IPA, examples (always free)
    - ai-service /ai/translate       — LLM contextual translation (Groq → Ollama fallback)

    Cache: 30-day Redis, 90-day DB (word meanings rarely change).
    A lookup without a translation is returned but not stored, so the next tap tries again.
    Returns gracefully on lookup failure (empty fields, never 5xx); 429 over the lookup budget.
    """
    clean_word = word.lower().strip()
    cache_key = _translate_cache_key(clean_word, lang, context)
    client_ip = RateLimitMiddleware._client_ip(request)
    cache_service = APICacheService(db)

    try:
        result = await cache_service.get_or_fetch(
            cache_key=cache_key,
            api_name="youtube",
            fetch_fn=lambda: _fetch_word_data(clean_word, lang, context),
            priority=Priority.MEDIUM,
            cost=YOUTUBE_NO_DATA_API_COST,
            redis_ttl=2592000,   # 30 days
            db_ttl=7776000,      # 90 days
            before_fetch=lambda: _spend_translate_lookup(client_ip),
            worth_caching=lambda data: bool(data.get("translation")),
        )
        return result.data if result else _empty_word_result(clean_word)
    except HTTPException:
        raise
    except Exception as e:
        logger.warning(f"Word lookup failed for '{word}': {e}")
        return _empty_word_result(clean_word)


def _empty_word_result(word: str) -> dict:
    return {
        "word": word,
        "translation": "",
        "phonetic": "",
        "part_of_speech": "",
        "definition": "",
        "examples": [],
    }


async def _fetch_word_data(word: str, lang: str = "vi", context: str = "") -> dict:
    """
    Fetch word data from two sources in parallel:
    - Free Dictionary API  → phonetic (IPA), definition, examples  [always free]
    - ai-service /translate → LLM contextual translation            [Groq → Ollama]
    """
    dict_url = f"{settings.DICTIONARY_API_BASE_URL.rstrip('/')}/{word}"

    # Run both IO-bound calls concurrently
    async with httpx.AsyncClient(timeout=10.0) as client:
        dict_resp_coro = client.get(dict_url)
        ai_coro = AIServiceClient().translate_word(word=word, lang=lang, context=context)
        dict_resp, ai_result = await asyncio.gather(
            dict_resp_coro,
            ai_coro,
            return_exceptions=True,
        )

    # ── Free Dictionary: phonetic, definition, examples ──────────────────────
    phonetic = ""
    part_of_speech = ""
    definition = ""
    examples: list[str] = []

    media = {}
    if not isinstance(dict_resp, Exception) and getattr(dict_resp, "status_code", None) == 200:
        try:
            entries = dict_resp.json()
            if settings.VOCAB_AUDIO_ENABLED:
                from app.services.vocabulary_audio import parse_entry

                media = parse_entry(word, entries)
            if entries and isinstance(entries, list):
                entry = entries[0]
                phonetic = entry.get("phonetic", "")
                if not phonetic:
                    for p in entry.get("phonetics", []):
                        if p.get("text"):
                            phonetic = p["text"]
                            break
                meanings = entry.get("meanings", [])
                if meanings:
                    m = meanings[0]
                    part_of_speech = m.get("partOfSpeech", "")
                    defs = m.get("definitions", [])
                    if defs:
                        definition = defs[0].get("definition", "")
                    for d in defs[:3]:
                        ex = d.get("example")
                        if ex:
                            examples.append(ex)
        except Exception:
            logger.debug("dictionary response not parseable; continuing without it", exc_info=True)

    # ── LLM translation (ai-service) ─────────────────────────────────────────
    if not isinstance(ai_result, dict):
        ai_result = {}

    translation = ai_result.get("translation", "")
    # Use LLM phonetic/pos only if Free Dictionary didn't supply them
    if not phonetic:
        phonetic = ai_result.get("phonetic", "")
    if not part_of_speech:
        part_of_speech = ai_result.get("part_of_speech", "")

    return {
        "word": word,
        "translation": translation,
        "phonetic": phonetic,
        "part_of_speech": part_of_speech,
        "definition": definition,
        "examples": examples,
        "media": media,
    }


# ============================================================================
# Internal API Call Functions
# ============================================================================

async def _youtube_search(
    q: str,
    max_results: int = 10,
    channel_id: Optional[str] = None,
    page_token: Optional[str] = None,
    require_captions: bool = True,
    popular: bool = False,
) -> dict:
    """Call YouTube Data API v3 search.list endpoint."""
    if not settings.YOUTUBE_API_KEY:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="YouTube API key not configured.",
        )

    params: dict = {
        "part": "snippet",
        "type": "video",
        "maxResults": max_results,
        "relevanceLanguage": "en",
    }
    # Apply caption filter only for keyword searches — not for channel browsing,
    # which would exclude videos with only auto-generated captions.
    if popular:
        params["order"] = "viewCount"
    if require_captions:
        params["videoCaption"] = "closedCaption"
    if q:
        params["q"] = q
    if channel_id:
        params["channelId"] = channel_id
    if page_token:
        params["pageToken"] = page_token

    async with httpx.AsyncClient(timeout=15.0) as client:
        response = await client.get(f"{YOUTUBE_API_BASE}/search", params=params, headers={"X-Goog-Api-Key": settings.YOUTUBE_API_KEY})
        if response.status_code != 200:
            await remember_rejection(response)
            _raise_youtube_api_error(response)
        data = response.json()

    videos = []
    for item in data.get("items", []):
        snippet = item.get("snippet", {})
        video_id = item.get("id", {}).get("videoId", "")
        videos.append({
            "video_id": video_id,
            "title": snippet.get("title", ""),
            "description": snippet.get("description", ""),
            "channel_title": snippet.get("channelTitle", ""),
            "channel_id": snippet.get("channelId", ""),
            "published_at": snippet.get("publishedAt", ""),
            "thumbnail_url": (snippet.get("thumbnails", {}).get("high") or snippet.get("thumbnails", {}).get("medium") or snippet.get("thumbnails", {}).get("default") or {}).get("url", ""),
            "thumbnail_medium": snippet.get("thumbnails", {}).get("medium", {}).get("url", ""),
        })

    return {
        "videos": videos,
        "next_page_token": data.get("nextPageToken"),
        "prev_page_token": data.get("prevPageToken"),
        "total_results": data.get("pageInfo", {}).get("totalResults", 0),
    }


class CaptionsUnavailable(Exception):
    """YouTube could not be asked (IP block, network, parse): not the same as "no captions"."""


def _caption_segments(transcript) -> list[dict]:
    from dataclasses import asdict

    segments = []
    for entry in transcript:
        try:
            entry_dict = asdict(entry)
        except TypeError:
            entry_dict = entry
        start_ms = int(entry_dict.get("start", 0) * 1000)
        duration_ms = int(entry_dict.get("duration", 0) * 1000)
        text = entry_dict.get("text", "").strip()
        if text and text != "\n":
            segments.append({"start_ms": start_ms, "end_ms": start_ms + duration_ms, "text": text})
    return segments


async def _fetch_captions_transcript_api(video_id: str, lang: str = "en") -> list[dict]:
    """
    Fetch captions using youtube-transcript-api.

    Returns [] only when the video really has none (that answer is cached).
    Raises CaptionsUnavailable when YouTube could not be asked, so the caller
    never caches a block as "no subtitles".
    """
    loop = asyncio.get_running_loop()
    try:
        transcript = await loop.run_in_executor(None, lambda: _get_transcript_sync(video_id, lang))
        return _caption_segments(transcript)
    except CaptionsUnavailable as e:
        logger.info(f"Transcript API unavailable for {video_id}: {e}, falling back to timedtext")
        segments = await _fetch_captions_timedtext(video_id, lang)
        if segments:
            return segments
        raise


def _get_transcript_sync(video_id: str, lang: str):
    """Entries, or [] when the video has no captions; raises CaptionsUnavailable otherwise."""
    try:
        from youtube_transcript_api import (
            AgeRestricted,
            InvalidVideoId,
            NoTranscriptFound,
            TranscriptsDisabled,
            VideoUnavailable,
            VideoUnplayable,
            YouTubeTranscriptApi,
        )
        import requests
    except ImportError as e:
        raise CaptionsUnavailable(f"transcript library missing: {e}") from e

    no_captions = (
        TranscriptsDisabled, NoTranscriptFound, VideoUnavailable,
        VideoUnplayable, InvalidVideoId, AgeRestricted,
    )

    session = requests.Session()
    if settings.YOUTUBE_TRANSCRIPT_PROXY_URL:
        session.proxies = {
            "https": settings.YOUTUBE_TRANSCRIPT_PROXY_URL,
            "http": settings.YOUTUBE_TRANSCRIPT_PROXY_URL,
        }
    api = YouTubeTranscriptApi(http_client=session)

    # Requested language first, then English variants, then any auto-generated track.
    langs_to_try = list(dict.fromkeys([lang, "en", "en-US", "en-GB"]))
    try:
        try:
            return api.fetch(video_id, languages=langs_to_try)
        except NoTranscriptFound:
            for transcript in api.list(video_id):
                if transcript.is_generated:
                    return transcript.fetch()
            return []
    except no_captions:
        return []
    except Exception as e:
        raise CaptionsUnavailable(f"{type(e).__name__}") from e


async def _fetch_captions_timedtext(video_id: str, lang: str = "en") -> list[dict]:
    """Fallback: YouTube timedtext API (may be blocked server-side)."""
    try:
        timedtext_url = (
            f"https://www.youtube.com/api/timedtext"
            f"?v={video_id}&lang={lang}&fmt=json3"
        )
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(timedtext_url)
            if resp.status_code == 200:
                caption_data = resp.json()
                return _parse_json3_captions(caption_data)
    except Exception as e:
        logger.warning(f"Timedtext API failed for {video_id}: {e}")
    return []


def _parse_json3_captions(data: dict) -> list[dict]:
    """Parse YouTube JSON3 caption format into segments."""
    segments = []
    for event in data.get("events", []):
        start_ms = event.get("tStartMs", 0)
        duration_ms = event.get("dDurationMs", 0)
        segs = event.get("segs", [])
        text = "".join(seg.get("utf8", "") for seg in segs).strip()
        if text and text != "\n":
            segments.append({
                "start_ms": start_ms,
                "end_ms": start_ms + duration_ms,
                "text": text,
            })
    return segments
