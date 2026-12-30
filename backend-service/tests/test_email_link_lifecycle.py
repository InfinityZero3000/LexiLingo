"""Email links complete account actions without creating a browser session.

All account/token state below is stored in the real PostgreSQL test database;
only outbound email and the external revocation publisher are replaced.
"""

import asyncio
import logging
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlsplit

import bcrypt
import pytest
from fastapi import BackgroundTasks, HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.core.security import create_verification_token, password_fingerprint
from app.models.user import RefreshToken
from app.routes import auth
from app.schemas.auth import ResetPasswordRequest
from app.services.email_service import EmailService

BASE = "/api/v1/auth"


@pytest.fixture
def mail(monkeypatch):
    reset = AsyncMock(return_value=True)
    monkeypatch.setattr(EmailService, "send_password_reset_email", reset)
    monkeypatch.setattr(EmailService, "send_password_changed_email", AsyncMock(return_value=True))
    monkeypatch.setattr(EmailService, "send_welcome_email", AsyncMock(return_value=True))
    monkeypatch.setattr(auth.SessionCut, "publish", AsyncMock())
    return reset


async def test_unknown_account_is_an_error_and_sends_no_email(async_client, mail):
    response = await async_client.post(
        f"{BASE}/forgot-password", json={"email": "absent@example.com"}
    )
    assert response.status_code == 404
    assert response.json()["error"]["message"] == "Account does not exist"
    mail.assert_not_awaited()


@pytest.mark.parametrize(
    ("provider", "active", "code", "message"),
    [
        (["google"], True, 400,
         "This account uses social sign-in. Please sign in with Google or Facebook."),
        (["local"], False, 403, "User account is inactive"),
    ],
)
async def test_accounts_without_password_reset_access_get_guidance(
    async_client, db_session, test_user, mail, provider, active, code, message
):
    test_user.provider = provider
    test_user.is_active = active
    await db_session.commit()
    response = await async_client.post(
        f"{BASE}/forgot-password", json={"email": test_user.email}
    )
    assert response.status_code == code
    assert response.json()["error"]["message"] == message
    mail.assert_not_awaited()


async def test_smtp_failure_does_not_claim_email_was_sent(async_client, test_user, mail):
    mail.return_value = False
    response = await async_client.post(
        f"{BASE}/forgot-password", json={"email": test_user.email}
    )
    assert response.status_code == 503
    assert response.json()["error"]["message"] == "Unable to send reset email. Please try again later."
    mail.assert_awaited_once()


async def test_reset_mail_is_spaced_per_recipient_whoever_that_is(async_client, test_user, mail):
    async def ask(email):
        return await async_client.post(f"{BASE}/forgot-password", json={"email": email})

    assert (await ask(test_user.email)).status_code == 200
    again = await ask(test_user.email.upper())
    assert again.status_code == 429
    assert again.headers["retry-after"] == "60"
    mail.assert_awaited_once()

    # An address without an account is spaced the same way, with the same words.
    assert (await ask("absent@example.com")).status_code == 404
    absent = await ask("absent@example.com")
    assert absent.status_code == 429
    assert absent.json()["error"]["message"] == again.json()["error"]["message"]


async def test_browser_verification_changes_account_without_creating_session(
    async_client, db_session, test_user, mail
):
    test_user.is_verified = False
    await db_session.commit()
    token = auth._email_verification_token(test_user)
    response = await async_client.post(
        f"{BASE}/verify-email", json={"token": token, "issue_session": False}
    )
    assert response.status_code == 200
    assert response.json()["verified"] is True
    assert response.json()["access_token"] is None
    assert response.json()["refresh_token"] is None
    await db_session.refresh(test_user)
    assert test_user.is_verified is True
    assert (await db_session.scalar(select(func.count()).select_from(RefreshToken))) == 0

    # A later click, including by an old client requesting a session, cannot sign in.
    repeated = await async_client.post(f"{BASE}/verify-email", json={"token": token})
    assert repeated.status_code == 200
    assert repeated.json()["message"] == "Email already verified"
    assert repeated.json()["refresh_token"] is None
    EmailService.send_welcome_email.assert_awaited_once()


async def test_emailed_reset_link_works_once_and_new_password_logs_in(
    async_client, db_session, test_user, mail
):
    requested = await async_client.post(
        f"{BASE}/forgot-password", json={"email": test_user.email.upper()}
    )
    assert requested.status_code == 200
    assert requested.json()["message"] == "Password reset instructions have been sent."
    token = mail.call_args.kwargs["reset_token"]
    new_password = "New-password-42!"
    first = await async_client.post(
        f"{BASE}/reset-password", json={"token": token, "new_password": new_password}
    )
    assert first.status_code == 200
    reused = await async_client.post(
        f"{BASE}/reset-password", json={"token": token, "new_password": "Another-password-42!"}
    )
    assert reused.status_code == 400
    assert reused.json()["error"]["message"] == "Invalid or expired reset token"
    login = await async_client.post(
        f"{BASE}/login", json={"email": test_user.email, "password": new_password}
    )
    assert login.status_code == 200
    EmailService.send_password_changed_email.assert_awaited_once()


async def test_simultaneous_reset_submissions_consume_token_only_once(
    db_engine, db_session, test_user, mail
):
    token = create_verification_token({
        "sub": str(test_user.id), "purpose": "password_reset",
        "email": test_user.email,
        "pfp": password_fingerprint(test_user.hashed_password),
    })
    sessions = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)

    async def submit(password):
        async with sessions() as session:
            try:
                await auth.reset_password(
                    ResetPasswordRequest(token=token, new_password=password),
                    BackgroundTasks(), session,
                )
                return 200, password
            except HTTPException as exc:
                return exc.status_code, password

    outcomes = await asyncio.gather(submit("Concurrent-password-1!"), submit("Concurrent-password-2!"))
    assert sorted(code for code, _ in outcomes) == [200, 400]
    winning_password = next(password for code, password in outcomes if code == 200)
    await db_session.refresh(test_user)
    assert bcrypt.checkpw(winning_password.encode(), test_user.hashed_password.encode())


@pytest.mark.parametrize("route,purpose", [("reset-password", "password_reset"), ("verify-email", "email_verify")])
async def test_signed_link_with_invalid_subject_returns_client_error(async_client, route, purpose):
    token = create_verification_token({"sub": "not-a-uuid", "purpose": purpose})
    payload = {"token": token}
    if route == "reset-password":
        payload["new_password"] = "Valid-password-42!"
    response = await async_client.post(f"{BASE}/{route}", json=payload)
    assert response.status_code == 400


async def test_reset_email_does_not_log_credentials_without_smtp(monkeypatch, caplog):
    monkeypatch.setattr(settings, "SMTP_HOST", None)
    secret = "private-reset-token-that-must-not-be-logged"
    with caplog.at_level(logging.WARNING):
        sent = await EmailService.send_password_reset_email(
            to_email="learner@gmail.com", reset_token=secret, display_name="Learner"
        )
    assert not sent
    assert "not sent (skipped_not_configured)" in caplog.text
    assert secret not in caplog.text
    assert "learner@gmail.com" not in caplog.text


@pytest.mark.parametrize("kind", ["reset", "verification"])
async def test_generated_email_link_opens_https_browser_page(monkeypatch, kind):
    captured = AsyncMock(return_value=True)
    monkeypatch.setattr(EmailService, "_send_templated", captured)
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.test")
    monkeypatch.setattr(settings, "PASSWORD_RESET_URL_BASE", "https://www.lexilingo.me/#/reset-password")
    monkeypatch.setattr(settings, "EMAIL_VERIFICATION_URL_BASE", "https://www.lexilingo.me/#/verify-email")
    monkeypatch.setattr(settings, "PASSWORD_RESET_URL_BASE_PRODUCTION", None)
    monkeypatch.setattr(settings, "EMAIL_VERIFICATION_URL_BASE_PRODUCTION", None)
    token = "url-safe-token"
    if kind == "reset":
        await EmailService.send_password_reset_email(to_email="learner@gmail.com", reset_token=token, display_name="Learner")
        link = captured.call_args.kwargs["ctx"]["reset_link"]
        expected_path = "/reset-password"
    else:
        await EmailService.send_verification_email(to_email="learner@gmail.com", token=token)
        link = captured.call_args.kwargs["ctx"]["verify_link"]
        expected_path = "/verify-email"
    parsed = urlsplit(link)
    route = urlsplit(parsed.fragment)
    assert parsed.scheme == "https"
    assert parsed.netloc == "www.lexilingo.me"
    assert route.path == expected_path
    assert parse_qs(route.query)["token"] == [token]


async def test_verification_link_lives_seven_days(test_user):
    from datetime import timedelta

    assert settings.EMAIL_VERIFICATION_TTL_DAYS == 7

    import jwt as pyjwt

    token = auth._email_verification_token(test_user)
    payload = pyjwt.decode(
        token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM], options={"verify_exp": False}
    )
    assert payload["exp"] - payload["iat"] == int(timedelta(days=settings.EMAIL_VERIFICATION_TTL_DAYS).total_seconds())


async def test_verification_mail_states_seven_days(monkeypatch):
    sent = {}

    async def capture(cls, **kwargs):
        sent.update(kwargs)
        return True

    monkeypatch.setattr(EmailService, "_send_templated", classmethod(capture))
    await EmailService.send_verification_email("a@example.com", "tok", "Ann", "en")
    assert sent["ctx"]["expiry_days"] == 7
