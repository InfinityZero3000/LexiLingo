"""Prefetch tasks count external API quota in Redis from inside the Celery worker.

The worker never runs the API lifespan, so RedisClient was never connected there: QuotaManager
logged "Redis unavailable, cannot track quota for newsapi" and the usage went uncounted.
Each task run is its own asyncio.run, so the client must also be made and closed per loop.
"""

import asyncio
import logging
import shutil
import socket
import subprocess
import time

import pytest
import redis as sync_redis

from app.core.config import settings
from app.core.redis import RedisClient
from app.services.quota_manager import QuotaManager
from app.tasks import content_prefetch_schedule as schedule

pytestmark = pytest.mark.skipif(shutil.which("redis-server") is None, reason="redis-server not installed")


@pytest.fixture
def redis_url(tmp_path, monkeypatch):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    proc = subprocess.Popen(
        ["redis-server", "--port", str(port), "--save", "", "--dir", str(tmp_path)],
        stdout=subprocess.DEVNULL,
    )
    client = sync_redis.Redis(port=port)
    for _ in range(50):
        try:
            client.ping()
            break
        except Exception:
            time.sleep(0.1)
    url = f"redis://127.0.0.1:{port}/0"
    monkeypatch.setattr(settings, "REDIS_URL", url)
    monkeypatch.setattr(settings, "REDIS_PASSWORD", None, raising=False)
    yield client
    client.close()
    proc.terminate()
    proc.wait()


@pytest.fixture
def worker_process(monkeypatch):
    """A worker process: RedisClient never connected, and closing the DB is a no-op here."""
    monkeypatch.setattr(RedisClient, "_instance", None)
    monkeypatch.setattr(RedisClient, "_connected", False)
    monkeypatch.setattr(RedisClient, "_retry_at", None)

    async def _no_db():
        return None

    monkeypatch.setattr(schedule, "close_db", _no_db)


def _task_run(api_name: str):
    async def _record():
        return await QuotaManager.record_request(api_name)

    return asyncio.run(schedule._with_db_cleanup(_record()))


def test_quota_is_counted_on_each_task_run(redis_url, worker_process, caplog):
    caplog.set_level(logging.WARNING, logger="app.services.quota_manager")

    _task_run("newsapi")
    _task_run("newsapi")  # a second asyncio.run: a new loop, so a new client
    _task_run("podcastindex")

    assert "Redis unavailable" not in caplog.text
    assert int(redis_url.get(QuotaManager._redis_key("newsapi"))) == 2
    assert int(redis_url.get(QuotaManager._redis_key("podcastindex"))) == 1
    assert not RedisClient.is_connected()  # nothing bound to a finished loop is left behind


def test_a_client_left_from_an_earlier_loop_is_replaced(redis_url, worker_process, caplog):
    asyncio.run(RedisClient.connect())  # connected, then that loop closed: a stale client
    assert RedisClient.is_connected()
    caplog.set_level(logging.WARNING, logger="app.services.quota_manager")

    _task_run("newsapi")

    assert int(redis_url.get(QuotaManager._redis_key("newsapi"))) == 1
    assert not RedisClient.is_connected()
