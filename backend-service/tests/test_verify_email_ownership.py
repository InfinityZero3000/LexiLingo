"""Someone registers another person's address. The mailed link proves the inbox, not that someone:
their password and sessions must not survive the owner's click."""

import time
from unittest.mock import AsyncMock

import pytest

from app.core.security import create_user_access_token, get_password_hash
from app.models.user import User
from app.routes import auth
from app.services.email_service import EmailService

BASE = "/api/v1/auth"
FIRST = "Registered-pass-42!"
OWN = "Owner-chosen-pass-42!"


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    monkeypatch.setattr(EmailService, "send_welcome_email", AsyncMock(return_value=True))


async def _account(db, *, provider=("local",)) -> tuple[User, str]:
    user = User(
        email="victim@example.com", username="victim", display_name="V", hashed_password=get_password_hash(FIRST),
        is_active=True, is_verified=False, provider=list(provider), level="A1",
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user, auth._email_verification_token(user)


async def _login(client, password):
    return await client.post(f"{BASE}/login", json={"email": "victim@example.com", "password": password})


def _bearer(user):
    token = create_user_access_token(user.id, user.hashed_password, auth_time=int(time.time()), amr="password")
    return {"Authorization": f"Bearer {token}"}


async def test_an_old_client_click_ends_the_first_password_and_sessions(async_client, db_session):
    _, token = await _account(db_session)
    planted = (await _login(async_client, FIRST)).json()

    done = (await async_client.post(f"{BASE}/verify-email", json={"token": token})).json()

    assert done["verified"] is True
    assert (await _login(async_client, FIRST)).status_code == 401
    old = {"Authorization": f"Bearer {planted['access_token']}"}
    assert (await async_client.get(f"{BASE}/me", headers=old)).status_code == 401
    renewed = await async_client.post(f"{BASE}/refresh", json={"refresh_token": planted["refresh_token"]})
    assert renewed.status_code == 401
    mine = {"Authorization": f"Bearer {done['access_token']}"}
    assert (await async_client.get(f"{BASE}/me", headers=mine)).status_code == 200


async def test_a_client_that_can_ask_changes_nothing_until_it_does(async_client, db_session):
    user, token = await _account(db_session)
    body = {"token": token, "issue_session": False, "ask_password": True}

    asked = (await async_client.post(f"{BASE}/verify-email", json=body)).json()

    assert (asked["verified"], asked["needs_password"], asked["has_password"]) == (False, True, True)
    await db_session.refresh(user)
    assert user.is_verified is False
    wrong = (await async_client.post(f"{BASE}/verify-email", json={**body, "password": "not it"})).json()
    assert (wrong["verified"], wrong["needs_password"]) == (False, True)


async def test_the_registration_password_keeps_the_account_as_it_is(async_client, db_session):
    _, token = await _account(db_session)
    session = (await _login(async_client, FIRST)).json()

    done = await async_client.post(
        f"{BASE}/verify-email", json={"token": token, "issue_session": False, "ask_password": True, "password": FIRST}
    )

    assert done.json()["verified"] is True
    assert (await _login(async_client, FIRST)).status_code == 200
    kept = {"Authorization": f"Bearer {session['access_token']}"}
    assert (await async_client.get(f"{BASE}/me", headers=kept)).status_code == 200


async def test_the_registering_session_is_proof_too(async_client, db_session):
    user, token = await _account(db_session)

    done = await async_client.post(f"{BASE}/verify-email", json={"token": token}, headers=_bearer(user))

    assert done.json()["verified"] is True
    assert (await _login(async_client, FIRST)).status_code == 200


async def test_another_accounts_session_is_not_proof(async_client, db_session, test_user):
    _, token = await _account(db_session)

    await async_client.post(f"{BASE}/verify-email", json={"token": token}, headers=_bearer(test_user))

    assert (await _login(async_client, FIRST)).status_code == 401


async def test_a_new_password_replaces_the_first_one(async_client, db_session):
    _, token = await _account(db_session)

    done = await async_client.post(
        f"{BASE}/verify-email", json={"token": token, "issue_session": False, "ask_password": True, "new_password": OWN}
    )

    assert done.json()["verified"] is True
    assert (await _login(async_client, OWN)).status_code == 200
    assert (await _login(async_client, FIRST)).status_code == 401


async def test_a_facebook_only_account_keeps_a_way_in(async_client, db_session):
    user, token = await _account(db_session, provider=("facebook",))

    asked = await async_client.post(f"{BASE}/verify-email", json={"token": token, "ask_password": True})
    assert asked.json()["has_password"] is False
    assert (await async_client.post(f"{BASE}/verify-email", json={"token": token})).json()["verified"] is True

    await db_session.refresh(user)
    assert user.provider == ["local"], "a reset link must work for the inbox owner"
