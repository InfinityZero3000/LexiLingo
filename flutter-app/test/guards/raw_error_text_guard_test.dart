import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/error/user_error_text.dart';

// Raw exception text reached the production profile page ("Failed to get user stats:
// ApiErrorException(code: RATE_LIMITED ...)"). A provider that keeps an error for the UI
// must pass it through userErrorText.
final _rawIntoErrorField = RegExp(
  r'[eE]rror(Message)?\w*\s*=\s*(UiText\.raw\()?\s*'
  r'(failure\.message|e\.toString\(\)|error\.toString\(\)|e\.message)',
);

// youtube_explore_screen maps the raw text itself (_localizedApiError) and always ends in a friendly fallback.
const _allowedRaw = [
  'lib/features/youtube/presentation/providers/youtube_provider.dart',
];

void main() {
  test('no feature provider stores raw exception text for display', () {
    final offenders = <String>[];
    for (final file
        in Directory('lib/features')
            .listSync(recursive: true)
            .whereType<File>()
            .where((f) => f.path.endsWith('.dart'))) {
      if (file.path.contains('/admin/') || _allowedRaw.contains(file.path))
        continue;
      final lines = file.readAsLinesSync();
      for (var i = 0; i < lines.length; i++) {
        if (_rawIntoErrorField.hasMatch(lines[i])) {
          offenders.add('${file.path}:${i + 1}: ${lines[i].trim()}');
        }
      }
    }
    expect(offenders, isEmpty, reason: offenders.join('\n'));
  });

  test('a rate-limited API error never reaches the learner as raw text', () {
    const raw =
        'Failed to get user stats: ApiErrorException(code: RATE_LIMITED, '
        'message: Too many requests. Please try again later., requestId: 690c)';
    final shown = userErrorText(raw);
    expect(shown, isNot(contains('ApiErrorException')));
    expect(shown, isNot(contains('requestId')));
    expect(shown, 'errors.rateLimited');
  });
}
