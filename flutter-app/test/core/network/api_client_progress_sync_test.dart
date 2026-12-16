import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/network/network_info.dart';
import 'package:lexilingo_app/core/services/progress_refresh_coordinator.dart';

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

  test(
    'unit and game awards invalidate shared roadmap and wallet progress',
    () async {
      final api = client((_) async => http.Response('{}', 200));
      final initial = coordinator.revision;
      await api.post('/learning/attempts/a1/complete');
      expect(coordinator.revision, initial + 1);
      await api.post('/games/sessions/s1/complete');
      expect(coordinator.revision, initial + 2);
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

  test(
    'signing out while a read is loading still cancels it',
    () async {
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
    },
  );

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
