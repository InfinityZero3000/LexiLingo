"""Opt-in RecSys v2 benchmark on an isolated local PostgreSQL database.

Create lexilingo_perf_rec_test, set DATABASE_URL and TEST_DATABASE_URL to its
postgresql+asyncpg URL, then run RUN_RECSYS_BENCHMARK=1 pytest -s -q
tests/test_recsys_benchmark.py. Uses the actual FastAPI route, SQL and caching
logic with deterministic in-memory cache, identity and ranker. A cold request
starts with empty application caches; database pages may already be warm.
"""

import asyncio
import math
import os
from time import perf_counter
from uuid import UUID

import pytest
from fastapi import FastAPI, Header
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, insert, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.database import Base, get_db
from app.core.dependencies import get_current_user
from app.models.user import User
from app.routes.recommendations import router
from app.services import rec_policy, rec_ranking, recommendation_service

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_RECSYS_BENCHMARK") != "1", reason="Opt-in PostgreSQL scale benchmark"
)
CLIENTS = 50
USERS = 1000
WORDS = 100_000
SAVED = 1_000


async def _seed(engine):
    async with engine.begin() as db:
        await db.execute(text("SELECT pg_advisory_xact_lock(4458211)"))
        await db.run_sync(Base.metadata.create_all)
        if not await db.scalar(text("SELECT EXISTS(SELECT FROM users)")):
            print("Generating 100k words and 1M saved rows", flush=True)
            await db.execute(
                insert(User.__table__),
                [
                    dict(
                        id=UUID(int=i),
                        username=f"user{i}",
                        email=f"{i}@example.test",
                        hashed_password="disabled",
                        level="B1",
                    )
                    for i in range(1, USERS + 1)
                ],
            )
            await db.execute(
                text("""
                INSERT INTO vocabulary_items (
                    id, word, normalized_word, definition, usage_frequency, part_of_speech,
                    difficulty_level, content_status, cefr_source, is_basic, created_at, updated_at
                )
                SELECT md5(n::text)::uuid, 'word'||n, 'word'||n, 'definition '||n, :words - n,
                       'NOUN', (ARRAY['A1','A2','B1','B2','C1','C2'])[n%6+1]::difficulty_level_enum,
                       'trusted', 'manual', false, now(), now()
                FROM generate_series(1, :words) n
            """),
                {"words": WORDS},
            )
            await db.execute(
                text("""
                INSERT INTO user_vocabulary (
                    id, user_id, vocabulary_id, status, ease_factor, "interval", repetitions,
                    next_review_date, total_reviews, correct_reviews, streak, longest_streak,
                    total_xp_earned, added_at
                )
                SELECT gen_random_uuid(), lpad(to_hex(u),32,'0')::uuid,
                       md5((((u * 73 + w * 97) % :words) + 1)::text)::uuid,
                       'learning', 2.5, 1, 0, now() + interval '1 day', 0, 0, 0, 0, 0, now()
                FROM generate_series(1, :users) u CROSS JOIN generate_series(1, :saved) w
            """),
                {"users": USERS, "saved": SAVED, "words": WORDS},
            )
        # Non-empty impressions catch plans that hash every catalog UUID on
        # each request. The freshest ten words are excluded for each learner.
        await db.execute(
            text("""
            INSERT INTO product_events (
                id, event_id, user_id, event_name, properties, source, client_timestamp, created_at
            )
            SELECT gen_random_uuid(), md5('impression:' || n)::uuid, users.id,
                   'content_interaction', jsonb_build_object('item_id', md5(n::text)::uuid,
                    'item_type', 'vocab', 'action', 'impression'), 'benchmark', now(), now()
            FROM users CROSS JOIN generate_series(1, 10) n
            ON CONFLICT (user_id, event_id) DO UPDATE
                SET client_timestamp = excluded.client_timestamp, created_at = excluded.created_at
        """)
        )
    async with engine.begin() as db:
        for table, expected in (
            ("users", USERS),
            ("vocabulary_items", WORDS),
            ("user_vocabulary", USERS * SAVED),
            ("product_events", USERS * 10),
        ):
            await db.execute(text(f"ANALYZE {table}"))
            assert await db.scalar(text(f"SELECT count(*) FROM {table}")) == expected
        print("Verified benchmark dataset", flush=True)


class MemoryCache:
    """Redis stand-in for insights and snapshot values."""

    def __init__(self):
        self.store = {}

    async def get(self, key):
        return self.store.get(key)

    async def setex(self, key, ttl, value):
        self.store[key] = value

    async def set_cached(self, key, value, ttl):
        self.store[key] = value

    async def redis(self):
        return self


async def _rank(self, *, candidates, k, **kwargs):
    return {
        "recommendations": [
            {"item_type": c["item_type"], "item_id": c["item_id"], "score": 0.5}
            for c in candidates[:k]
        ]
    }


async def _wave(client, *, warm):
    async def request(i):
        started = perf_counter()
        resp = await client.get(
            "/api/v1/recommendations?surface=vocab&limit=10", headers={"X-User": str(i)}
        )
        elapsed = (perf_counter() - started) * 1000
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["strategy_version"] == "2" and not data["degraded"]
        assert data["cache_hit"] is warm
        assert len(data["items"]) == 10
        assert all(int(row["title"][4:]) > 10 for row in data["items"])
        assert {row["item_type"] for row in data["items"]} == {"vocab"}
        return elapsed

    start = perf_counter()
    latencies = sorted(await asyncio.gather(*(request(i) for i in range(1, CLIENTS + 1))))
    label = "hit" if warm else "miss"
    print(
        f"RecSys {label}: {CLIENTS} requests, p50={latencies[CLIENTS // 2 - 1]:.1f}ms "
        f"p95={latencies[math.ceil(CLIENTS * 0.95) - 1]:.1f}ms max={max(latencies):.1f}ms "
        f"throughput={CLIENTS / (perf_counter() - start):.2f}req/s",
        flush=True,
    )


async def test_recsys_v2_vocab_benchmark(monkeypatch):
    url = make_url(os.environ["TEST_DATABASE_URL"])
    assert url == make_url(os.environ["DATABASE_URL"])
    assert url.host in {"127.0.0.1", "localhost", "::1"}
    assert url.database == "lexilingo_perf_rec_test"
    engine = create_async_engine(
        url, pool_size=15, max_overflow=5, pool_pre_ping=True, pool_timeout=60
    )
    factory = async_sessionmaker(engine, expire_on_commit=False)
    cache = MemoryCache()
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")

    async def session():
        async with factory() as db:
            yield db

    async def user(x_user: int = Header()):
        return User(id=UUID(int=x_user))

    app.dependency_overrides[get_db] = session
    app.dependency_overrides[get_current_user] = user
    monkeypatch.setattr(rec_policy.settings, "RECSYS_ROLLOUT_PERCENT", 100)
    monkeypatch.setattr(rec_ranking.RecommendationClient, "rank", _rank)
    monkeypatch.setattr(recommendation_service, "get_redis", cache.redis)
    monkeypatch.setattr(rec_ranking, "get_cached", cache.get)
    monkeypatch.setattr(rec_ranking, "set_cached", cache.set_cached)

    captured = []

    def capture(conn, cursor, statement, params, context, executemany):
        if statement.startswith("SELECT") and "vocabulary_items.usage_frequency" in statement:
            captured.append((statement, params))

    try:
        await _seed(engine)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            event.listen(engine.sync_engine, "before_cursor_execute", capture)
            probe = await client.get(
                "/api/v1/recommendations?surface=vocab&limit=10", headers={"X-User": str(USERS)}
            )
            assert probe.status_code == 200 and captured
            event.remove(engine.sync_engine, "before_cursor_execute", capture)
            sql, args = captured[0]
            print(f"Discovery statements per request: {len(captured)}")
            async with engine.connect() as db:
                explain = await db.exec_driver_sql("EXPLAIN (ANALYZE, BUFFERS) " + sql, args)
                print("\n".join(explain.scalars()), flush=True)
            cache.store.clear()
            await _wave(client, warm=False)
            await _wave(client, warm=True)
    finally:
        await engine.dispose()
