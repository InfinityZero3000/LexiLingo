"""Tests for api/routes/ranking_agent.py — ranking agent insights endpoint."""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi import FastAPI
from httpx import AsyncClient, ASGITransport

from api.routes.ranking_agent import router


def _make_app() -> FastAPI:
    app = FastAPI()
    app.include_router(router)
    return app


_XP_EVENT_PAYLOAD = {
    "job_type": "xp_event",
    "artifact": {
        "target_user_count": 250,
        "multiplier": 2.0,
        "duration_hours": 24,
        "estimated_total_xp_delta": 12500,
    },
}


@pytest.mark.asyncio
async def test_insights_missing_key_returns_403(monkeypatch):
    monkeypatch.setenv("AI_ADMIN_API_KEY", "secret-key")
    app = _make_app()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/api/v1/internal/ranking-agent/insights",
            json=_XP_EVENT_PAYLOAD,
        )

    assert response.status_code == 403


@pytest.mark.asyncio
async def test_insights_wrong_key_returns_403(monkeypatch):
    monkeypatch.setenv("AI_ADMIN_API_KEY", "correct-key")
    app = _make_app()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/api/v1/internal/ranking-agent/insights",
            json=_XP_EVENT_PAYLOAD,
            headers={"X-Admin-Api-Key": "wrong-key"},
        )

    assert response.status_code == 403


@pytest.mark.asyncio
async def test_insights_no_env_key_returns_503(monkeypatch):
    monkeypatch.delenv("AI_ADMIN_API_KEY", raising=False)
    app = _make_app()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/api/v1/internal/ranking-agent/insights",
            json=_XP_EVENT_PAYLOAD,
            headers={"X-Admin-Api-Key": "any-key"},
        )

    assert response.status_code == 503
    assert "AI_ADMIN_API_KEY" in response.json()["detail"]


@pytest.mark.asyncio
async def test_insights_returns_insight_string_when_groq_responds(monkeypatch):
    monkeypatch.setenv("AI_ADMIN_API_KEY", "valid-admin-key")
    app = _make_app()

    insight_text = "A 2x boost for 250 learners over a day is modest. Consider a weekend window to reach more of them."

    mock_groq_pool = MagicMock()

    with (
        patch("api.routes.ranking_agent.get_ranking_insights", new=AsyncMock(return_value=insight_text)),
        patch("api.routes.ranking_agent.get_groq_key_pool", return_value=mock_groq_pool),
    ):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post(
                "/api/v1/internal/ranking-agent/insights",
                json=_XP_EVENT_PAYLOAD,
                headers={"X-Admin-Api-Key": "valid-admin-key"},
            )

    assert response.status_code == 200
    data = response.json()
    assert data["insight"] == insight_text
    assert data["skipped"] is False


@pytest.mark.asyncio
async def test_insights_returns_skipped_true_when_groq_returns_none(monkeypatch):
    monkeypatch.setenv("AI_ADMIN_API_KEY", "valid-admin-key")
    app = _make_app()

    mock_groq_pool = MagicMock()

    with (
        patch("api.routes.ranking_agent.get_ranking_insights", new=AsyncMock(return_value=None)),
        patch("api.routes.ranking_agent.get_groq_key_pool", return_value=mock_groq_pool),
    ):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post(
                "/api/v1/internal/ranking-agent/insights",
                json=_XP_EVENT_PAYLOAD,
                headers={"X-Admin-Api-Key": "valid-admin-key"},
            )

    assert response.status_code == 200
    data = response.json()
    assert data["insight"] is None
    assert data["skipped"] is True
