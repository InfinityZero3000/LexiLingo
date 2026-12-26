"""Course, unit, exercise and shop image uploads: real files in tmp_path, faked DB."""

import re
import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.routes import admin_courses
from app.services import media_storage

COURSE = "/api/v1/admin/upload/course-image"
SHOP = "/api/v1/admin/upload/shop-icon"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
WEBP = b"RIFF\x24\x00\x00\x00WEBPVP8 " + b"\x00" * 64


def _admin():
    user = MagicMock()
    user.id = uuid.UUID("550e8400-e29b-41d4-a716-446655440002")
    user.role_id = uuid.uuid4()
    user.role_level = 1
    user.signed_in_with = "google"
    return user


def _make_app(tmp_path, monkeypatch, granted: set[str]):
    from app.core.database import get_db
    from app.core.dependencies import get_current_user
    from app.main import app

    monkeypatch.setattr(media_storage, "MEDIA_DIR", tmp_path)
    monkeypatch.setattr(admin_courses.settings, "MEDIA_PUBLIC_BASE_URL", "https://api.example.test")

    async def execute(statement, *args, **kwargs):
        params = statement.compile().params
        slugs = {v for value in params.values() for v in (value if isinstance(value, (list, tuple)) else [value])}
        hit = next((s for s in slugs if isinstance(s, str) and s in granted), None)
        return MagicMock(first=MagicMock(return_value=(hit,) if hit else None))

    session = MagicMock(execute=AsyncMock(side_effect=execute))

    async def fake_db():
        yield session

    app.dependency_overrides[get_db] = fake_db
    app.dependency_overrides[get_current_user] = _admin
    return app


@pytest.fixture
def make_client(tmp_path, monkeypatch):
    apps = []

    def factory(granted: set[str]):
        app = _make_app(tmp_path, monkeypatch, granted)
        apps.append(app)
        return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")

    yield factory
    for app in apps:
        app.dependency_overrides.clear()


def _post(client, url, body=PNG, name="pic.png", ctype="image/png", **params):
    return client.post(url, params=params, files={"file": (name, body, ctype)})


@pytest.mark.parametrize("kind,subdir", [("thumbnail", "courses"), ("unit", "units"), ("exercise", "exercises")])
async def test_course_image_kinds_land_in_their_folder(make_client, tmp_path, kind, subdir):
    async with make_client({"courses:create"}) as client:
        resp = await _post(client, COURSE, kind=kind)
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert re.fullmatch(rf"https://api\.example\.test/media/{subdir}/[0-9a-f]{{32}}\.png", data["url"])
    assert (tmp_path / subdir / data["filename"]).read_bytes() == PNG


async def test_unknown_kind_is_refused(make_client, tmp_path):
    async with make_client({"courses:create"}) as client:
        resp = await _post(client, COURSE, kind="../etc")
    assert resp.status_code == 422
    assert not any(tmp_path.iterdir())


async def test_shop_icon_needs_shop_permission(make_client, tmp_path):
    async with make_client({"courses:create"}) as client:
        resp = await _post(client, SHOP)
    assert resp.status_code == 403
    assert not (tmp_path / "shop").exists()

    async with make_client({"shop:create"}) as client:
        resp = await _post(client, SHOP, JPEG, "icon.jpeg", "image/jpeg")
    assert resp.status_code == 200
    assert re.fullmatch(r"https://api\.example\.test/media/shop/[0-9a-f]{32}\.jpg", resp.json()["data"]["url"])


async def test_course_image_needs_courses_permission(make_client, tmp_path):
    async with make_client({"shop:create"}) as client:
        resp = await _post(client, COURSE)
    assert resp.status_code == 403
    assert not any(tmp_path.iterdir())


async def test_extension_follows_the_bytes_not_the_filename(make_client, tmp_path):
    async with make_client({"courses:create"}) as client:
        resp = await _post(client, COURSE, WEBP, "photo.png", "image/webp")
    assert resp.status_code == 200
    assert resp.json()["data"]["filename"].endswith(".webp")


async def test_spoofed_content_type_is_refused(make_client, tmp_path):
    async with make_client({"courses:create"}) as client:
        resp = await _post(client, COURSE, b"<html><script>alert(1)</script>", "x.png", "image/png")
    assert resp.status_code == 400
    assert not (tmp_path / "courses").exists()
