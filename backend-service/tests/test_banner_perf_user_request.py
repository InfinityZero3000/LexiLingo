"""The exact home-screen banner request the load suite sends."""

from datetime import timedelta

import pytest

from app.core.security import create_access_token
from app.models.banner import Banner
from app.models.user import User

API = "/api/v1"


@pytest.fixture
async def perf_user(db_session):
    user = User(
        email="perf-load-abc123@loadtest.example.com",
        username="perf_load_abc123",
        hashed_password="x",
        display_name="perf",
        is_active=True,
        is_verified=True,
        native_language="vi",
        target_language="en",
        level="A2",
    )
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    return user


async def test_hero_banner_request_from_load_suite(async_client, db_session, perf_user):
    db_session.add(Banner(title="Hero", image_url="https://example.com/b.png", position="hero", is_active=True))
    await db_session.commit()
    token = create_access_token({"sub": str(perf_user.id), "role": "user"}, timedelta(hours=1))
    resp = await async_client.get(
        f"{API}/banners/active?position=hero",
        headers={"Authorization": f"Bearer {token}", "X-Request-ID": "perf-run-abcdef12-7"},
    )
    assert resp.status_code == 200, resp.text
    assert [b["title"] for b in resp.json()["data"]] == ["Hero"]
