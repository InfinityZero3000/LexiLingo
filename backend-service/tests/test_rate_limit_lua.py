"""The counting script runs on a real Redis: a fake would only prove the fake."""

import shutil
import socket
import subprocess
import time

import pytest
import redis.asyncio as aioredis

from app.core.middleware import RateLimitMiddleware

pytestmark = pytest.mark.skipif(shutil.which("redis-server") is None, reason="redis-server not installed")


@pytest.fixture
async def server(tmp_path):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    proc = subprocess.Popen(
        ["redis-server", "--port", str(port), "--save", "", "--dir", str(tmp_path)],
        stdout=subprocess.DEVNULL,
    )
    client = aioredis.Redis(port=port, decode_responses=True)
    for _ in range(50):
        try:
            await client.ping()
            break
        except Exception:
            time.sleep(0.1)
    yield client
    await client.aclose()
    proc.terminate()
    proc.wait()


async def test_counts_and_expiry_in_one_call(server):
    limiter = RateLimitMiddleware(None, requests_per_minute=3, requests_per_hour=10)

    assert await limiter._redis_count(server, "m", "h", None) == (1, 1, 0)
    assert await limiter._redis_count(server, "m", "h", None) == (2, 2, 0)
    assert 0 < await server.ttl("m") <= 60
    assert 0 < await server.ttl("h") <= 3600


async def test_strict_counter_only_moves_while_global_budgets_pass(server):
    limiter = RateLimitMiddleware(None, requests_per_minute=2, requests_per_hour=10)

    assert await limiter._redis_count(server, "m", "h", "s") == (1, 1, 1)
    assert await limiter._redis_count(server, "m", "h", "s") == (2, 2, 2)
    assert await limiter._redis_count(server, "m", "h", "s") == (3, 3, 0)
    assert await server.get("s") == "2"
    assert 0 < await server.ttl("s") <= 60


async def test_a_counter_left_without_expiry_gets_one(server):
    limiter = RateLimitMiddleware(None, requests_per_minute=5, requests_per_hour=10)
    await server.set("m", 1)

    await limiter._redis_count(server, "m", "h", None)

    assert 0 < await server.ttl("m") <= 60


async def _calls(server, command: str) -> int:
    stats = await server.info("commandstats")
    return int(stats.get(f"cmdstat_{command}", {}).get("calls", 0))


async def test_script_is_sent_once_then_called_by_sha(server):
    limiter = RateLimitMiddleware(None, requests_per_minute=5, requests_per_hour=10)
    await server.script_flush()

    assert await limiter._redis_count(server, "m", "h", None) == (1, 1, 0)  # NOSCRIPT, then EVAL
    evals = await _calls(server, "eval")
    assert await limiter._redis_count(server, "m", "h", None) == (2, 2, 0)
    assert await limiter._redis_count(server, "m", "h", None) == (3, 3, 0)

    assert await _calls(server, "eval") == evals
    assert await _calls(server, "evalsha") == 3
