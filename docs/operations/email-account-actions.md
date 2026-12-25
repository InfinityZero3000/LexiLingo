# Email account actions

The mobile app requests email actions; the email opens Flutter web. Browser verification sends `issue_session: false`, confirms the address and displays “You can close this page.” The app refreshes an unverified account when it resumes. Password reset asks for a new password on the web, replaces the form with the completion message, and requires login in the app with the new password.

Reset tokens expire after one hour and become unusable when the password changes. Row locking prevents two concurrent resets from consuming the same token. Verification expires after 24 hours; repeated verification is an idempotent confirmation and creates no new session. Existing native clients retain the legacy first-verification session response.

Unknown reset accounts return 404; social-only accounts receive sign-in guidance. Reset requests report success only after the mail service accepts delivery. This does not guarantee inbox delivery. The existing rate limit remains in place; reporting unknown accounts intentionally discloses whether an email is registered.

## Deployment

Deploy both backend and Flutter web. Update existing environment overrides, including dashboard-managed values:

```dotenv
PASSWORD_RESET_URL_BASE_PRODUCTION=https://www.lexilingo.me/#/reset-password
EMAIL_VERIFICATION_URL_BASE_PRODUCTION=https://www.lexilingo.me/#/verify-email
```

If the deployment sets `PASSWORD_RESET_URL_BASE` or `EMAIL_VERIFICATION_URL_BASE` instead, use the same respective HTTPS values. Keep `www` as the final host (the apex redirects to it). The native apps associate both `www.lexilingo.me` and `lexilingo.me`, but only the paths in the AASA list (`/referral/*`, `/course/*`, …; the Android intent filter claims the same list); account actions are hash routes on `/`, which neither app claims, so they open in the browser. Hash routes keep tokens out of HTTP request paths. The pages remove tokens from browser history after capture and disable referrer transmission; hosting and API responses prevent caching of account actions.

After deployment, use a real test inbox to verify registration, reopening a verification link, password reset, reset replay rejection, unknown email, and return to the installed app. Confirm that a fresh mail link opens the browser on Android and iOS. Browser tabs opened by an email client cannot reliably close themselves; the completion message instructs users to close the page.

## Registration mail and diagnosing "no email arrived"

`POST /auth/register` queues the verification mail as a background task and returns 201 at once. The response carries `verification_email_queued`: `false` means no mail was attempted (SMTP settings missing, or an address that cannot receive mail such as `example.com`), and the reason is logged at WARNING (`skipped_not_configured` / `skipped_undeliverable`). An SMTP failure after queueing is logged at ERROR as `Failed to send verification_email (<ExceptionType>: <server message>)`; tokens and passwords are never logged. The welcome mail is sent only after the address is verified. Duplicate registration is a 409 with `AUTH_EMAIL_TAKEN` or `AUTH_USERNAME_TAKEN`.

Send a real test mail with the app's own settings:

```bash
cd backend-service && venv/bin/python3 scripts/send_test_email.py --to you@gmail.com
```

It lists which settings are missing, SMTP login errors, the link bases, and a From-address hint. Inside the container: `docker exec lexilingo-backend-service python scripts/send_test_email.py --to you@gmail.com`.

Checklist when SMTP accepts the mail but it does not arrive:

- `EMAIL_FROM` is on `lexilingo.me`, and the provider (Resend, SES, Mailgun) has that domain verified.
- DNS has SPF including the provider, a DKIM record from the provider, and a DMARC record (start with `p=none`, then tighten).
- Gmail SMTP needs an App Password (2-step verification on), not the account password, and rewrites From to the login account: mail "from" `lexilingo.me` sent through a personal Gmail fails DMARC. Use Gmail only for tests.

Production env to set by the operator (not committed): `SMTP_HOST`, `SMTP_PORT`, `SMTP_USE_SSL`/`SMTP_USE_TLS`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `EMAIL_FROM`, and the link bases must include the hash route:

```dotenv
EMAIL_VERIFICATION_URL_BASE_PRODUCTION=https://www.lexilingo.me/#/verify-email
PASSWORD_RESET_URL_BASE_PRODUCTION=https://www.lexilingo.me/#/reset-password
```

The existing `.env.production` still has the old bases without `#/`; edit it on the server, then recreate the backend container.
