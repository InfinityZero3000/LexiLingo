"""What FCM said about each token, and what we may conclude from it."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from firebase_admin import exceptions, messaging

from app.services.notification_campaign import sender

pytestmark = pytest.mark.asyncio


def _answer(*results):
    return SimpleNamespace(
        responses=[SimpleNamespace(success=r is None, exception=r) for r in results],
        success_count=sum(r is None for r in results),
        failure_count=sum(r is not None for r in results),
    )


@pytest.fixture
def fcm(monkeypatch):
    monkeypatch.setattr(sender, "_init_firebase_app", lambda: None)
    monkeypatch.setattr(sender, "forget_tokens", AsyncMock())
    with patch.object(messaging, "send_each_for_multicast", autospec=True) as send:
        yield send


async def test_each_token_gets_its_own_outcome(fcm):
    fcm.return_value = _answer(None, messaging.UnregisteredError("gone"), exceptions.UnavailableError("503"))
    outcome = await sender.push_to_tokens(["a", "b", "c"], title="T", body="B", deep_link="/vocabulary")
    assert outcome == {"a": "sent", "b": "failed", "c": "unknown"}
    assert fcm.call_args.args[0].data == {"type": "campaign", "route": "/vocabulary"}


async def test_a_call_that_broke_may_have_been_delivered(fcm):
    fcm.side_effect = ConnectionError("reset")
    assert await sender.push_to_tokens(["a"], title="T", body="B") == {"a": "unknown"}


async def test_large_audiences_go_in_chunks(fcm):
    fcm.side_effect = lambda message: _answer(*[None] * len(message.tokens))
    tokens = [f"t{n}" for n in range(1100)]
    outcome = await sender.push_to_tokens(tokens, title="T", body="B")
    assert set(outcome.values()) == {"sent"} and len(outcome) == 1100
    assert [len(call.args[0].tokens) for call in fcm.call_args_list] == [500, 500, 100]


async def test_nothing_is_sent_without_firebase(monkeypatch):
    def missing():
        raise RuntimeError("no credentials")

    monkeypatch.setattr(sender, "_init_firebase_app", missing)
    assert await sender.push_to_tokens(["a"], title="T", body="B") == {"a": "skipped"}
    assert await sender.push_to_tokens([], title="T", body="B") == {}
