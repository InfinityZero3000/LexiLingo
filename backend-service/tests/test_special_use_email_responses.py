"""Stored special-use addresses (.test, .invalid) must not break responses that echo them."""

import pytest

from app.core.security import create_access_token
from app.models.user import User

API = "/api/v1"


@pytest.mark.parametrize("email", ["x@lexilingo.test", "x@stg.invalid"])
async def test_profile_read_and_update_with_special_use_email(async_client, db_session, email):
    user = User(
        email=email,
        username="special_use_user",
        hashed_password="x",
        display_name="Before",
        is_active=True,
        is_verified=True,
        native_language="vi",
        target_language="en",
        level="A1",
    )
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    headers = {"Authorization": f"Bearer {create_access_token(data={'sub': str(user.id)})}"}

    got = await async_client.get(f"{API}/users/me", headers=headers)
    assert got.status_code == 200, got.text
    assert got.json()["email"] == email

    put = await async_client.put(f"{API}/users/me", json={"display_name": "After"}, headers=headers)
    assert put.status_code == 200, put.text
    assert put.json()["display_name"] == "After"


async def test_registration_still_rejects_special_use_email(async_client):
    resp = await async_client.post(
        f"{API}/auth/register",
        json={"email": "new@stg.invalid", "username": "newuser1", "password": "Passw0rd!long", "display_name": "N"},
    )
    assert resp.status_code == 422, resp.text
