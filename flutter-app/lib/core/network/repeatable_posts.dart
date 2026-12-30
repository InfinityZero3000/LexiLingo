/// POSTs that may be sent again after a lost response or a deploy's 502: the
/// server never pays, charges or adds a row twice for them, though a second
/// answer can say less (an award already counted answers 409). Everything else
/// is sent once: a resend could charge again, add a second row, or turn a
/// success into a refusal. Read the handler before adding a path here;
/// `test/guards/repeatable_posts_guard_test.dart` asks for each new one.
bool isRepeatablePost(String path) =>
    _repeatablePosts.any((pattern) => pattern.hasMatch(path));

final List<RegExp> _repeatablePosts = [
  // Sign-in proves the account again; an extra session expires by itself.
  RegExp(r'/auth/(login|google|apple|facebook|logout)$'),
  RegExp(r'/devices$'),
  RegExp(r'/entitlements/sync$'),
  // Deduplicated by a client id, a source id or a unique row.
  RegExp(r'/analytics/events$'),
  RegExp(r'/recommendations/feedback$'),
  RegExp(r'/ai-reports$'),
  RegExp(r'/mistakes$'),
  RegExp(r'/xp/award$'),
  RegExp(r'/gamification/inventory/game-use/[^/]+$'),
  RegExp(r'/vocabulary/collection(/quick-save)?$'),
  RegExp(r'/vocabulary/review/[^/]+$'),
  RegExp(r'/vocabulary/decks/[^/]+/items$'),
  // Resumes or returns what the first call made.
  RegExp(r'/courses/[^/]+/enroll$'),
  RegExp(r'/users/me/start-learning$'),
  RegExp(r'/learning/lessons/[^/]+/start$'),
  RegExp(r'/learning/attempts/[^/]+/(answer|hint|complete)$'),
  RegExp(r'/games/sessions/[^/]+/(attempt|resolve|hint|complete)$'),
  RegExp(r'/content-quiz/(answer|complete)$'),
  RegExp(r'/ielts/(tests/[^/]+/start|attempts/[^/]+/submit)$'),
  RegExp(r'/proficiency/level-exam/start$'),
  RegExp(r'/learning-eval/(pre|post)/start$'),
  RegExp(r'/gamification/level-rewards/[^/]+/claim$'),
  RegExp(r'/gamification/rewards/starter/seen$'),
  RegExp(r'/gamification/achievements/check$'),
  RegExp(r'/progress/streak/update$'),
  // Sets a value.
  RegExp(r'/gamification/inventory/avatar/equip$'),
  RegExp(r'/gamification/users/location$'),
  RegExp(r'/lexi/sessions/[^/]+/rename$'),
  RegExp(r'/topics/stories/warm$'),
];
