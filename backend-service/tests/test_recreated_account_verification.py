"""Verification links belong to account identities, even when an email is reused.

Account creation, verification and deletion use the real PostgreSQL test DB.
Only outbound mail and the external Redis connection are replaced.
"""

import time
import uuid
from unittest.mock import AsyncMock

import bcrypt
import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.security import create_user_access_token
from app.models.user import User
from app.routes import auth
from app.services.email_service import EmailService, SendOutcome, SendStatus


BASE = "/api/v1/auth"
EMAIL = "recreated.learner@gmail.com"
PASSWORD = "Fresh-account-42!"
PASSWORD_HASH = bcrypt.hashpw(PASSWORD.encode(), bcrypt.gensalt(rounds=4)).decode()


@pytest.fixture
def verification_mail(monkeypatch):
    send = AsyncMock(return_value=SendOutcome(SendStatus.SENT))
    monkeypatch.setattr(EmailService, "send_verification_email", send)
    monkeypatch.setattr(
        EmailService, "send_welcome_email", AsyncMock(return_value=True)
    )
    monkeypatch.setattr(
        EmailService, "send_password_reset_email", AsyncMock(return_value=True)
    )
    monkeypatch.setattr(
        EmailService, "send_password_changed_email", AsyncMock(return_value=True)
    )
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.test")
    monkeypatch.setattr(settings, "SMTP_USERNAME", "test-sender")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "test-only-not-a-secret")
    monkeypatch.setattr(auth.RedisClient, "get_instance", AsyncMock(return_value=None))
    auth._verification_resend_cooldowns.clear()
    auth._verification_resend_history.clear()
    yield send
    auth._verification_resend_cooldowns.clear()
    auth._verification_resend_history.clear()


async def _register(client, *, email=EMAIL):
    response = await client.post(
        f"{BASE}/register",
        json={
            "email": email,
            "username": "recreated_learner",
            "password": PASSWORD,
            "display_name": "Recreated Learner",
        },
    )
    assert response.status_code == 201, response.text
    return uuid.UUID(response.json()["id"])


async def _delete_verified_account(client, db_session, verification_mail):
    old_id = await _register(client)
    old_token = verification_mail.call_args.args[1]
    verified = await client.post(
        f"{BASE}/verify-email",
        json={"token": old_token, "issue_session": False},
    )
    assert verified.status_code == 200
    old_user = await db_session.scalar(select(User).where(User.id == old_id))
    assert old_user.is_verified is True
    token = create_user_access_token(
        old_id,
        old_user.hashed_password,
        auth_time=int(time.time()),
        amr="password",
    )
    deleted = await client.delete(
        "/api/v1/users/me/permanent",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert deleted.status_code == 200, deleted.text
    assert await db_session.scalar(select(User).where(User.id == old_id)) is None
    return old_id, old_token


async def _local_user(db_session, *, email="repair.learner@gmail.con"):
    user = User(
        email=email,
        username=f"repair_{uuid.uuid4().hex[:12]}",
        display_name="Repair Learner",
        hashed_password=PASSWORD_HASH,
        is_active=True,
        is_verified=False,
        provider=["local"],
        native_language="vi",
        level="A1",
    )
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    return user


def _headers(user):
    token = create_user_access_token(
        user.id,
        user.hashed_password,
        auth_time=int(time.time()),
        amr="password",
    )
    return {"Authorization": f"Bearer {token}"}


async def test_recreated_account_resend_targets_new_identity(
    async_client, db_session, verification_mail
):
    old_id, _ = await _delete_verified_account(
        async_client, db_session, verification_mail
    )
    new_id = await _register(async_client)
    assert new_id != old_id
    new_user = await db_session.scalar(select(User).where(User.id == new_id))
    assert new_user.is_verified is False
    verification_mail.reset_mock()

    resent = await async_client.post(
        f"{BASE}/resend-verification", json={"email": EMAIL.upper()}
    )
    assert resent.status_code == 200
    verification_mail.assert_awaited_once()
    assert verification_mail.call_args.args[0] == EMAIL
    token = verification_mail.call_args.args[1]
    verified = await async_client.post(
        f"{BASE}/verify-email", json={"token": token, "issue_session": False}
    )
    assert verified.status_code == 200
    assert verified.json()["verified"] is True
    await db_session.refresh(new_user)
    assert new_user.is_verified is True


async def test_deleted_account_link_cannot_verify_or_sign_in_recreated_account(
    async_client, db_session, verification_mail
):
    old_id, old_token = await _delete_verified_account(
        async_client, db_session, verification_mail
    )
    new_id = await _register(async_client)
    assert new_id != old_id
    new_token = verification_mail.call_args.args[1]

    stale = await async_client.post(
        f"{BASE}/verify-email", json={"token": old_token, "issue_session": True}
    )
    assert stale.status_code in (400, 404)
    assert "access_token" not in stale.json().get("data", {})
    new_user = await db_session.scalar(select(User).where(User.id == new_id))
    assert new_user.is_verified is False

    fresh = await async_client.post(
        f"{BASE}/verify-email", json={"token": new_token, "issue_session": False}
    )
    assert fresh.status_code == 200
    await db_session.refresh(new_user)
    assert new_user.is_verified is True


async def test_public_resend_keeps_recipient_cooldown_for_recreated_email(
    async_client, db_session, verification_mail
):
    await _delete_verified_account(async_client, db_session, verification_mail)
    await _register(async_client)
    verification_mail.reset_mock()

    first = await async_client.post(
        f"{BASE}/resend-verification", json={"email": EMAIL}
    )
    second = await async_client.post(
        f"{BASE}/resend-verification", json={"email": EMAIL.upper()}
    )
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    verification_mail.assert_awaited_once()


async def test_correct_unverified_email_then_resend_verifies_same_account(
    async_client, db_session, verification_mail
):
    user = await _local_user(db_session)
    old_address_token = auth._email_verification_token(user)
    headers = _headers(user)
    user_id = user.id

    corrected = await async_client.post(
        f"{BASE}/change-unverified-email",
        json={"email": "Repair.Learner@GMAIL.COM", "current_password": PASSWORD},
        headers=headers,
    )
    assert corrected.status_code == 200, corrected.text
    assert corrected.json()["email"] == "repair.learner@gmail.com"
    assert corrected.json()["is_verified"] is False
    assert corrected.json()["id"] == str(user_id)
    verification_mail.assert_not_awaited()

    # The earlier link proves the old inbox, not the newly corrected inbox.
    stale = await async_client.post(
        f"{BASE}/verify-email",
        json={"token": old_address_token, "issue_session": True},
    )
    assert stale.status_code == 400
    await db_session.refresh(user)
    assert user.id == user_id
    assert user.is_verified is False

    sent = await async_client.post(
        f"{BASE}/resend-verification/me", headers=headers
    )
    assert sent.status_code == 200, sent.text
    verification_mail.assert_awaited_once()
    assert verification_mail.call_args.args[0] == "repair.learner@gmail.com"
    new_token = verification_mail.call_args.args[1]
    verified = await async_client.post(
        f"{BASE}/verify-email", json={"token": new_token, "issue_session": False}
    )
    assert verified.status_code == 200
    await db_session.refresh(user)
    assert user.is_verified is True
    stale_again = await async_client.post(
        f"{BASE}/verify-email", json={"token": old_address_token}
    )
    assert stale_again.status_code == 400


async def test_corrected_address_is_saved_even_if_separate_resend_fails(
    async_client, db_session, verification_mail
):
    user = await _local_user(db_session)
    headers = _headers(user)
    corrected = await async_client.post(
        f"{BASE}/change-unverified-email",
        json={"email": "repair.learner@gmail.com", "current_password": PASSWORD},
        headers=headers,
    )
    assert corrected.status_code == 200
    verification_mail.return_value = SendOutcome(SendStatus.FAILED, "SMTP rejected")
    sent = await async_client.post(
        f"{BASE}/resend-verification/me", headers=headers
    )
    assert sent.status_code == 503
    await db_session.refresh(user)
    assert user.email == "repair.learner@gmail.com"
    assert user.is_verified is False


@pytest.mark.parametrize("kind", ["verified", "social"])
async def test_email_correction_forbids_verified_or_social_accounts(
    async_client, db_session, verification_mail, kind
):
    user = await _local_user(db_session)
    if kind == "verified":
        user.is_verified = True
    else:
        user.provider = ["google"]
    await db_session.commit()
    old_email = user.email
    response = await async_client.post(
        f"{BASE}/change-unverified-email",
        json={"email": "repair.learner@gmail.com", "current_password": PASSWORD},
        headers=_headers(user),
    )
    assert response.status_code == 403
    await db_session.refresh(user)
    assert user.email == old_email
    verification_mail.assert_not_awaited()


async def test_email_correction_requires_current_password(
    async_client, db_session, verification_mail
):
    user = await _local_user(db_session)
    old_email = user.email
    response = await async_client.post(
        f"{BASE}/change-unverified-email",
        json={"email": "repair.learner@gmail.com", "current_password": "Wrong-password-42!"},
        headers=_headers(user),
    )
    assert response.status_code == 400
    assert response.json()["error"]["message"] == "Current password is incorrect"
    await db_session.refresh(user)
    assert user.email == old_email
    assert user.is_verified is False
    verification_mail.assert_not_awaited()


async def test_email_correction_rejects_case_insensitive_duplicate(
    async_client, db_session, verification_mail
):
    user = await _local_user(db_session)
    existing = await _local_user(db_session, email="Already.Used@GMAIL.COM")
    response = await async_client.post(
        f"{BASE}/change-unverified-email",
        json={"email": "already.used@gmail.com", "current_password": PASSWORD},
        headers=_headers(user),
    )
    assert response.status_code == 409
    await db_session.refresh(user)
    await db_session.refresh(existing)
    assert user.email == "repair.learner@gmail.con"
    assert existing.email == "Already.Used@GMAIL.COM"
    verification_mail.assert_not_awaited()


@pytest.mark.parametrize(
    "path,body",
    [
        ("change-unverified-email", {"email": "repair.learner@gmail.com", "current_password": PASSWORD}),
        ("resend-verification/me", None),
    ],
)
async def test_email_repair_actions_require_authentication(
    async_client, verification_mail, path, body
):
    response = await async_client.post(f"{BASE}/{path}", json=body)
    assert response.status_code in (401, 403)
    verification_mail.assert_not_awaited()


@pytest.mark.parametrize("configured", [True, False])
async def test_authenticated_resend_reports_delivery_failure(
    async_client, db_session, verification_mail, monkeypatch, configured
):
    user = await _local_user(db_session, email="repair.learner@gmail.com")
    if configured:
        verification_mail.return_value = SendOutcome(SendStatus.FAILED, "SMTP rejected")
    else:
        monkeypatch.setattr(settings, "SMTP_HOST", None)
    response = await async_client.post(
        f"{BASE}/resend-verification/me", headers=_headers(user)
    )
    assert response.status_code == 503
    if configured:
        verification_mail.assert_awaited_once()
    else:
        verification_mail.assert_not_awaited()


async def test_authenticated_resend_rejects_already_verified_account(
    async_client, db_session, verification_mail
):
    user = await _local_user(db_session, email="repair.learner@gmail.com")
    user.is_verified = True
    await db_session.commit()
    response = await async_client.post(
        f"{BASE}/resend-verification/me", headers=_headers(user)
    )
    assert response.status_code == 400
    verification_mail.assert_not_awaited()


async def test_authenticated_resend_respects_public_recipient_cooldown(
    async_client, db_session, verification_mail
):
    user = await _local_user(db_session, email="repair.learner@gmail.com")
    first = await async_client.post(
        f"{BASE}/resend-verification", json={"email": user.email}
    )
    second = await async_client.post(
        f"{BASE}/resend-verification/me", headers=_headers(user)
    )
    assert first.status_code == 200
    assert second.status_code == 429
    verification_mail.assert_awaited_once()


async def test_authenticated_resend_quota_cannot_be_evaded_by_changing_address(
    async_client, db_session, verification_mail
):
    user = await _local_user(db_session, email="quota.repair.0@gmail.com")
    headers = _headers(user)
    for index in range(6):
        # Wait out the minute cooldown without discarding the rolling-hour
        # history: changing recipient must still consume the same account quota.
        auth._verification_resend_cooldowns.clear()
        corrected = await async_client.post(
            f"{BASE}/change-unverified-email",
            json={"email": f"quota.repair.{index}@gmail.com", "current_password": PASSWORD},
            headers=headers,
        )
        assert corrected.status_code == 200
        sent = await async_client.post(
            f"{BASE}/resend-verification/me", headers=headers
        )
        assert sent.status_code == (200 if index < 5 else 429), sent.text
    assert verification_mail.await_count == 5


async def test_public_resend_does_not_reveal_unknown_or_verified_accounts(
    async_client, db_session, verification_mail
):
    user = await _local_user(db_session, email="verified.learner@gmail.com")
    user.is_verified = True
    await db_session.commit()
    unknown = await async_client.post(
        f"{BASE}/resend-verification", json={"email": "missing.learner@gmail.com"}
    )
    verified = await async_client.post(
        f"{BASE}/resend-verification", json={"email": user.email}
    )
    assert unknown.status_code == verified.status_code == 200
    assert unknown.json() == verified.json()
    verification_mail.assert_not_awaited()


@pytest.mark.parametrize("already_verified", [False, True])
async def test_verification_link_without_email_claim_is_rejected(
    async_client, db_session, verification_mail, already_verified
):
    from app.core.security import create_verification_token

    user = await _local_user(db_session)
    user.is_verified = already_verified
    await db_session.commit()
    token = create_verification_token({"sub": str(user.id), "purpose": "email_verify"})
    response = await async_client.post(
        f"{BASE}/verify-email", json={"token": token, "issue_session": False}
    )
    assert response.status_code == 400
    await db_session.refresh(user)
    assert user.is_verified is already_verified


async def test_old_reset_link_cannot_verify_corrected_email_but_new_reset_works(
    async_client, db_session, verification_mail
):
    user = await _local_user(db_session)
    headers = _headers(user)
    original_hash = user.hashed_password
    requested = await async_client.post(
        f"{BASE}/forgot-password", json={"email": user.email}
    )
    assert requested.status_code == 200
    old_token = EmailService.send_password_reset_email.call_args.kwargs["reset_token"]
    corrected = await async_client.post(
        f"{BASE}/change-unverified-email",
        json={"email": "repair.learner@gmail.com", "current_password": PASSWORD},
        headers=headers,
    )
    assert corrected.status_code == 200

    stale = await async_client.post(
        f"{BASE}/reset-password",
        json={"token": old_token, "new_password": "Rejected-new-password-42!"},
    )
    assert stale.status_code == 400
    await db_session.refresh(user)
    assert user.hashed_password == original_hash
    assert user.email == "repair.learner@gmail.com"
    assert user.is_verified is False
    EmailService.send_password_changed_email.assert_not_awaited()

    requested_again = await async_client.post(
        f"{BASE}/forgot-password", json={"email": user.email}
    )
    assert requested_again.status_code == 200
    new_token = EmailService.send_password_reset_email.call_args.kwargs["reset_token"]
    new_password = "Accepted-new-password-42!"
    fresh = await async_client.post(
        f"{BASE}/reset-password",
        json={"token": new_token, "new_password": new_password},
    )
    assert fresh.status_code == 200
    await db_session.refresh(user)
    assert bcrypt.checkpw(new_password.encode(), user.hashed_password.encode())
    assert user.is_verified is True
    EmailService.send_password_changed_email.assert_awaited_once()


@pytest.mark.parametrize("email_claim", [None, "other.inbox@gmail.com"])
async def test_reset_link_requires_current_email_claim(
    async_client, db_session, verification_mail, email_claim
):
    from app.core.security import create_verification_token, password_fingerprint

    user = await _local_user(db_session)
    original_hash = user.hashed_password
    claims = {
        "sub": str(user.id),
        "purpose": "password_reset",
        "pfp": password_fingerprint(user.hashed_password),
    }
    if email_claim is not None:
        claims["email"] = email_claim
    token = create_verification_token(claims)
    response = await async_client.post(
        f"{BASE}/reset-password",
        json={"token": token, "new_password": "Rejected-new-password-42!"},
    )
    assert response.status_code == 400
    await db_session.refresh(user)
    assert user.hashed_password == original_hash
    assert user.is_verified is False
    EmailService.send_password_changed_email.assert_not_awaited()


@pytest.mark.parametrize(
    "email",
    [
        "learner.gmail.com",
        "learner@@gmail.com",
        "learner@gmail",
        "learner@.com",
        "learner@gmail.con",
        "Learner@GMAIL.CON",
    ],
)
async def test_registration_rejects_invalid_email_before_creating_account(
    async_client, db_session, verification_mail, email
):
    response = await async_client.post(
        f"{BASE}/register",
        json={
            "email": email,
            "username": "invalid_address_learner",
            "password": PASSWORD,
        },
    )
    assert response.status_code == 422
    if email.lower().endswith("@gmail.con"):
        assert "gmail.com" in response.text.lower()
    assert await db_session.scalar(
        select(User).where(User.username == "invalid_address_learner")
    ) is None
    verification_mail.assert_not_awaited()


@pytest.mark.parametrize(
    "email",
    [
        "learner@gmail.com",
        "learner@learning-foundation.org",
        "learner@university.edu.vn",
    ],
)
async def test_registration_accepts_valid_domains_without_com_only_allowlist(
    async_client, db_session, verification_mail, email
):
    user_id = await _register(async_client, email=email)
    user = await db_session.scalar(select(User).where(User.id == user_id))
    assert user is not None
    assert user.email == email
    assert user.is_verified is False


@pytest.mark.parametrize(
    "email",
    [
        "repaired.address@gmail.con",
        "repaired.address.gmail.com",
        "repaired.address@@gmail.com",
        "repaired.address@gmail",
    ],
)
async def test_email_correction_rejects_invalid_email_without_mutation(
    async_client, db_session, verification_mail, email
):
    user = await _local_user(db_session, email="original.address@gmail.com")
    response = await async_client.post(
        f"{BASE}/change-unverified-email",
        json={"email": email, "current_password": PASSWORD},
        headers=_headers(user),
    )
    assert response.status_code == 422
    if email.endswith("@gmail.con"):
        assert "gmail.com" in response.text.lower()
    await db_session.refresh(user)
    assert user.email == "original.address@gmail.com"
    assert user.is_verified is False
    verification_mail.assert_not_awaited()


async def test_legacy_typo_account_can_still_sign_in_to_correct_address(
    async_client, db_session, verification_mail
):
    user = await _local_user(db_session, email="legacy.learner@gmail.con")
    response = await async_client.post(
        f"{BASE}/login", json={"email": user.email, "password": PASSWORD}
    )
    assert response.status_code == 200
    assert response.json()["user_id"] == str(user.id)
    assert response.json()["access_token"]
    verification_mail.assert_not_awaited()


@pytest.mark.parametrize("profile_path", [f"{BASE}/me", "/api/v1/users/me"])
@pytest.mark.parametrize(
    "providers,verified,can_correct",
    [
        (["local"], False, True),
        (["local"], True, False),
        (["google"], False, False),
        (["local", "google"], False, False),
        (["local", "facebook"], False, False),
    ],
)
async def test_profile_reports_actual_email_correction_capability(
    async_client, db_session, verification_mail,
    profile_path, providers, verified, can_correct,
):
    user = await _local_user(db_session, email="capability.learner@gmail.com")
    user.provider = providers
    user.is_verified = verified
    await db_session.commit()
    response = await async_client.get(profile_path, headers=_headers(user))
    assert response.status_code == 200
    assert response.json()["can_correct_email"] is can_correct
