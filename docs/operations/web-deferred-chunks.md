# Web deferred chunks and the "No internet" report

2026-12-03: "Take a test" showed "Network error" with wifi on. `/placement-test` was a `deferred as`
import; on web a failed `loadLibrary()` (a `main.dart.js_N.part.js` that is gone or no longer matches the
running `main.dart.js` after a deploy) was caught by a bare `catch (_)` and always rendered as a network error.

What now holds it:

- `/placement-test` and `/level-exam` are ordinary imports. Nothing on the sign-up path may depend on a lazy chunk.
- `DeferredPage` logs the real exception (type and first 200 chars), retries once by itself, then on web says
  the app was updated and offers Reload (`errors.appUpdatedReload`); off web it keeps the network message.
  `classifyDeferredFailure` is the one place that decides which.
- Reload on web must also drop the stale service worker (branch `fix/home-card-stale-chunks`, `reload_app_web.dart`).

Deploy findings (repo files only, nothing changed):

- `flutter-app/package.json` `deploy:prod` builds once and ships `build/web` with `vercel deploy --prebuilt`,
  so every `*.part.js` of a release goes up together; an old tab is the only thing that can ask for a missing one.
- `flutter-app/vercel.json` serves `/(.*)` with `Cache-Control: no-cache` (revalidate every time), and the SPA
  rewrite excludes `.js`, so a missing chunk is a 404, never `index.html` served as JavaScript. Only the
  fingerprinted fonts are `immutable`. Chunk names are not content-hashed, which is why a tab opened before
  a deploy cannot recover without a reload.
