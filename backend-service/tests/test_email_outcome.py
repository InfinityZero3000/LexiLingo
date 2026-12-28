"""A broken line after the message was handed over is not a refusal."""

import smtplib

import pytest

from app.core.config import settings
from app.services.email_service import EmailService, SendStatus


@pytest.mark.parametrize(
    ("login", "send", "status"),
    [
        (None, None, SendStatus.SENT),
        (TimeoutError("slow"), None, SendStatus.FAILED),
        (None, TimeoutError("slow"), SendStatus.UNKNOWN),
        (None, smtplib.SMTPServerDisconnected("gone"), SendStatus.UNKNOWN),
        (None, smtplib.SMTPRecipientsRefused({}), SendStatus.FAILED),
        (None, smtplib.SMTPDataError(554, b"no"), SendStatus.FAILED),
        (None, smtplib.SMTPNotSupportedError("utf8"), SendStatus.FAILED),
        (None, "quit", SendStatus.SENT),
    ],
)
async def test_outcome_follows_where_the_connection_broke(monkeypatch, login, send, status):
    class Server:
        def __init__(self, *_a, **_k): ...
        def __enter__(self): return self

        def __exit__(self, *_a):
            if send == "quit":
                raise smtplib.SMTPResponseException(421, b"bye")
            return False

        def starttls(self): ...

        def login(self, *_a):
            if login:
                raise login

        def send_message(self, _message):
            if isinstance(send, Exception):
                raise send

    monkeypatch.setattr(smtplib, "SMTP", Server)
    monkeypatch.setattr(smtplib, "SMTP_SSL", Server)
    for name in ("SMTP_HOST", "SMTP_USERNAME", "SMTP_PASSWORD"):
        monkeypatch.setattr(settings, name, "x")
    outcome = await EmailService._send_templated(
        to_email="a@gmail.com", template="password_reset_email",
        ctx={"display_name": "A", "reset_link": "https://x", "expiry_minutes": 60},
    )
    assert outcome.status is status
