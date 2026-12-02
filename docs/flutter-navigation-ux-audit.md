# Flutter navigation and reading responsiveness

Scope: shared route transitions, retained Home tabs, return-to-Home refresh,
deferred feature loading, book entry/processing and news reading. The reported
pause occurred in a debug/local build. A screenshot alone does not establish
whether frames were dropped or an animation was simply taking too long.

## Changes

- Web routes use a stationary fade: 180 ms entering, 140 ms leaving. Both themes
  apply it to named and imperative Material routes on every browser host platform.
  Native builds retain their platform navigation and back gestures. Reduced-motion
  users see the destination without fading or sliding.
- Bottom tabs switch immediately instead of fading/sliding the entire retained
  stack for 380 ms. Each retained tab has a repaint boundary; hidden tickers stay
  disabled and tab state remains mounted.
- Returning to Home retries dirty/failed progress synchronization, rather than
  invalidating all learner caches after every read-only visit. Confirmed writes
  still initiate synchronization through the existing mutation coordinator.
- Speculative deferred feature downloads start at scheduler idle priority, with
  session checks before each load. Opening a page still loads its code directly;
  speculative prefetch never gates navigation.
- Book taps navigate before waiting for saved reading position/bookmarks.
  The destination owns preparation, loading, retry and Back behavior.
  Shelf refresh waits until the return transition has finished. Reader loading
  and errors are independent of background catalog requests.
- Book pagination scans only the accepted boundary window instead of the entire
  remaining text for every page. It yields to the event loop every 32 pages and
  rejects stale results after switching books or accounts.
- News scrolling updates a separate progress notifier. The article's paragraphs
  and interactive word spans are retained until actual content/UI state changes;
  quiz eligibility still updates at the existing threshold.

## Evidence and limits

The installed Flutter SDK defines Cupertino transitions as 500 ms, including
macOS/iOS browser platform selection. Deterministic widget tests compare that
default with the new web durations and check stationary destination geometry,
Back/results, native transitions and reduced motion. This measures animation
completion against a test clock, not real browser FPS.

Navigation verification passed 31 VM tests and 17 tests in installed Chrome;
the latest deferred-prefetch suite also passed its four tests, including logout
while an idle task is queued. The browser test harness now avoids reading
`Platform.environment` on web while retaining native locale-audit support.

The reading/opening regression batch passed 86 tests, followed by a 24-test
rerun against the final text-loading/error isolation changes. Coverage includes
pagination boundaries and event-loop yields, stale book/account state, immediate
Home/library entry, retry/Back, catalog failures during reading, reading position,
quiz eligibility and news progress without rebuilding the article on each tick.
Full-project analysis found existing lint/package/generated-mock warnings. The
new navigation, pagination, preparation code and associated regression tests
pass focused analysis without issues.

A standalone Dart VM benchmark used a synthetic 2,000,000-character book without
paragraph separators, a 20 KB warmup and three samples. The original unbounded
pagination scan took a median 7,793,738 microseconds; the bounded scan took 11,187
microseconds. Every sample retained the same 2,000,000-character checksum. This
isolates the pathological scan; it excludes network/storage, formatting, event
loop yields and rendering. It is not a claim about total book loading time or
typical books that contain frequent paragraph separators.

Reproduce the algorithm benchmark from `flutter-app/` with
`dart run tool/benchmark_book_pagination.dart`. Reproduce deterministic route
timing with `flutter test --no-pub test/core/navigation/app_page_transitions_test.dart`.

## Runtime verification

Repeat Home → Word of the Day → Back, tab switches, Home/library → book → Back,
and long-article scrolling in the target browser. Use a profile/release build
for frame-performance conclusions; debug adds compilation and diagnostics work.
Record cold and warm navigation separately and inspect frame timing/CPU work
rather than inferring a stall from a partially completed transition.

Large blurred artwork and eager first-time article layout remain candidates for
device profiling. They were identified statically, not measured as the cause of
the reported pause, so their appearance and content were preserved.
