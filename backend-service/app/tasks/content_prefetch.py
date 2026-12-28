"""
Content Prefetch Tasks — Background Cron Jobs

Pre-populate cache with fresh content from external APIs.
Runs on a schedule to ensure users always see data, even during
peak hours when quota might be exhausted by real-time requests.

Schedule:
    - News:     4x/day (every 6 hours)
    - YouTube:  2x/day (every 12 hours)
    - Podcasts: 1x/day (once at midnight UTC)

All prefetch tasks use LOW priority, so they are automatically
blocked when quota reaches WARNING threshold (70%).

Phase 0 Infrastructure: Background data population.
"""

import logging
import uuid
from datetime import UTC, date, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.services.api_cache_service import APICacheService
from app.services.quota_manager import Priority

logger = logging.getLogger(__name__)

# ──────────────────────────────────────────────────────────
#  Curated Content IDs (hardcoded — no API cost)
# ──────────────────────────────────────────────────────────

# Curated podcast RSS feeds for English learning
CURATED_PODCAST_FEEDS = {
    "BBC 6 Minute English": "https://podcasts.files.bbci.co.uk/p02pc9tn.rss",
    "ESL Pod": "https://www.eslpod.com/website/podcast.xml",
    "All Ears English": "https://feeds.simplecast.com/UM9bvJkp",
    "Culips": "https://feeds.feedburner.com/CulipsEslPodcast",
}

# News categories to prefetch
NEWS_CATEGORIES = ["technology", "science", "world", "education"]


# ──────────────────────────────────────────────────────────
#  Prefetch Tasks
# ──────────────────────────────────────────────────────────

async def prefetch_news(db: AsyncSession) -> dict:
    """
    Fetch top English learning news articles, grade by CEFR level.
    
    Schedule: Run 4x/day (every 6 hours).
    API: NewsAPI.org (budget: 80 req/day → uses ~4-16 req per run).
    
    Returns summary of results.
    """
    cache_service = APICacheService(db)
    results = {"fetched": 0, "cached": 0, "errors": 0}
    
    for category in NEWS_CATEGORIES:
        cache_key = f"news:en:{category}:{date.today().isoformat()}"
        
        try:
            result = await cache_service.get_or_fetch(
                cache_key=cache_key,
                api_name="newsapi",
                fetch_fn=lambda cat=category: _fetch_news_category(cat),
                priority=Priority.LOW,
                redis_ttl=3600,     # 1 hour
                db_ttl=21600,       # 6 hours
            )
            if result.source == "api":
                results["fetched"] += 1
            else:
                results["cached"] += 1
        except Exception as e:
            logger.error(f"Prefetch news [{category}] failed: {e}")
            results["errors"] += 1
    
    logger.info(f" News prefetch complete: {results}")
    return results


async def prefetch_youtube(db: AsyncSession) -> dict:
    """The same snapshots serve all learners. No search.list calls."""
    from app.services.youtube_pool import sync_pool
    return await sync_pool(db)


async def prefetch_podcasts(db: AsyncSession) -> dict:
    """
    Fetch latest episodes from curated English learning podcasts.
    
    Schedule: Run 1x/day.
    API: Direct RSS feed parsing (no API cost for curated feeds).
    
    Returns summary of results.
    """
    cache_service = APICacheService(db)
    results = {"fetched": 0, "cached": 0, "errors": 0}
    
    for podcast_name, feed_url in CURATED_PODCAST_FEEDS.items():
        cache_key = f"podcast:feed:{hash(feed_url)}:{date.today().isoformat()}"
        
        try:
            result = await cache_service.get_or_fetch(
                cache_key=cache_key,
                api_name="podcastindex",
                fetch_fn=lambda url=feed_url: _fetch_rss_feed(url),
                priority=Priority.LOW,
                redis_ttl=10800,    # 3 hours
                db_ttl=86400,       # 24 hours
            )
            if result.source == "api":
                results["fetched"] += 1
            else:
                results["cached"] += 1
        except Exception as e:
            logger.error(f"Prefetch podcast [{podcast_name}] failed: {e}")
            results["errors"] += 1
    
    logger.info(f"️ Podcast prefetch complete: {results}")
    return results


# ──────────────────────────────────────────────────────────
#  API Call Integrations (delegated to actual fetch helpers)
# ──────────────────────────────────────────────────────────

async def _fetch_news_category(category: str) -> list[dict]:
    """Fetch news articles from NewsAPI.org (or fallback) for a given category."""
    from app.routes.news import _fetch_news
    res = await _fetch_news(category=category, page=1, page_size=10)
    return res.get("articles", [])


async def _fetch_rss_feed(feed_url: str) -> list[dict]:
    """Parse RSS feed and extract episode list."""
    from app.routes.podcasts import _fetch_rss_episodes
    res = await _fetch_rss_episodes(feed_url=feed_url, limit=20)
    return res.get("episodes", [])


# ──────────────────────────────────────────────────────────
#  Word of the Day Notification
# ──────────────────────────────────────────────────────────

# A run that was missed or late is caught up by the next hours; the daily claim stops a second push.
WORD_OF_DAY_WINDOW_HOURS = 3


def _shared_word_key(user_id: uuid.UUID, day: date) -> str:
    return f"word_of_day:{user_id}:{day.isoformat()}"


async def _claim_shared_word(db: AsyncSession, user_id: uuid.UUID, day: date, now: datetime) -> bool:
    """The shared word has no VocabularyDailyWord row to claim; one delivery row per learner and day."""
    from sqlalchemy.dialects.postgresql import insert

    from app.models.reminder import ReminderDelivery

    claimed = await db.scalar(
        insert(ReminderDelivery)
        .values(
            id=uuid.uuid4(), user_id=user_id, channel="push", reminder_type="word_of_day", status="sent",
            due_count=0, dedupe_key=_shared_word_key(user_id, day), scheduled_for=now, created_at=now,
        )
        .on_conflict_do_nothing(index_elements=["dedupe_key"])
        .returning(ReminderDelivery.id)
    )
    return claimed is not None


async def send_word_of_day_notification(db: AsyncSession, now: datetime | None = None) -> dict:
    """Learners in the WORD_OF_DAY_WINDOW_HOURS from WORD_OF_DAY_LOCAL_HOUR on their own clock; FCM batched by word and copy language."""
    from sqlalchemy import delete, exists, select, tuple_, update

    from app.core.learner_time import clock_from_columns
    from app.core.real_users import real_user_clause
    from app.models.reminder import ReminderDelivery
    from app.models.user import User, UserDevice
    from app.models.vocabulary import VocabularyDailyWord
    from app.routes.vocabulary import get_word_of_day
    from app.services.push_copy import push_language
    from app.services.push_devices import push_allowed_clause
    from app.services.push_notification_service import PushNotificationService
    from app.services.recommendation_service import discovery_profile
    from app.services.vocabulary_discovery import personalized_word_of_day

    sent = skipped = 0
    now = now or datetime.now(UTC)
    cursor = None
    legacy = None
    legacy_loaded = False
    push = PushNotificationService()
    while True:
        query = select(
            User.id, User.native_language,
            User.timezone, User.previous_timezone, User.timezone_effective_at,
        ).where(
            User.is_active.is_(True),
            push_allowed_clause(),
            real_user_clause(),
            exists(select(UserDevice.id).where(
                UserDevice.user_id == User.id, UserDevice.fcm_token.isnot(None),
            )),
        ).order_by(User.id).limit(200)
        if cursor is not None:
            query = query.where(User.id > cursor)
        page = (await db.execute(query)).all()
        if not page:
            break
        cursor = page[-1][0]
        users = []
        for uid, language, zone, previous, effective_at in page:
            clock = clock_from_columns(zone, previous, effective_at, now)
            if 0 <= clock.local_now.hour - settings.WORD_OF_DAY_LOCAL_HOUR < WORD_OF_DAY_WINDOW_HOURS:
                users.append((uid, language, clock.today))
        if not users:
            continue
        devices = (await db.execute(select(UserDevice.user_id, UserDevice.fcm_token).where(
            UserDevice.user_id.in_([uid for uid, _, _ in users]), UserDevice.fcm_token.isnot(None),
        ))).all()
        tokens_by_user: dict = {}
        for uid, token in devices:
            if token:
                tokens_by_user.setdefault(uid, set()).add(token)
        grouped: dict = {}
        for uid, language, day in users:
            tokens = tokens_by_user.get(uid, set())
            if not tokens:
                continue
            personal = False
            profile = await discovery_profile(db, uid)
            item = await personalized_word_of_day(db, uid, profile, day=day)
            if item is not None:
                personal = True
                claimed = await db.scalar(update(VocabularyDailyWord).where(
                    VocabularyDailyWord.user_id == uid,
                    VocabularyDailyWord.utc_date == day,
                    VocabularyDailyWord.push_claimed_at.is_(None),
                ).values(push_claimed_at=datetime.now(UTC)).returning(VocabularyDailyWord.user_id))
                if claimed is None:
                    skipped += len(tokens)
                    continue
            else:
                if not legacy_loaded:
                    legacy_loaded = True
                    from fastapi import HTTPException
                    try:
                        legacy = await get_word_of_day(db)
                    except HTTPException as exc:
                        if exc.status_code != 404:
                            raise
                item = legacy
            if item is None:
                skipped += len(tokens)
                continue
            if not personal and not await _claim_shared_word(db, uid, day, now):
                skipped += len(tokens)
                continue
            key = (str(item.id), push_language(language))
            if key not in grouped:
                grouped[key] = (item, set(), set(), set())
            grouped[key][1].update(tokens)
            if personal:
                grouped[key][2].add((uid, day))
            else:
                grouped[key][3].add(_shared_word_key(uid, day))
        # Persist all day assignments before performing external deliveries.
        await db.commit()
        for (vocabulary_id, lang), (item, tokens, claimed_users, shared_keys) in grouped.items():
            ok = await push.send_word_of_day(
                tokens=sorted(tokens), word=item.word, definition=item.definition,
                lang=lang, pronunciation=item.pronunciation, translation=item.translation,
                vocabulary_id=vocabulary_id,
            )
            if ok:
                sent += len(tokens)
            else:
                skipped += len(tokens)
                if ok is False and claimed_users:
                    # Only definitive rejection of the whole group permits retry.
                    await db.execute(update(VocabularyDailyWord).where(
                        tuple_(VocabularyDailyWord.user_id, VocabularyDailyWord.utc_date).in_(claimed_users),
                    ).values(push_claimed_at=None))
                    await db.commit()
                if ok is False and shared_keys:
                    await db.execute(delete(ReminderDelivery).where(ReminderDelivery.dedupe_key.in_(shared_keys)))
                    await db.commit()
    return {"sent": sent, "skipped": skipped, "ts": now.isoformat()}
