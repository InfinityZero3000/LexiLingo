"""What spends the shared NewsAPI budget, and whether the prefetch warms what the routes read."""

from unittest.mock import AsyncMock

import pytest
from sqlalchemy import update

from app.core.podcast_catalog import CURATED_PODCASTS
from app.core.redis import RedisClient
from app.models.api_cache import APICacheEntry
from app.routes import news
from app.services import podcast_feed
from app.services.quota_manager import QuotaManager
from app.tasks import content_prefetch


class FakeRedis:
    """The few commands the cache, the quota and the window counters use; expiry is ignored."""

    def __init__(self):
        self.data: dict[str, str] = {}

    async def get(self, key):
        return self.data.get(key)

    async def set(self, key, value, nx=False, ex=None, px=None):
        if nx and key in self.data:
            return None
        self.data[key] = str(value)
        return True

    async def setex(self, key, ttl, value):
        self.data[key] = value

    async def incrby(self, key, amount):
        self.data[key] = str(int(self.data.get(key, 0)) + amount)
        return int(self.data[key])

    async def incr(self, key):
        return await self.incrby(key, 1)

    async def expire(self, key, ttl):
        return True

    async def eval(self, script, keys, key, token):
        if self.data.get(key) == token:
            del self.data[key]


@pytest.fixture
def redis(monkeypatch):
    fake = FakeRedis()
    monkeypatch.setattr(RedisClient, "get_instance", AsyncMock(return_value=fake))
    return fake


@pytest.fixture
def upstream_news(monkeypatch):
    fetch = AsyncMock(side_effect=lambda **_: {"articles": [{"id": "a", "title": "T", "content": "Some words."}]})
    monkeypatch.setattr(news, "fetch_news", fetch)
    monkeypatch.setattr(content_prefetch, "fetch_news", fetch, raising=False)
    return fetch


async def _news_used() -> int:
    return (await QuotaManager.get_usage("newsapi"))["used"]


@pytest.mark.asyncio
async def test_quizzes_and_article_text_leave_the_news_budget_alone(async_client, redis, monkeypatch):
    monkeypatch.setattr(news, "_NEW_QUIZZES", ((60, 1000),), raising=False)
    monkeypatch.setattr(news, "validate_public_url", lambda url: None)
    monkeypatch.setattr(news, "_scrape_full_article", AsyncMock(return_value={"content": "text"}))

    for i in range(90):
        assert (await async_client.get(f"/api/v1/news/article-{i}/quiz")).status_code == 200
    for i in range(20):
        response = await async_client.post("/api/v1/news/full-content", json={"url": f"https://example.com/{i}"})
        assert response.status_code == 200

    assert await _news_used() == 0


@pytest.mark.asyncio
async def test_one_address_gets_a_limited_number_of_new_quizzes(async_client, redis, monkeypatch):
    monkeypatch.setattr(news, "_NEW_QUIZZES", ((60, 2),), raising=False)

    codes = [(await async_client.get(f"/api/v1/news/article-{i}/quiz")).status_code for i in range(4)]

    assert codes == [200, 200, 429, 429]
    # One that exists already is not a new one.
    assert (await async_client.get("/api/v1/news/article-0/quiz")).status_code == 200


@pytest.mark.asyncio
async def test_one_address_cannot_search_away_the_news_budget(async_client, redis, upstream_news, monkeypatch):
    monkeypatch.setattr(news, "_LIST_FETCHES", ((3600, 3),), raising=False)

    codes = [(await async_client.get("/api/v1/news", params={"q": f"topic {i}"})).status_code for i in range(6)]

    assert codes == [200, 200, 200, 429, 429, 429]
    assert await _news_used() == 3
    assert (await async_client.get("/api/v1/news", params={"q": "topic 0"})).status_code == 200


@pytest.mark.asyncio
async def test_the_level_filter_does_not_fetch_the_same_list_again(async_client, redis, upstream_news):
    for params in ({}, {"level": "A1"}, {"level": "B2"}):
        assert (await async_client.get("/api/v1/news", params=params)).status_code == 200

    assert await _news_used() == 1


@pytest.mark.asyncio
async def test_prefetched_news_is_what_the_route_serves(
    async_client, db_session, redis, upstream_news,
):
    assert (await content_prefetch.prefetch_news(db_session))["fetched"] == 4
    await db_session.rollback()  # the task's session closes here: only committed rows stay
    redis.data = {k: v for k, v in redis.data.items() if k.startswith("quota:")}  # the hot copy lives an hour
    used = await _news_used()

    for category in content_prefetch.NEWS_CATEGORIES:
        body = (await async_client.get("/api/v1/news", params={"category": category})).json()
        assert body["source"] == "db"
        assert body["articles"][0]["title"] == "T"
    assert await _news_used() == used == 4
    assert set(content_prefetch.NEWS_CATEGORIES) <= {c["id"] for c in news.NEWS_CATEGORIES}


@pytest.mark.asyncio
async def test_prefetch_renews_a_copy_that_would_expire_before_the_next_run(
    async_client, db_session, redis, upstream_news,
):
    from datetime import datetime, timedelta, timezone

    await content_prefetch.prefetch_news(db_session)
    assert (await content_prefetch.prefetch_news(db_session))["cached"] == 4
    await db_session.execute(
        update(APICacheEntry).values(updated_at=datetime.now(timezone.utc) - timedelta(hours=5))
    )
    await db_session.commit()
    db_session.expire_all()

    # Redis still holds a copy a reader warmed; its age is not the list's age.
    assert (await content_prefetch.prefetch_news(db_session))["fetched"] == 4


@pytest.mark.asyncio
async def test_prefetched_podcasts_are_what_the_route_serves(async_client, db_session, redis, monkeypatch):
    fetch = AsyncMock(return_value={"episodes": [{"guid": "1", "title": "E"}], "podcast_title": "P"})
    monkeypatch.setattr(podcast_feed, "fetch_rss_episodes", fetch)
    monkeypatch.setattr(content_prefetch, "fetch_rss_episodes", fetch, raising=False)
    monkeypatch.setattr("app.routes.podcasts.validate_public_url", lambda url: None)
    monkeypatch.setattr("app.routes.podcasts.fetch_rss_episodes", AsyncMock(side_effect=AssertionError("not warmed")))

    await content_prefetch.prefetch_podcasts(db_session)
    await db_session.rollback()

    for podcast in CURATED_PODCASTS:
        response = await async_client.get("/api/v1/podcasts/episodes", params={"feed_url": podcast["feed_url"]})
        assert response.status_code == 200
        assert response.json()["podcast_title"] == "P"
        assert response.json()["episodes"][0]["title"] == "E"
    assert (await QuotaManager.get_usage("rss_feed"))["used"] == len(CURATED_PODCASTS)


_FEED = """<?xml version="1.0"?>
<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd"><channel><title>P</title>
<item><title>One</title><guid>1</guid><itunes:episode>S1E2</itunes:episode></item>
<item><title>Two</title><guid>2</guid><itunes:episode>7</itunes:episode></item>
<item><title>Three</title><guid>3</guid></item>
</channel></rss>"""


def test_an_episode_number_that_is_no_number_does_not_fail_the_feed():
    feedparser = pytest.importorskip("feedparser")

    episodes = podcast_feed._feed_result(feedparser.parse(_FEED), 20)["episodes"]

    assert [e["episode_number"] for e in episodes] == [None, 7, None]
