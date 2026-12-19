# Learning motion rollout

Integration branch `codex/learning-motion` targets `dev`. Keep the umbrella PR in draft until both tracks pass review. Independent of game and shop PR #1089. Start with native feedback so neither track waits for art.

## Track A • Course and Learning

- [x] A1 Code slice. Drive the detailed course ring, bar and both percentages from one fraction. Animate lesson progress on exercise change. Reset identity when switching course or attempt. Widget checks pending CI.
- [ ] A2 Course list and roadmap. After a confirmed enrollment, highlight the starting node once. Compare refreshed lesson IDs and completion states on return. Animate only the newly completed check, connecting segment and newly unlocked node. Keep scroll position unless the destination is offscreen. No replay on retry or cached entry.
- [ ] A3 Exercise feedback. Use the existing answered transition next to sound playback. Show a check or gentle nudge, keep Next enabled. Test incorrect answers, retry, heart loss and no double feedback. Combo at 5 and 10 is visual only.
- [ ] A4 Completion. Extend the existing celebration stage after successful persistence. Prefer course, then unit, perfect, lesson. Fall back to lesson when milestone data is missing. Deduplicate by attempt. Coordinate with streak and achievement overlays. No new XP grants.
- [ ] A5 Produce and verify the vector assets listed in the contract. Deliver B assets first. Check alpha endpoints, frame rate, bounds and playback on device before wiring.

## Track B • Vocabulary and daily practice

- [ ] B1 Start in Today Plan and Mistake Notebook. Animate changed counts, task checks and progress. Preserve filters and scroll. Collapse a reviewed row only under the unreviewed filter. Test reopen, failures and last row.
- [ ] B2 Quick save. Confirm repository success before feedback. Distinguish new, duplicate, rescheduled, partial deck failure and error. Use one notification. Verify Chat, News, Podcast and Learning hosts after closing the sheet.
- [ ] B3 Review. Keep existing flashcard gesture and completion stage. Indicate mastery only on a confirmed state transition. Test rapid ratings and navigation away.
- [ ] B4 Home and Profile. Audit existing counters first. Fix redundant replay only where reproducible. Record evidence in the child PR.

## Integration gates

Run flutter analyze and focused widget tests from flutter-app, then the full suite on integration. Exercise narrow portrait, landscape, text scale 2, dark theme, reduced motion and repeated back navigation. Profile a real device at 60 Hz, record UI and raster p95 and missed frames before and after. Check that controllers retire after route removal. Report unrun checks explicitly. No automatic merge. Revert a failing slice independently without changing persisted learning data.
