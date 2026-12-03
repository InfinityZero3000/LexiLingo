@TestOn('browser')
library;

import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/navigation/clear_email_link_token.dart';
import 'package:web/web.dart' as web;

void main() {
  late String originalUrl;

  setUp(() => originalUrl = web.window.location.href);
  tearDown(() => web.window.history.replaceState(null, '', originalUrl));

  test(
    'removes the email token from query and fragment, preserving other parameters',
    () {
      final origin = web.window.location.origin;
      web.window.history.replaceState(
        null,
        '',
        '$origin/?token=query-secret&lang=vi#/reset-password?token=fragment-secret&source=email',
      );

      clearEmailLinkToken();

      final current = Uri.parse(web.window.location.href);
      final route = Uri.parse(current.fragment);
      expect(current.queryParameters, {'lang': 'vi'});
      expect(route.path, '/reset-password');
      expect(route.queryParameters, {'source': 'email'});
      expect(current.toString(), isNot(contains('secret')));
    },
  );

  test('cleans a verification token and leaves a usable completion URL', () {
    final origin = web.window.location.origin;
    web.window.history.replaceState(
      null,
      '',
      '$origin/#/verify-email?token=verification-secret',
    );

    clearEmailLinkToken();
    clearEmailLinkToken(); // A second cleanup must remain harmless.

    expect(web.window.location.hash, '#/verify-email');
    expect(web.window.location.search, isEmpty);
  });
}
