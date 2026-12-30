import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/network/repeatable_posts.dart';

/// Learner POSTs that must be sent once, and what a second one would do.
const _sentOnce = <String, String>{
  '/auth/register': 'answers "already registered"',
  '/auth/verify-email': 'the link is spent by the first call',
  '/auth/change-unverified-email': 'mails twice',
  '/auth/facebook/link': 'the proof is spent by the first call',
  '/auth/resend-verification': 'mails twice',
  '/auth/resend-verification/me': 'mails twice',
  '/auth/forgot-password': 'mails twice',
  '/auth/reset-password': 'the link is spent by the first call',
  '/auth/change-password': 'the old password is wrong by then',
  '/referral/claim/x': 'answers 409 once claimed',
  '/challenges/daily/x/claim': 'answers 400 once claimed',
  '/challenges/daily/bonus/claim': 'answers 400 once claimed',
  '/progress/streak/claim-daily-reward': 'answers 400 once claimed',
  '/progress/streak/freeze': 'answers 400 once done',
  '/progress/streak/restore': 'answers 400 once done',
  '/proficiency/record-exercises': 'counts the activity twice',
  '/proficiency/placement-test/submit': 'adds a second assessment',
  '/proficiency/level-exam/x/submit': 'answers 409 once submitted',
  '/learning-eval/consent': 'not verified',
  '/learning-eval/withdraw': 'not verified',
  '/learning-eval/attempts/x/submit': 'not verified',
  '/learning-eval/practice/answer': 'not verified',
  '/xp/award':
      'answers 409, which its callers read as "this id was already paid"; '
      'they retry it themselves',
  '/gamification/shop/purchase': 'charges twice',
  '/gamification/users/x/follow': 'answers "already following"',
  '/gamification/users/x/unfollow': 'answers "not following"',
  '/vocabulary/decks': 'creates a second deck',
  '/lexi/chat': 'a second paid reply',
  '/lexi/visualize': 'a second paid call',
  '/lexi/suggest-replies': 'a second paid call',
  '/lexi/sessions': 'an extra empty chat',
  '/lexi/sessions/x/delete': 'answers 404 once deleted',
  '/topics/topic-sessions': 'an extra session and a second charge',
};

final _post = RegExp(
  r"\.(?:post|postForUser|postEnvelope(?:<.*?>+)?)\(\s*'([^']+)'",
);

String _normalise(String literal) => literal
    .replaceAll(r'$_base', '/learning-eval')
    .replaceAll(RegExp(r'\$\{[^}]*\}|\$\w+'), 'x')
    .split('?')
    .first;

void main() {
  test('every learner POST is known to be repeatable or sent once', () {
    final found = <String>{};
    for (final file in Directory('lib').listSync(recursive: true)) {
      if (file is! File || !file.path.endsWith('.dart')) continue;
      // Admin tools never retry a write.
      if (file.path.contains('lib/features/admin/')) continue;
      for (final match in _post.allMatches(file.readAsStringSync())) {
        found.add(_normalise(match.group(1)!));
      }
    }
    expect(found.length, greaterThan(40), reason: 'the scan found too little');

    final unknown = found
        .where((path) => path != '/learning-eval/x/start')
        .where(
          (path) => !isRepeatablePost(path) && !_sentOnce.containsKey(path),
        )
        .toList();
    expect(
      unknown,
      isEmpty,
      reason:
          'Read the server handler, then add each path to '
          'lib/core/network/repeatable_posts.dart or to _sentOnce here.',
    );
  });

  test('a path is never both', () {
    expect(_sentOnce.keys.where(isRepeatablePost), isEmpty);
  });
}
