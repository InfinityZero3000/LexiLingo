# Animation contract

Reuse lib/core/fx. LearningProgressMotion in core/widgets takes a stable scopeId, a normalized value and a builder. Convert percentages once. First paint, identity changes and reduced motion show the final value. FxProgress drives updates over 420 ms. Use FxCount for isolated counters and FxPop or FxNudge for short feedback. Keep touch and screen reader access. Never animate solely because a provider rebuilt.

Use stable event identities such as attempt plus exercise, day plus task or word plus save operation. Ignore stale results after account changes and route disposal. Avoid parallel full-screen celebrations. Use FxMilestoneScope where available. Respect FxPolicy.reduced and isLite. Show a static confirmation on reduced motion or load failure. Keep gameplay, scoring, API and inventory unchanged.

## Planned assets

Paths are relative to flutter-app/animation with .json suffix. These are reservations only. B must work without assets until A publishes them. Use native effects for the first pass. No new packages or network downloads at runtime.

| Consumer | Names | Playback |
|---|---|---|
| A | course-enrolled, lesson-complete, lesson-unlocked | 1.2 s, 1.2 s, 350 ms |
| A | unit-complete, course-complete, perfect-score | 1.6 s, 2.2 s, 1.4 s |
| A | answer-correct, heart-lost, combo-5, combo-10 | inline 200–350 ms |
| B | word-saved, word-mastered, deck-complete | 600 ms, 700 ms, 1.6 s |
| B | daily-goal-complete, mistakes-cleared | 1.6 s, 1.2 s |
| A | level-up-learning | 1.6 s |

Transparent vector shapes, saturated flat fills, dark outlines, no baked text, one shot. Localize labels in Flutter. Keep motion close to the changed control. Allow skipping long celebrations without triggering hidden actions.
