"""GET /api/v1/users/me/bootstrap against the real routes."""
import pytest
from httpx import AsyncClient

API = "/api/v1"
SECTIONS = {
    "user",
    "level_full",
    "streak",
    "weekly_progress",
    "enrolled_courses",
    "daily_challenges",
    "wallet",
    "xp_profile",
    "proficiency_profile",
}
# Deterministic reads: the bundle must equal what the endpoint itself returns.
SAME_AS_STANDALONE = ["level_full", "streak", "wallet", "xp_profile"]


@pytest.mark.asyncio
async def test_bootstrap_returns_every_section_ok(async_client: AsyncClient, auth_headers: dict):
    response = await async_client.get(f"{API}/users/me/bootstrap", headers=auth_headers)
    assert response.status_code == 200
    sections = response.json()["data"]["sections"]
    assert set(sections) == SECTIONS
    failed = {k: v["status"] for k, v in sections.items() if v["status"] != 200}
    assert not failed, failed


def _without_clock(value):
    if isinstance(value, dict):
        return {k: _without_clock(v) for k, v in value.items() if k not in {"timestamp", "server_time", "request_id"}}
    if isinstance(value, list):
        return [_without_clock(v) for v in value]
    return value


@pytest.mark.asyncio
async def test_sections_match_their_standalone_endpoints(async_client: AsyncClient, auth_headers: dict):
    sections = (await async_client.get(f"{API}/users/me/bootstrap", headers=auth_headers)).json()["data"]["sections"]
    for key in SAME_AS_STANDALONE:
        section = sections[key]
        alone = await async_client.get(f"{API}{section['path']}", headers=auth_headers)
        assert alone.status_code == 200, key
        assert _without_clock(section["body"]) == _without_clock(alone.json()), key


@pytest.mark.asyncio
async def test_bootstrap_requires_authentication(async_client: AsyncClient):
    assert (await async_client.get(f"{API}/users/me/bootstrap")).status_code in (401, 403)
