"""Send a real verification-style test mail and say why it did not arrive.

    cd backend-service
    venv/bin/python3 scripts/send_test_email.py --to you@gmail.com [--lang vi]

Reads the same settings as the app (env / .env), prints which are set without
showing secrets, and maps the SMTP outcome to a likely cause. The link in the
mail carries a throwaway token: it opens the verify page but cannot verify anyone.
"""

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.core.config import settings
from app.services.email_service import EmailService, SendStatus


def _domain(address: str | None) -> str:
    return (address or "").rpartition("@")[2].lower()


def describe_settings() -> list[str]:
    problems: list[str] = []
    print("Mail settings (values of secrets are never shown):")
    print(f"  SMTP_HOST      : {settings.SMTP_HOST or 'MISSING'}")
    print(f"  SMTP_PORT      : {settings.SMTP_PORT} (SSL={settings.SMTP_USE_SSL}, STARTTLS={settings.SMTP_USE_TLS})")
    print(f"  SMTP_USERNAME  : {'set' if settings.SMTP_USERNAME else 'MISSING'}")
    print(f"  SMTP_PASSWORD  : {'set' if settings.SMTP_PASSWORD else 'MISSING'}")
    print(f"  EMAIL_FROM     : {settings.EMAIL_FROM}")
    print(f"  verify link    : {settings.effective_email_verification_url_base}")
    print(f"  reset link     : {settings.effective_password_reset_url_base}")

    for name in ("SMTP_HOST", "SMTP_USERNAME", "SMTP_PASSWORD"):
        if not getattr(settings, name):
            problems.append(f"{name} is not set.")
    if settings.SMTP_USE_SSL and settings.SMTP_USE_TLS:
        problems.append("SMTP_USE_SSL and SMTP_USE_TLS are both true; SSL wins, so use port 465 and set TLS false.")
    if settings.SMTP_USE_SSL and settings.SMTP_PORT == 587:
        problems.append("SSL on port 587 will hang: use 465 with SSL, or 587 with STARTTLS.")
    for label, base in (
        ("verify", settings.effective_email_verification_url_base),
        ("reset", settings.effective_password_reset_url_base),
    ):
        if "#/" not in base:
            problems.append(f"The {label} link base has no '#/': the web app uses hash routes, so the link will 404.")
    if settings.SMTP_HOST and "gmail" in settings.SMTP_HOST and _domain(settings.EMAIL_FROM) != "gmail.com":
        problems.append(
            "Gmail SMTP rewrites a From address it does not own to the login account, and mail from "
            f"{_domain(settings.EMAIL_FROM)} then fails DMARC. Use a provider that signs for that domain "
            "(Resend, SES, Mailgun) or a Google Workspace alias."
        )
    return problems


def diagnose(reason: str | None) -> str:
    text = (reason or "").lower()
    if "535" in text or "authentication" in text or "username and password not accepted" in text:
        return "Login refused. Gmail needs an App Password (2-step verification on), not the account password."
    if "timed out" in text or "timeout" in text:
        return "Connection timed out: wrong port or SSL/TLS mode, or the host blocks outbound SMTP."
    if "name or service not known" in text or "nodename nor servname" in text or "gaierror" in text:
        return "SMTP_HOST does not resolve."
    if "refused" in text:
        return "Connection refused: check SMTP_HOST and SMTP_PORT."
    if "sender" in text or "from" in text or "550" in text or "553" in text:
        return "The server rejected the From address: EMAIL_FROM must be a verified sender/domain at the provider."
    return "Unclassified SMTP error; the reason above is what the server said."


async def main(to: str, lang: str | None) -> int:
    problems = describe_settings()
    print()
    skipped = EmailService.precheck(to, credentials=True)
    if skipped is not None:
        print(f"NOT SENT ({skipped.status.value}): {skipped.reason}")
        for line in problems:
            print(f"  - {line}")
        return 2

    outcome = await EmailService.send_verification_email(
        to_email=to, token="send-test-email-not-a-real-token", display_name="Test Learner", lang=lang
    )
    if outcome.status is SendStatus.SENT:
        print(f"SENT to {to}. The SMTP server accepted it; this does not prove inbox delivery.")
        print("If it does not arrive: check spam, then SPF/DKIM/DMARC for the EMAIL_FROM domain.")
        for line in problems:
            print(f"  - warning: {line}")
        return 0

    print(f"FAILED: {outcome.reason}")
    print(f"Likely cause: {diagnose(outcome.reason)}")
    for line in problems:
        print(f"  - {line}")
    return 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--to", required=True, help="inbox that should receive the test mail")
    parser.add_argument("--lang", default=None, help="mail language, e.g. vi or en")
    args = parser.parse_args()
    sys.exit(asyncio.run(main(args.to, args.lang)))
