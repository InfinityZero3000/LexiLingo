"""The app-version route answers without an account and blocks nobody by default."""

import pytest
from pydantic import ValidationError

from app.core.config import Settings, settings


async def test_defaults_block_nobody(async_client):
    response = await async_client.get("/api/v1/public/app-version")

    assert response.status_code == 200
    body = response.json()
    assert body["ios"]["min_version"] == body["android"]["min_version"] == ""


async def test_serves_the_configured_floor_per_platform(async_client, monkeypatch):
    monkeypatch.setattr(settings, "APP_MIN_VERSION_ANDROID", "1.19.0")
    monkeypatch.setattr(settings, "APP_LATEST_VERSION_ANDROID", "1.20.1")

    body = (await async_client.get("/api/v1/public/app-version")).json()

    assert body["android"]["min_version"] == "1.19.0"
    assert body["android"]["latest_version"] == "1.20.1"
    assert body["ios"]["min_version"] == ""


@pytest.mark.parametrize("value", ["1.19", "v1.19.0", "1.19.0+28", "latest"])
def test_a_mistyped_version_is_refused_at_startup(value):
    with pytest.raises(ValidationError, match="APP_MIN_VERSION_IOS"):
        Settings(APP_MIN_VERSION_IOS=value)
