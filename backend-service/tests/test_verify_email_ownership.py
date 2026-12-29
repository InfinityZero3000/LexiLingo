"""Someone registers another person's address. The mailed link proves the inbox, not that someone:
their password and sessions must not survive the owner's click."""

import time
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.firebase_auth import get_or_create_user_from_claims
from app.core.security import create_user_access_token, get_password_hash
from app.models.user import User, UserAuthIdentity, UserDevice
from app.routes import auth
from app.services.apple_sign_in import AppleSignInRefused, user_for_apple_claims
from app.services.auth_service import issue_refresh_token, lock_signed_in_user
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


async def test_an_early_facebook_session_cannot_link_itself_back(async_client, db_session, monkeypatch):
    """The account has no password, so its access token must die some other way."""
    user, token = await _account(db_session, provider=("facebook",))
    planted = _bearer(user)
    db_session.add(UserDevice(user_id=user.id, device_id="theirs", device_type="android", fcm_token="their-phone"))
    await db_session.commit()

    await async_client.post(f"{BASE}/verify-email", json={"token": token})

    assert (await async_client.get(f"{BASE}/me", headers=planted)).status_code == 401
    linked = await async_client.post(f"{BASE}/facebook/link", json={"id_token": "x" * 40}, headers=planted)
    assert linked.status_code == 401
    assert await db_session.scalar(select(UserDevice.fcm_token).execution_options(populate_existing=True)) is None


async def test_google_ends_an_early_facebook_session_too(async_client, db_session):
    user, _ = await _account(db_session, provider=("facebook",))
    planted = _bearer(user)

    await get_or_create_user_from_claims(db_session, {
        "email": user.email, "email_verified": True, "uid": "g", "firebase": {"sign_in_provider": "google.com"},
    })

    assert (await async_client.get(f"{BASE}/me", headers=planted)).status_code == 401
    await db_session.refresh(user)
    assert user.provider == ["google"]


async def test_the_password_stays_when_facebook_was_linked_beside_it(async_client, db_session):
    user, token = await _account(db_session, provider=("local", "facebook"))
    await async_client.post(f"{BASE}/verify-email", json={"token": token, "new_password": OWN})
    await db_session.refresh(user)
    assert user.provider == ["local"]


async def test_a_new_password_is_stored_even_when_the_session_is_proof(async_client, db_session):
    user, token = await _account(db_session)
    done = await async_client.post(
        f"{BASE}/verify-email", json={"token": token, "ask_password": True, "new_password": OWN}, headers=_bearer(user)
    )
    assert done.json()["verified"] is True
    assert (await _login(async_client, OWN)).status_code == 200


async def test_a_sign_in_in_flight_during_the_cut_gets_no_lasting_session(async_client, db_session):
    user, token = await _account(db_session)
    first_hash = user.hashed_password
    await async_client.post(f"{BASE}/verify-email", json={"token": token})
    # The login checked the old password first and stores its row only now.
    late = await issue_refresh_token(db_session, user.id, first_hash)

    assert (await async_client.post(f"{BASE}/refresh", json={"refresh_token": late})).status_code == 401


async def test_a_request_authenticated_before_the_cut_cannot_undo_it(db_session, db_engine):
    user, _ = await _account(db_session)
    async with async_sessionmaker(db_engine, expire_on_commit=False)() as other:
        owner = await other.get(User, user.id)
        owner.hashed_password = get_password_hash(OWN)
        await other.commit()
    with pytest.raises(HTTPException) as ended:
        await lock_signed_in_user(db_session, user)
    assert ended.value.status_code == 401


@pytest.mark.parametrize("through", ["link", "google"])
async def test_an_early_apple_identity_does_not_open_the_proven_account(async_client, db_session, through):
    early = {"sub": "theirs", "email": "victim@example.com", "email_verified": False}
    user = (await user_for_apple_claims(db_session, dict(early))).user
    await db_session.commit()
    assert user.is_verified is False

    if through == "link":
        token = auth._email_verification_token(user)
        await async_client.post(f"{BASE}/verify-email", json={"token": token})
    else:
        await get_or_create_user_from_claims(db_session, {
            "email": user.email, "email_verified": True, "uid": "g", "firebase": {"sign_in_provider": "google.com"},
        })

    await db_session.refresh(user)
    assert user.provider == (["local"] if through == "link" else ["google"])
    assert await db_session.scalar(select(UserAuthIdentity.id)) is None
    with pytest.raises(AppleSignInRefused):
        await user_for_apple_claims(db_session, dict(early))


async def test_a_signed_in_learner_can_change_the_password_and_link_facebook(async_client, db_session):
    """Through the real routes: the user is loaded as in production, with its role joined."""
    user, _ = await _account(db_session)
    headers, email = _bearer(user), user.email
    db_session.expunge_all()
    claims = {"email": email, "uid": "f", "firebase": {"sign_in_provider": "facebook.com"}}
    with patch("app.core.firebase_auth.verify_firebase_token", return_value=claims):
        linked = await async_client.post(f"{BASE}/facebook/link", json={"id_token": "x" * 40}, headers=headers)
    assert linked.status_code == 200, linked.text

    db_session.expunge_all()
    changed = await async_client.post(
        f"{BASE}/change-password", json={"current_password": FIRST, "new_password": OWN}, headers=headers
    )
    assert changed.status_code == 200, changed.text
    assert (await _login(async_client, OWN)).status_code == 200


async def test_the_app_recognises_a_dead_link_by_these_sentences(async_client, db_session):
    """`_deadLinkMessages` in auth_provider.dart; any other answer keeps the form and offers a retry."""
    user, token = await _account(db_session)
    user.is_active = False
    await db_session.commit()
    answers = [
        (await async_client.post(f"{BASE}/verify-email", json={"token": t})).json()["error"]["message"]
        for t in ("not-a-token", token)
    ]
    await db_session.delete(user)
    await db_session.commit()
    gone = await async_client.post(f"{BASE}/verify-email", json={"token": token})
    assert [*answers, gone.json()["error"]["message"]] == [
        "Invalid or expired verification token", "User account is inactive", "User not found",
    ]
