import 'dart:async';
import 'dart:convert';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/network/network_info.dart';
import 'package:lexilingo_app/core/services/database_helper.dart';
import 'package:lexilingo_app/core/services/progress_refresh_coordinator.dart';
import 'package:lexilingo_app/features/vocabulary/data/datasources/vocabulary_remote_datasource.dart';
import 'package:sqflite/sqflite.dart';

class _Online implements NetworkInfo {
  @override
  Future<bool> get isConnected async => true;
}

class _PendingNetwork implements NetworkInfo {
  final connected = Completer<bool>();
  @override
  Future<bool> get isConnected => connected.future;
}

void main() {
  late ProgressRefreshCoordinator coordinator;

  setUp(() {
    coordinator = ProgressRefreshCoordinator()..setSession('learner');
  });
  tearDown(() => coordinator.dispose());

  ApiClient client(Future<http.Response> Function(http.Request) handler) =>
      ApiClient(
        baseUrl: 'https://example.test/api/v1',
        networkInfo: _Online(),
        progressCoordinator: coordinator,
        client: MockClient(handler),
      );

  testWidgets(
    'review writes invalidate immediately and share one fixed reload window',
    (tester) async {
      final writes = <String>[];
      final api = client((request) async {
        writes.add(request.url.pathSegments.last);
        return http.Response('{}', 200);
      });
      final reads = <int>[];
      coordinator.attach(() async => reads.add(coordinator.revision));
      await tester.pump();
      final before = coordinator.revision;
      expect(reads, [before]);

      await api.post('/vocabulary/review/first');
      expect(coordinator.revision, before + 1);
      expect(coordinator.needsRefresh, isTrue);
      await tester.pump(const Duration(milliseconds: 900));
      await api.post('/vocabulary/review/second');
      expect(coordinator.revision, before + 2);
      expect(writes, ['first', 'second']);
      await tester.pump(const Duration(milliseconds: 99));
      expect(reads, [before]);
      await tester.pump(const Duration(milliseconds: 1));
      expect(reads, [before, before + 2]);
      expect(coordinator.needsRefresh, isFalse);
      await tester.pump(const Duration(seconds: 1));
      expect(reads, hasLength(2));
    },
  );

  testWidgets(
    'reopening review before the delayed reload bypasses stale due cards',
    (tester) async {
      final previous = databaseFactoryOrNull;
      SqflitePlugin.registerWith();
      var cacheReads = 0;
      tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
        const MethodChannel('com.tekartik.sqflite'),
        (call) async {
          if (call.method == 'getDatabasesPath') return '/test';
          if (call.method == 'openDatabase') return 1;
          if (call.method != 'query') return null;
          if (!((call.arguments as Map)['sql'] as String).contains(
            'api_cache',
          )) {
            return [
              {'user_version': 8},
            ];
          }
          cacheReads++;
          return [
            {
              'updated_at': DateTime.now().toIso8601String(),
              'data': jsonEncode([
                {
                  'id': 'graded',
                  'user_id': 'learner',
                  'vocabulary_id': '1',
                  'status': 'learning',
                  'next_review_date': '2026-01-01',
                  'added_at': '2026-01-01',
                },
              ]),
            },
          ];
        },
      );
      addTearDown(() async {
        await DatabaseHelper.instance.close();
        databaseFactoryOrNull = previous;
      });
      final calls = <String>[];
      final api = client((request) async {
        calls.add('${request.method} ${request.url.path}');
        return http.Response(
          request.method == 'GET' ? '{"items":[]}' : '{}',
          200,
        );
      });
      final source = VocabularyRemoteDataSourceImpl(apiClient: api);
      var reloads = 0;
      coordinator.attach(() async => reloads++);
      await tester.pump();
      expect((await source.getDueVocabulary()).single.id, 'graded');
      expect(calls, isEmpty);
      await api.post('/vocabulary/review/graded');
      expect(coordinator.hasPendingReview, isTrue);
      await tester.pump(const Duration(milliseconds: 999));
      expect(await source.getDueVocabulary(), isEmpty);
      expect(calls, [
        'POST /api/v1/vocabulary/review/graded',
        'GET /api/v1/vocabulary/due',
      ]);
      expect(cacheReads, 1);
      expect(reloads, 1);
      await tester.pump(const Duration(milliseconds: 1));
      expect(reloads, 2);
      expect(coordinator.hasPendingReview, isFalse);
    },
  );

  testWidgets('manual refresh and learner changes bypass deferred reviews', (
    tester,
  ) async {
    final api = client((_) async => http.Response('{}', 200));
    final reads = <String?>[];
    coordinator.attach(() async => reads.add(coordinator.sessionUserId));
    await tester.pump();
    await api.post('/vocabulary/review/first');
    expect(reads, ['learner']);
    await coordinator.refresh();
    expect(coordinator.hasPendingReview, isFalse);
    expect(reads, ['learner', 'learner']);

    await api.post('/vocabulary/review/second');
    expect(coordinator.hasPendingReview, isTrue);
    coordinator.setSession('other');
    expect(coordinator.hasPendingReview, isFalse);
    await tester.pump();
    expect(reads, ['learner', 'learner', 'other']);
    await tester.pump(const Duration(seconds: 1));
    expect(reads, hasLength(3));
    expect(coordinator.needsRefresh, isFalse);
  });

  test(
    'unit and game awards invalidate shared roadmap and wallet progress',
    () async {
      final api = client((_) async => http.Response('{}', 200));
      final initial = coordinator.revision;
      await api.post('/learning/attempts/a1/complete');
      expect(coordinator.revision, initial + 1);
      await api.post('/games/sessions/s1/complete');
      expect(coordinator.revision, initial + 2);
      for (final path in [
        '/content-quiz/complete',
        '/gamification/level-rewards/5/claim',
        '/referral/claim/ABC',
        '/users/me/start-learning',
      ]) {
        final before = coordinator.revision;
        await api.post(path);
        expect(coordinator.revision, before + 1, reason: path);
      }
    },
  );

  test(
    'successful reward writes publish a revision for all progress readers',
    () async {
      final api = client((_) async => http.Response('{"xp_awarded":10}', 200));
      final before = coordinator.revision;

      await api.post('/xp/award', body: {'source': 'news', 'base_xp': 10});

      expect(coordinator.revision, before + 1);
      expect(coordinator.needsRefresh, isTrue);
    },
  );

  test(
    'failed writes, reads and unrelated writes publish no progress change',
    () async {
      final before = coordinator.revision;
      final failed = client(
        (_) async => http.Response('{"detail":"invalid"}', 400),
      );
      await expectLater(failed.post('/xp/award'), throwsException);
      final api = client((_) async => http.Response('{"ok":true}', 200));
      await api.get('/xp/profile');
      await api.post('/notifications/read');
      expect(coordinator.revision, before);
    },
  );

  test(
    'a progress read crossing a committed reward refetches before returning',
    () async {
      final oldResponse = Completer<http.Response>();
      final readStarted = Completer<void>();
      var reads = 0;
      final api = client((request) async {
        if (request.method == 'POST') {
          return http.Response('{"xp_awarded":10}', 200);
        }
        reads++;
        if (reads == 1) {
          readStarted.complete();
          return oldResponse.future;
        }
        return http.Response('{"total_xp":110}', 200);
      });
      final read = api.get('/xp/profile');
      await readStarted.future;
      await api.post('/xp/award', body: {'source': 'news', 'base_xp': 10});
      oldResponse.complete(http.Response('{"total_xp":100}', 200));

      expect(await read, {'total_xp': 110});
      expect(reads, 2);
    },
  );

  test(
    'a mutation response belonging to the previous account is discarded',
    () async {
      final response = Completer<http.Response>();
      final started = Completer<void>();
      final api = client((_) {
        started.complete();
        return response.future;
      });
      final write = api.post('/xp/award');
      final rejected = expectLater(write, throwsException);
      await started.future;
      coordinator.setSession('another-learner');
      final newRevision = coordinator.revision;
      response.complete(http.Response('{"xp_awarded":10}', 200));
      await rejected;
      expect(coordinator.revision, newRevision);
    },
  );

  test(
    'a read already loading when the session is first reported still succeeds',
    () async {
      // Cold start: Home loads with the stored token before the session gate
      // reports the user. That is not an account change.
      final fresh = ProgressRefreshCoordinator();
      addTearDown(fresh.dispose);
      final response = Completer<http.Response>();
      final started = Completer<void>();
      final api = ApiClient(
        baseUrl: 'https://example.test/api/v1',
        networkInfo: _Online(),
        progressCoordinator: fresh,
        client: MockClient((_) {
          // Reporting the session bumps the revision, so the read is sent
          // again once; only the first call waits.
          if (started.isCompleted) {
            return Future.value(http.Response('{"level":"A1"}', 200));
          }
          started.complete();
          return response.future;
        }),
      );
      final read = api.get('/proficiency/me');
      await started.future;
      fresh.setSession('learner');
      response.complete(http.Response('{"level":"A1"}', 200));

      expect(await read, containsPair('level', 'A1'));
    },
  );

  test('signing out while a read is loading still cancels it', () async {
    final response = Completer<http.Response>();
    final started = Completer<void>();
    final api = client((_) {
      started.complete();
      return response.future;
    });
    final read = api.get('/proficiency/me');
    final rejected = expectLater(read, throwsException);
    await started.future;
    coordinator.setSession(null);
    response.complete(http.Response('{"level":"A1"}', 200));
    await rejected;
  });

  test(
    'an account change before connectivity resolves never dispatches a write',
    () async {
      final network = _PendingNetwork();
      var writes = 0;
      final api = ApiClient(
        baseUrl: 'https://example.test/api/v1',
        networkInfo: network,
        progressCoordinator: coordinator,
        client: MockClient((_) async {
          writes++;
          return http.Response('{"xp_awarded":10}', 200);
        }),
      );
      final write = api.post('/xp/award');
      final rejected = expectLater(write, throwsException);
      coordinator.setSession('another-learner');
      network.connected.complete(true);
      await rejected;

      expect(writes, 0);
    },
  );

  test(
    'an account change while obtaining auth headers never dispatches a write',
    () async {
      final headers = Completer<Map<String, String>>();
      final started = Completer<void>();
      var writes = 0;
      final api = ApiClient(
        baseUrl: 'https://example.test/api/v1',
        networkInfo: _Online(),
        progressCoordinator: coordinator,
        authHeaderProvider: () {
          started.complete();
          return headers.future;
        },
        client: MockClient((_) async {
          writes++;
          return http.Response('{"xp_awarded":10}', 200);
        }),
      );
      final write = api.post('/xp/award');
      final rejected = expectLater(write, throwsException);
      await started.future;
      coordinator.setSession('another-learner');
      headers.complete({'Authorization': 'Bearer old-account'});
      await rejected;

      expect(writes, 0);
    },
  );

  test(
    'token refresh cannot retry a prior account mutation under the next account',
    () async {
      var writes = 0;
      final api = ApiClient(
        baseUrl: 'https://example.test/api/v1',
        networkInfo: _Online(),
        progressCoordinator: coordinator,
        onUnauthorized: () async {
          coordinator.setSession('another-learner');
          return true;
        },
        client: MockClient((_) async {
          writes++;
          return http.Response('{"detail":"expired"}', 401);
        }),
      );

      await expectLater(api.post('/xp/award'), throwsException);

      expect(
        writes,
        1,
        reason: 'only the initial request may leave the device',
      );
    },
  );
}
