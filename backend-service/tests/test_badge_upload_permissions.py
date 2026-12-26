"""Badge upload uses achievement editing rights, not unrelated content rights."""

import base64
from pathlib import Path

import pytest
from sqlalchemy import delete, select

from app.models.rbac import Permission, RolePermission
from app.routes import admin_courses
from app.services import media_storage

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4z8DwHwAFgAI/ScLbtAAAAABJRU5ErkJggg=="
)


async def grant_only(db_session, user, slug):
    await db_session.execute(delete(RolePermission).where(RolePermission.role_id == user.role_id))
    permission = await db_session.scalar(select(Permission).where(Permission.slug == slug))
    # The catalog seeds CRUD only. Exercise the wildcard with a custom grant.
    if permission is None and slug == "achievements:manage":
        permission = Permission(
            name="Manage achievements", slug=slug, resource="achievements", action="manage"
        )
        db_session.add(permission)
        await db_session.flush()
    assert permission is not None
    db_session.add(RolePermission(role_id=user.role_id, permission_id=permission.id))
    await db_session.commit()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "grant", ["achievements:create", "achievements:update", "achievements:manage"]
)
async def test_badge_upload_allows_achievement_writers_without_content_permission(
    async_client,
    db_session,
    admin_user,
    admin_headers,
    monkeypatch,
    tmp_path: Path,
    grant,
):
    await grant_only(db_session, admin_user, grant)
    monkeypatch.setattr(media_storage, "MEDIA_DIR", tmp_path)
    response = await async_client.post(
        "/api/v1/admin/upload/badge",
        headers=admin_headers,
        files={"file": ("streak30.png", PNG, "image/png")},
    )
    assert response.status_code == 200, response.text
    result = response.json()["data"]
    assert result["url"] == f"/media/badges/{result['filename']}"
    assert result["filename"] != "streak30.png"
    assert (tmp_path / "badges" / result["filename"]).read_bytes() == PNG


@pytest.mark.asyncio
@pytest.mark.parametrize("grant", ["content:create", "achievements:read", "achievements:delete"])
async def test_badge_upload_denies_unrelated_or_read_only_permission(
    async_client,
    db_session,
    admin_user,
    admin_headers,
    monkeypatch,
    tmp_path,
    grant,
):
    await grant_only(db_session, admin_user, grant)
    monkeypatch.setattr(media_storage, "MEDIA_DIR", tmp_path)
    response = await async_client.post(
        "/api/v1/admin/upload/badge",
        headers=admin_headers,
        files={"file": ("badge.png", PNG, "image/png")},
    )
    assert response.status_code == 403
    assert not (tmp_path / "badges").exists()


@pytest.mark.asyncio
async def test_badge_upload_validates_image_bytes_for_an_authorized_editor(
    async_client,
    db_session,
    admin_user,
    admin_headers,
    monkeypatch,
    tmp_path,
):
    await grant_only(db_session, admin_user, "achievements:update")
    monkeypatch.setattr(media_storage, "MEDIA_DIR", tmp_path)
    response = await async_client.post(
        "/api/v1/admin/upload/badge",
        headers=admin_headers,
        files={"file": ("badge.png", b"this is not an image", "image/png")},
    )
    assert response.status_code == 400
    assert "not a PNG" in response.json()["error"]["message"]
    assert not (tmp_path / "badges").exists()


@pytest.mark.asyncio
async def test_regular_user_cannot_upload_badges(async_client, auth_headers, monkeypatch, tmp_path):
    monkeypatch.setattr(media_storage, "MEDIA_DIR", tmp_path)
    response = await async_client.post(
        "/api/v1/admin/upload/badge",
        headers=auth_headers,
        files={"file": ("badge.png", PNG, "image/png")},
    )
    assert response.status_code == 403
    assert not (tmp_path / "badges").exists()


def test_admin_badge_suggestions_match_seed():
    from scripts.export_badge_presets import PRESETS, render_presets

    assert PRESETS.read_text(encoding="utf-8") == render_presets(), (
        "Run python -m scripts.export_badge_presets from backend-service"
    )
