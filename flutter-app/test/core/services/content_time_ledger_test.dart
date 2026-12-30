import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/error/exceptions.dart';
import 'package:lexilingo_app/core/network/response_models.dart';
import 'package:lexilingo_app/core/services/content_time_ledger.dart';
import 'package:lexilingo_app/core/services/content_time_tracker.dart';
import 'package:lexilingo_app/core/services/user_scope_service.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  late List<String> sent;
  late Set<String> paid;
  Object? failure;
  late DateTime now;

  ContentTimeLedger ledger() => ContentTimeLedger(
    now: () => now,
    send: ({required source, required sourceId, required sourceDetail}) async {
      sent.add(sourceId);
      final error = failure;
      if (error != null) throw error;
      if (!paid.add(sourceId)) throw _refused(ErrorCodes.conflict);
    },
  );

  Future<void> chunk(ContentTimeLedger l, [String prefix = 'read:b']) =>
      l.completed(source: 'book', prefix: prefix, detail: 'reading_time');

  setUp(() async {
    SharedPreferences.setMockInitialValues({});
    await UserScopeService.setActiveUserId('ann');
    sent = [];
    paid = {};
    failure = null;
    now = DateTime(2026, 5, 1, 9);
  });

  test('a long-read book costs few requests on a new device', () async {
    paid.addAll([for (var i = 0; i < 30; i++) 'read:b:$i']);

    await chunk(ledger());

    expect(sent.length, lessThanOrEqualTo(ContentTimeLedger.maxProbes));
    expect(paid, hasLength(31));
  });

  test('the search is bounded, and the next delivery carries on', () async {
    paid.addAll([for (var i = 0; i < 80; i++) 'read:b:$i']);

    final first = ledger();
    await chunk(first);
    expect(sent, hasLength(ContentTimeLedger.maxProbes));
    expect(paid, hasLength(80));
    first.reset();

    final second = ledger();
    await second.resume();
    expect(paid, hasLength(81), reason: 'the chunk was kept');
    second.reset();
  });

  test('a network failure keeps the chunk for the next visit', () async {
    failure = const ServerException('No network connection');
    final first = ledger();
    await chunk(first);
    first.reset();

    failure = null;
    await ledger().resume();

    expect(paid, {'read:b:0'});
  });

  testWidgets('a kept chunk is retried without another visit', (tester) async {
    failure = const RateLimitedException('status 429');
    unawaited(chunk(ledger()));
    await tester.pump();
    expect(sent, hasLength(1));
    expect(paid, isEmpty);

    failure = null;
    await tester.pump(ContentTimeLedger.retryAfter);

    expect(paid, {'read:b:0'});
  });

  test('a permanent refusal drops the chunk', () async {
    failure = _refused(ErrorCodes.validationError);
    await chunk(ledger());
    failure = null;
    await ledger().resume();

    expect(sent, hasLength(1));
    expect(paid, isEmpty);
  });

  test('a chunk unpaid for more than a day is dropped', () async {
    failure = const RateLimitedException('status 429');
    final l = ledger();
    await chunk(l);
    failure = null;
    now = now.add(const Duration(hours: 25));
    await l.resume();

    expect(paid, isEmpty);
    l.reset();
  });

  test(
    'another learner starts at zero and sends nobody else\'s time',
    () async {
      final l = ledger();
      await chunk(l);
      failure = const RateLimitedException('status 429');
      await chunk(l);
      l.reset();
      failure = null;
      paid.clear();

      await UserScopeService.setActiveUserId('bob');
      await l.resume();
      expect(paid, isEmpty);
      await chunk(l);
      expect(paid, {'read:b:0'});
    },
  );

  test('a tracker left open across a sign-out credits nothing', () async {
    final l = ledger();
    final tracker = ContentTimeTracker(
      source: 'book',
      sourceIdPrefix: 'read:b',
      sourceDetail: 'reading_time',
      ledger: l,
    );
    tracker.add(const Duration(minutes: 4));
    l.reset();
    tracker.add(const Duration(minutes: 4));
    await l.resume();

    expect(sent, isEmpty);
    tracker.stop();
  });
}

ApiErrorException _refused(String code) => ApiErrorException(
  ErrorResponseEnvelope.fromJson({
    'error': {'code': code, 'message': 'no'},
    'meta': {'request_id': 'r', 'timestamp': '2026-01-01T00:00:00Z'},
  }),
);
