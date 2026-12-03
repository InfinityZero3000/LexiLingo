import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/error/exceptions.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/core/error/user_error_text.dart';

void main() {
  // Without a loaded locale `tr()` returns the key, which is what we assert.
  test('transport errors never reach the learner as written', () {
    const gateway =
        'Request /api/v1/categories/x/courses failed with status 502';
    expect(userErrorText(const ServerFailure(gateway)), 'errors.serverRetry');
    expect(userErrorText(const ServerException(gateway)), 'errors.serverRetry');
    expect(userErrorText('ServerException: $gateway'), 'errors.serverRetry');
    expect(
      userErrorText(const ServerException('No network connection')),
      'errors.networkRetry',
    );
    expect(
      userErrorText(const ServerException('GET /x failed: TimeoutException')),
      'errors.timeoutRetry',
    );
    expect(userErrorText(StateError('bad')), 'errors.genericRetry');
  });

  test('a message written for people is kept', () {
    expect(
      userErrorText(const ServerFailure('Not enough gems')),
      'Not enough gems',
    );
  });
}
