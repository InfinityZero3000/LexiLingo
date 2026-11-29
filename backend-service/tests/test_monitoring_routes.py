import fnmatch
import time
from typing import AsyncIterator
from unittest.mock import patch

import httpx
import pytest

from app.core.redis import RedisClient
from app.routes import monitoring


class FakeRedis:
    def __init__(self, data: dict[str, str]) -> None:
        self.data = data

    async def scan_iter(self, match: str) -> AsyncIterator[str]:
        for key in list(self.data):
            if fnmatch.fnmatchcase(key, match):
                yield key

    async def get(self, key: str) -> str | None:
        return self.data.get(key)

    async def ping(self) -> bool:
        return True


@pytest.mark.asyncio
async def test_request_stats_sums_the_current_minute_of_the_limiters_keys() -> None:
    minute = int(time.time() // 60)
    redis = FakeRedis(
        {
            f"rl:min:10.0.0.1:{minute}": "7",
            f"rl:min:2001:db8::1:{minute}": "5",
            f"rl:min:10.0.0.1:{minute - 1}": "100",
            f"rl:hr:10.0.0.1:{minute // 60}": "50",
            f"rl:strict:10.0.0.1:/auth/login:{minute}": "3",
        }
    )
    with patch.object(RedisClient, "get_instance", autospec=True, return_value=redis):
        stats = await monitoring.get_request_stats(_=None)
    assert stats["redis_available"] is True
    assert stats["requests_last_minute"] == 12


@pytest.mark.parametrize(
    ("configured", "expected"),
    [
        ("http://ai-service:8001/api/v1", "http://ai-service:8001/health"),
        ("http://ai-service:8001/api/v1/", "http://ai-service:8001/health"),
        ("http://ai-service:8001", "http://ai-service:8001/health"),
    ],
)
@pytest.mark.asyncio
async def test_health_probes_the_ai_service_root_not_the_api_prefix(
    monkeypatch: pytest.MonkeyPatch, configured: str, expected: str
) -> None:
    from app.core.config import settings

    monkeypatch.setattr(settings, "AI_SERVICE_URL", configured)
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200 if str(request.url) == expected else 404)

    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))

    class DB:
        async def execute(self, *_: object, **__: object) -> None:
            return None

    with patch.object(RedisClient, "get_instance", autospec=True, return_value=FakeRedis({})):
        result = await monitoring.get_services_health(db=DB(), _=None)
    assert seen == [expected]
    assert result["ai_service"] == "healthy"
