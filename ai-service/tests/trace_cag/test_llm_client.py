import asyncio
import hashlib
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from api.services.trace_cag import llm_client


def test_provider_client_enables_http2():
    llm_client._HTTPX_CLIENTS.clear()
    with patch("httpx.AsyncClient") as client:
        llm_client._get_httpx_client("groq")
    assert client.call_args.kwargs["http2"] is True
    llm_client._HTTPX_CLIENTS.clear()


@pytest.mark.asyncio
async def test_lock_contention_does_not_consume_http_retry(monkeypatch):
    async def post(*args, **kwargs):
        await asyncio.sleep(0.01)
        return SimpleNamespace(status_code=200)

    provider = "contention-test"
    monkeypatch.setenv("TRACECAG_CONTENTION-TEST_RPM", "600000")
    monkeypatch.setattr(llm_client, "_get_httpx_client", lambda _: SimpleNamespace(post=AsyncMock(side_effect=post)))
    llm_client._PROVIDER_NEXT_REQUEST_AT.pop(provider, None)

    responses = await asyncio.gather(*[
        llm_client._throttled_post_json(
            provider=provider,
            url="https://provider.invalid",
            payload={},
            max_retries=1,
        )
        for _ in range(2)
    ])

    assert [response.status_code for response in responses] == [200, 200]


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("Rate limit on tokens per minute (TPM): Limit 6000. Need more tokens? Upgrade at https://console.groq.com/settings/billing", False),
        ("Rate limit on tokens per day (TPD): Limit 200000. Need more tokens? Upgrade at https://console.groq.com/settings/billing", True),
        ('{"error": {"status": "RESOURCE_EXHAUSTED"}}', True),
    ],
)
def test_billing_link_alone_does_not_make_a_429_a_daily_limit(body, expected):
    assert llm_client._is_daily_limit(body) is expected


@pytest.mark.asyncio
async def test_groq_quota_cooldown_is_scoped_to_one_key(monkeypatch):
    quota = SimpleNamespace(
        status_code=429,
        headers={},
        text="tokens per day quota",
    )
    ok = SimpleNamespace(status_code=200)
    post = AsyncMock(side_effect=[quota, ok])
    monkeypatch.setattr(llm_client, "_get_httpx_client", lambda _: SimpleNamespace(post=post))

    first = await llm_client._throttled_post_json(
        provider="groq", url="https://provider.invalid", payload={},
        headers={"Authorization": "Bearer key-one"}, max_retries=1,
    )
    second = await llm_client._throttled_post_json(
        provider="groq", url="https://provider.invalid", payload={},
        headers={"Authorization": "Bearer key-two"}, max_retries=1,
    )

    assert first.status_code == 429
    assert second.status_code == 200
    assert post.await_count == 2


@pytest.mark.asyncio
async def test_a_long_generation_does_not_hold_up_a_chat_turn_on_the_same_key(monkeypatch):
    released = asyncio.Event()

    async def post(url, **kwargs):
        if kwargs["json"].get("long"):
            await released.wait()
        return SimpleNamespace(status_code=200, long=kwargs["json"].get("long", False))

    monkeypatch.setenv("TRACECAG_GROQ_RPM", "600000")
    monkeypatch.setattr(llm_client, "_get_httpx_client", lambda _: SimpleNamespace(post=post))

    def call(**payload):
        return llm_client._throttled_post_json(
            provider="groq", url="https://provider.invalid", payload=payload,
            headers={"Authorization": "Bearer shared-key"}, max_retries=1,
        )

    generation = asyncio.create_task(call(long=True))
    await asyncio.sleep(0.01)
    chat = await asyncio.wait_for(call(), timeout=2)
    assert chat.long is False and not generation.done()
    released.set()
    assert (await generation).long is True


def _ok_post(sent: list):
    async def post(url, *, headers, json, timeout):
        sent.append(headers["Authorization"])
        return SimpleNamespace(status_code=200, headers={}, text="", extensions={})
    return post


@pytest.fixture
def groq_state(monkeypatch):
    from api.services.trace_cag import provider_state

    monkeypatch.setenv("TRACECAG_GROQ_RPM", "600000")

    def cool(key: str, seconds: float = 60.0) -> None:
        monkeypatch.setitem(provider_state._PROVIDER_NEXT_REQUEST_AT, _key_hash(key), time.monotonic() + seconds)

    def disable(key: str) -> None:
        monkeypatch.setitem(provider_state._PROVIDER_DISABLED_UNTIL, _key_hash(key), time.monotonic() + 600.0)

    for key in ("key-a", "key-b", "key-c", "key-d", "key-e", "key-f"):
        provider_state._PROVIDER_NEXT_REQUEST_AT.pop(_key_hash(key), None)
        provider_state._PROVIDER_DISABLED_UNTIL.pop(_key_hash(key), None)
    return SimpleNamespace(cool=cool, disable=disable)


def _key_hash(key: str) -> str:
    return "groq:" + hashlib.sha256(f"Bearer {key}".encode()).hexdigest()[:16]


async def _call(**kwargs):
    return await llm_client._throttled_post_json(
        provider="groq", url="https://provider.invalid", payload={},
        headers={"Authorization": "Bearer key-a"}, **kwargs,
    )


@pytest.mark.asyncio
async def test_a_chat_turn_moves_to_a_free_key_when_its_key_is_cooling(monkeypatch, groq_state):
    sent: list = []
    monkeypatch.setattr(llm_client, "_get_httpx_client", lambda _: SimpleNamespace(post=_ok_post(sent)))
    monkeypatch.setattr(llm_client, "_another_groq_key", AsyncMock(return_value="key-b"))
    groq_state.cool("key-a")

    response = await asyncio.wait_for(_call(max_wait=10.0, max_retries=1), timeout=2)

    assert response.status_code == 200
    assert sent == ["Bearer key-b"]
    assert response.extensions["groq_key"] == "key-b"


@pytest.mark.asyncio
async def test_a_key_out_of_daily_quota_hands_the_call_to_another_key(monkeypatch, groq_state):
    sent: list = []
    monkeypatch.setattr(llm_client, "_get_httpx_client", lambda _: SimpleNamespace(post=_ok_post(sent)))
    monkeypatch.setattr(llm_client, "_another_groq_key", AsyncMock(return_value="key-b"))
    groq_state.disable("key-a")

    response = await _call(max_retries=1)

    assert response.status_code == 200 and sent == ["Bearer key-b"]


@pytest.mark.asyncio
@pytest.mark.parametrize("offered", [None, "key-a"])
async def test_without_another_key_an_exhausted_key_still_gives_up_unsent(monkeypatch, groq_state, offered):
    sent: list = []
    monkeypatch.setattr(llm_client, "_get_httpx_client", lambda _: SimpleNamespace(post=_ok_post(sent)))
    monkeypatch.setattr(llm_client, "_another_groq_key", AsyncMock(return_value=offered))
    groq_state.disable("key-a")

    assert await _call(max_retries=1) is None
    assert sent == []


@pytest.mark.asyncio
async def test_a_rotation_onto_an_exhausted_key_moves_on_again(monkeypatch, groq_state):
    sent: list = []
    monkeypatch.setattr(llm_client, "_get_httpx_client", lambda _: SimpleNamespace(post=_ok_post(sent)))
    monkeypatch.setattr(llm_client, "_another_groq_key", AsyncMock(side_effect=["key-b", "key-c"]))
    groq_state.cool("key-a")
    groq_state.disable("key-b")

    response = await asyncio.wait_for(_call(max_wait=10.0, max_retries=1), timeout=2)

    assert response.status_code == 200 and sent == ["Bearer key-c"]


@pytest.mark.asyncio
@pytest.mark.parametrize("offered", [None, "key-a"])
async def test_without_another_key_a_cooling_key_still_gives_up_unsent(monkeypatch, groq_state, offered):
    sent: list = []
    monkeypatch.setattr(llm_client, "_get_httpx_client", lambda _: SimpleNamespace(post=_ok_post(sent)))
    monkeypatch.setattr(llm_client, "_another_groq_key", AsyncMock(return_value=offered))
    groq_state.cool("key-a")

    assert await asyncio.wait_for(_call(max_wait=10.0, max_retries=1), timeout=2) is None
    assert sent == []


@pytest.mark.asyncio
async def test_key_rotation_stops_when_every_offered_key_is_cooling(monkeypatch, groq_state):
    sent: list = []
    offered = iter(["key-b", "key-c", "key-d", "key-e", "key-f"])
    another = AsyncMock(side_effect=lambda *a, **k: next(offered))
    monkeypatch.setattr(llm_client, "_get_httpx_client", lambda _: SimpleNamespace(post=_ok_post(sent)))
    monkeypatch.setattr(llm_client, "_another_groq_key", another)
    for key in ("key-a", "key-b", "key-c", "key-d", "key-e", "key-f"):
        groq_state.cool(key)

    assert await asyncio.wait_for(_call(max_wait=10.0, max_retries=1), timeout=2) is None
    assert sent == [] and another.await_count == llm_client._MAX_KEY_ROTATIONS


def test_usage_after_a_throttled_call_is_recorded_under_the_key_that_answered():
    import ast
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]

    def own_calls(fn):
        stack = list(fn.body)
        while stack:
            node = stack.pop()
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                continue
            if isinstance(node, ast.Call):
                yield node
            stack.extend(ast.iter_child_nodes(node))

    def name(call):
        return getattr(call.func, "id", None) or getattr(call.func, "attr", None)

    offenders = []
    for path in [*(root / "api").rglob("*.py"), *(root / "scripts").rglob("*.py")]:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            calls = list(own_calls(fn))
            if not any(name(c) == "_throttled_post_json" for c in calls):
                continue
            groq = any(
                name(c) == "_throttled_post_json" and any(
                    k.arg == "provider" and isinstance(k.value, ast.Constant) and k.value.value == "groq"
                    for k in c.keywords
                )
                for c in calls
            )
            if groq and not any(name(c) == "record_groq_key_usage" for c in calls):
                offenders.append(f"{path.relative_to(root)}:{fn.lineno} (no usage recorded)")
            for c in calls:
                if name(c) == "record_groq_key_usage" and not (
                    c.args and isinstance(c.args[0], ast.Call) and name(c.args[0]) == "groq_key_used"
                ):
                    offenders.append(f"{path.relative_to(root)}:{c.lineno}")

    assert offenders == [], "a 429 can rotate the key; record usage with groq_key_used(response, key): " + ", ".join(offenders)
