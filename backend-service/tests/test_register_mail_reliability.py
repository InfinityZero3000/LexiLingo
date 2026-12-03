"""Registration must not block on SMTP, must say whether a mail was attempted, and a
failed send must leave a trace instead of vanishing."""

import logging
import smtplib
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import pytest

from app.core.config import settings
from app.services.email_service import EmailService, SendStatus

BASE = "/api/v1/auth"
BODY = {"email": "newbie@gmail.com", "username": "newbie", "password": "SecurePass123!"}


@pytest.fixture
def smtp_on(monkeypatch):
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.test.invalid")
    monkeypatch.setattr(settings, "SMTP_USERNAME", "mailer")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "hunter2-secret")


@pytest.fixture
def smtp_off(monkeypatch):
    monkeypatch.setattr(settings, "SMTP_HOST", "")


async def test_register_queues_mail_as_a_background_task(async_client, smtp_on):
    with patch.object(
        EmailService, "send_verification_email", autospec=True
    ) as sent, patch("app.routes.auth.BackgroundTasks.add_task", autospec=True) as add_task:
        response = await async_client.post(f"{BASE}/register", json=BODY)

    assert response.status_code == 201
    assert response.json()["verification_email_queued"] is True
    sent.assert_not_called()
    assert add_task.call_args.args[1] is sent
    assert add_task.call_args.args[2] == BODY["email"]


async def test_smtp_failure_is_logged_and_register_still_succeeds(async_client, smtp_on, caplog):
    boom = smtplib.SMTPAuthenticationError(535, b"5.7.8 Username and Password not accepted")
    with caplog.at_level(logging.ERROR, logger="app.services.email_service"), patch.object(
        EmailService, "_send_message_blocking", autospec=True, side_effect=boom
    ):
        response = await async_client.post(f"{BASE}/register", json=BODY)

    assert response.status_code == 201
    assert response.json()["verification_email_queued"] is True
    failure = [r for r in caplog.records if "Failed to send verification_email" in r.getMessage()]
    assert failure and "SMTPAuthenticationError" in failure[0].getMessage()
    assert "hunter2-secret" not in caplog.text


async def test_register_without_smtp_reports_nothing_queued(async_client, smtp_off, caplog):
    with caplog.at_level(logging.WARNING, logger="app.routes.auth"), patch.object(
        EmailService, "_send_message_blocking", autospec=True
    ) as send:
        response = await async_client.post(f"{BASE}/register", json=BODY)

    assert response.status_code == 201
    assert response.json()["verification_email_queued"] is False
    send.assert_not_called()
    assert "skipped_not_configured" in caplog.text


async def test_register_to_an_undeliverable_address_reports_nothing_queued(async_client, smtp_on):
    response = await async_client.post(
        f"{BASE}/register", json={**BODY, "email": "someone@example.com", "username": "someone"}
    )
    assert response.status_code == 201
    assert response.json()["verification_email_queued"] is False


async def test_duplicate_email_and_username_are_409_with_codes(async_client, smtp_on):
    with patch.object(EmailService, "send_verification_email", autospec=True):
        assert (await async_client.post(f"{BASE}/register", json=BODY)).status_code == 201
        same_email = await async_client.post(f"{BASE}/register", json={**BODY, "username": "other"})
        same_name = await async_client.post(f"{BASE}/register", json={**BODY, "email": "other@gmail.com"})

    assert same_email.status_code == 409
    assert same_email.json()["error"]["code"] == "AUTH_EMAIL_TAKEN"
    assert same_name.status_code == 409
    assert same_name.json()["error"]["code"] == "AUTH_USERNAME_TAKEN"


async def test_mailed_link_verifies_once_and_queues_the_welcome_after(async_client, smtp_on):
    sent_messages = []

    with patch.object(
        EmailService, "_send_message_blocking", autospec=True, side_effect=sent_messages.append
    ):
        assert (await async_client.post(f"{BASE}/register", json=BODY)).status_code == 201
        assert len(sent_messages) == 1, "welcome must wait for verification"

        text = sent_messages[0].get_body(("plain",)).get_content()
        link = next(w for w in text.split() if w.startswith("http") and "token=" in w)
        parts = urlsplit(link)
        assert parts.fragment.startswith("/verify-email"), link
        token = parse_qs(urlsplit(parts.fragment).query)["token"][0]

        verified = await async_client.post(f"{BASE}/verify-email", json={"token": token})
        assert verified.status_code == 200
        assert verified.json()["message"] == "Email verified successfully"
        assert len(sent_messages) == 2
        assert sent_messages[1]["To"] == BODY["email"]

        again = await async_client.post(f"{BASE}/verify-email", json={"token": token})
        assert again.status_code == 200
        assert again.json()["message"] == "Email already verified"
        assert len(sent_messages) == 2


async def test_precheck_names_the_missing_setting(monkeypatch):
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.test.invalid")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "")
    outcome = EmailService.precheck("a@gmail.com", credentials=True)
    assert outcome.status is SendStatus.SKIPPED_NOT_CONFIGURED
    assert "SMTP_PASSWORD" in outcome.reason and not outcome
