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

If the deployment sets `PASSWORD_RESET_URL_BASE` or `EMAIL_VERIFICATION_URL_BASE` instead, use the same respective HTTPS values. Keep `www` as the final host: the native apps associate `lexilingo.me`, while `www.lexilingo.me` is used for browser actions. Hash routes keep tokens out of HTTP request paths. The pages remove tokens from browser history after capture and disable referrer transmission; hosting and API responses prevent caching of account actions.

After deployment, use a real test inbox to verify registration, reopening a verification link, password reset, reset replay rejection, unknown email, and return to the installed app. Confirm that a fresh mail link opens the browser on Android and iOS. Browser tabs opened by an email client cannot reliably close themselves; the completion message instructs users to close the page.
