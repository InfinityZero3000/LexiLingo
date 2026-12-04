import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:lexilingo_app/core/error/exceptions.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/network/network_info.dart';
import 'package:lexilingo_app/core/network/interceptors/api_interceptor.dart';
import 'package:lexilingo_app/core/network/models.dart';
import 'package:lexilingo_app/core/network/response_models.dart';
import 'package:lexilingo_app/core/services/progress_refresh_coordinator.dart';

class _Online implements NetworkInfo {
  @override
  Future<bool> get isConnected async => true;
}

class _PerRequestIdentity extends ApiInterceptor {
  int calls = 0;
  @override
  void onRequest(ApiRequest request) {
    request.headers['Authorization'] = 'Bearer request-${++calls}';
  }
}

http.Response _ok([String value = 'fresh']) =>
    http.Response('{"data":{"value":"$value"}}', 200);

Future<void> _flushRequests() async {
  for (var i = 0; i < 5; i++) {
    await Future<void>.delayed(Duration.zero);
  }
}

void main() {
  test(
    '50 concurrent identical GETs send once and completed reads are not cached',
    () async {
      final pending = Completer<http.Response>();
      final requests = <http.Request>[];
      final client = ApiClient(
        baseUrl: 'https://api.example.test',
        networkInfo: _Online(),
        client: MockClient((request) {
          requests.add(request);
          return requests.length == 1
              ? pending.future
              : Future.value(_ok('later'));
        }),
      );
      addTearDown(client.close);
      final reads = List.generate(50, (_) => client.get('/courses?page=1'));
      await _flushRequests();
      final requestsWhilePending = requests.length;
      pending.complete(_ok());
      final values = await Future.wait(reads);
      expect(requestsWhilePending, 1);
      expect(values, everyElement({'value': 'fresh'}));
      values.first['value'] = 'changed by one caller';
      expect(values[1]['value'], 'fresh');
      expect(await client.get('/courses?page=1'), {'value': 'later'});
      expect(requests.length, 2);
    },
  );

  test(
    'distinct query parameters and request timeouts remain independent',
    () async {
      final pending = Completer<http.Response>();
      final requests = <http.Request>[];
      final client = ApiClient(
        baseUrl: 'https://api.example.test',
        networkInfo: _Online(),
        client: MockClient((request) {
          requests.add(request);
          return pending.future;
        }),
      );
      addTearDown(client.close);
      final reads = [
        client.get('/courses?level=A1', timeout: const Duration(seconds: 10)),
        client.get('/courses?level=A2', timeout: const Duration(seconds: 10)),
        client.get('/courses?level=A1', timeout: const Duration(seconds: 20)),
      ];
      await _flushRequests();
      final count = requests.length;
      pending.complete(_ok());
      await Future.wait(reads);
      expect(count, 3);
    },
  );

  test(
    'resolved identity and locale headers never share an in-flight read',
    () async {
      final pending = Completer<http.Response>();
      final requests = <http.Request>[];
      var token = 'old-account-token';
      final client = ApiClient(
        baseUrl: 'https://api.example.test',
        networkInfo: _Online(),
        authHeaderProvider: () async => {'Authorization': 'Bearer $token'},
        client: MockClient((request) {
          requests.add(request);
          return pending.future;
        }),
      );
      addTearDown(client.close);
      final first = client.get(
        '/users/me/stats',
        headers: {'Accept-Language': 'vi'},
      );
      await _flushRequests();
      token = 'new-account-token';
      final second = client.get(
        '/users/me/stats',
        headers: {'Accept-Language': 'vi'},
      );
      final english = client.get(
        '/users/me/stats',
        headers: {'Accept-Language': 'en'},
      );
      await _flushRequests();
      final observedHeaders = requests
          .map(
            (request) => (
              request.headers['authorization'],
              request.headers['accept-language'],
            ),
          )
          .toList();
      pending.complete(_ok());
      await Future.wait([first, second, english]);
      expect(
        observedHeaders,
        containsAll([
          ('Bearer old-account-token', 'vi'),
          ('Bearer new-account-token', 'vi'),
          ('Bearer new-account-token', 'en'),
        ]),
      );
      expect(requests.length, 3);
    },
  );

  test('equivalent resolved header order still coalesces', () async {
    final pending = Completer<http.Response>();
    var calls = 0;
    final client = ApiClient(
      baseUrl: 'https://api.example.test',
      networkInfo: _Online(),
      client: MockClient((_) {
        calls++;
        return pending.future;
      }),
    );
    addTearDown(client.close);
    final reads = [
      client.get(
        '/courses',
        headers: {'Accept-Language': 'vi', 'X-View': 'courses'},
      ),
      client.get(
        '/courses',
        headers: {'X-View': 'courses', 'Accept-Language': 'vi'},
      ),
    ];
    await _flushRequests();
    pending.complete(_ok());
    await Future.wait(reads);
    expect(calls, 1);
  });

  test(
    'a new session sends its own GET and rejects the old response',
    () async {
      final coordinator = ProgressRefreshCoordinator()..setSession('old-user');
      final pending = Completer<http.Response>();
      var calls = 0;
      final client = ApiClient(
        baseUrl: 'https://api.example.test',
        networkInfo: _Online(),
        progressCoordinator: coordinator,
        client: MockClient((_) {
          calls++;
          return pending.future;
        }),
      );
      addTearDown(client.close);
      addTearDown(coordinator.dispose);
      final old = client.get('/users/me/stats');
      final oldRejected = expectLater(
        old,
        throwsA(isA<UnauthorizedException>()),
      );
      await _flushRequests();
      coordinator.setSession('new-user');
      final current = client.get('/users/me/stats');
      await _flushRequests();
      final count = calls;
      pending.complete(_ok());
      await oldRejected;
      expect(await current, {'value': 'fresh'});
      expect(count, 2);
    },
  );

  test(
    'a progress revision starts a distinct read and refetches the old snapshot',
    () async {
      final coordinator = ProgressRefreshCoordinator()..setSession('user');
      final oldPending = Completer<http.Response>();
      final freshPending = Completer<http.Response>();
      var calls = 0;
      final client = ApiClient(
        baseUrl: 'https://api.example.test',
        networkInfo: _Online(),
        progressCoordinator: coordinator,
        client: MockClient((_) {
          calls++;
          if (calls == 1) return oldPending.future;
          if (calls == 2) return freshPending.future;
          return Future.value(_ok());
        }),
      );
      addTearDown(client.close);
      addTearDown(coordinator.dispose);
      final old = client.get('/users/me/stats');
      await _flushRequests();
      coordinator.mutationCommitted(sessionEpoch: coordinator.sessionEpoch);
      final fresh = client.get('/users/me/stats');
      await _flushRequests();
      final requestsBeforeCompletion = calls;
      oldPending.complete(_ok('stale'));
      freshPending.complete(_ok());
      expect(await old, {'value': 'fresh'});
      expect(await fresh, {'value': 'fresh'});
      expect(requestsBeforeCompletion, 2);
      // Its progress-retry attempt has its own retry budget and must not join
      // the fresh caller's initial attempt, even at the same current revision.
      expect(calls, 3);
    },
  );

  test(
    'failed shared reads release their pending slot for a manual retry',
    () async {
      final pending = Completer<http.Response>();
      var calls = 0;
      final client = ApiClient(
        baseUrl: 'https://api.example.test',
        networkInfo: _Online(),
        client: MockClient((_) {
          calls++;
          return calls == 1 ? pending.future : Future.value(_ok());
        }),
      );
      addTearDown(client.close);
      final errors = List.generate(
        10,
        (_) => expectLater(
          client.get('/courses'),
          throwsA(isA<ApiErrorException>()),
        ),
      );
      await _flushRequests();
      pending.complete(
        http.Response(
          '{"error":{"code":"VALIDATION_ERROR","message":"Invalid filter"},"meta":{"request_id":"validation-test","timestamp":"2026-12-04T00:00:00Z"}}',
          400,
        ),
      );
      await Future.wait(errors);
      expect(calls, 1);
      expect(await client.get('/courses'), {'value': 'fresh'});
      expect(calls, 2);
    },
  );

  test('concurrent writes always remain distinct requests', () async {
    final pending = Completer<http.Response>();
    final requests = <http.Request>[];
    final client = ApiClient(
      baseUrl: 'https://api.example.test',
      networkInfo: _Online(),
      client: MockClient((request) {
        requests.add(request);
        return pending.future;
      }),
    );
    addTearDown(client.close);
    final writes = List.generate(
      10,
      (_) => client.post('/practice/events', body: {'answer': 1}),
    );
    await _flushRequests();
    pending.complete(_ok());
    await Future.wait(writes);
    expect(requests.length, 10);
    expect(requests.map((request) => request.method), everyElement('POST'));
  });
  test(
    'hidden Retry-After header uses the long cooldown from the error body',
    () async {
      var now = DateTime.utc(2026, 12, 4);
      var calls = 0;
      final client = ApiClient(
        baseUrl: 'https://api.example.test',
        networkInfo: _Online(),
        now: () => now,
        client: MockClient((_) async {
          calls++;
          return calls == 1
              ? http.Response(
                  '{"error":{"code":"RATE_LIMITED","message":"Wait","details":{"retry_after_seconds":1785}},"meta":{"request_id":"rate-test","timestamp":"2026-12-04T00:00:00Z"}}',
                  429,
                )
              : _ok();
        }),
      );
      addTearDown(client.close);
      await expectLater(
        client.get('/courses'),
        throwsA(isA<ApiErrorException>()),
      );
      now = now.add(const Duration(seconds: 1784));
      await expectLater(
        client.get('/courses'),
        throwsA(isA<ApiErrorException>()),
      );
      expect(calls, 1);
      now = now.add(const Duration(seconds: 1));
      expect(await client.get('/courses'), {'value': 'fresh'});
      expect(calls, 2);
    },
  );
  test(
    'a shared transport failure releases the slot after automatic retries',
    () async {
      final pending = Completer<http.Response>();
      var calls = 0;
      final client = ApiClient(
        baseUrl: 'https://api.example.test',
        networkInfo: _Online(),
        client: MockClient((_) {
          calls++;
          if (calls == 1) return pending.future;
          if (calls == 2) throw http.ClientException('Connection interrupted');
          return Future.value(_ok());
        }),
      );
      addTearDown(client.close);
      final errors = List.generate(
        10,
        (_) => expectLater(
          client.get('/courses'),
          throwsA(isA<ServerException>()),
        ),
      );
      await _flushRequests();
      pending.completeError(http.ClientException('Connection interrupted'));
      await Future.wait(errors);
      expect(calls, 2);
      expect(await client.get('/courses'), {'value': 'fresh'});
      expect(calls, 3);
    },
  );
  test(
    'a custom identity-changing interceptor keeps concurrent reads separate',
    () async {
      final pending = Completer<http.Response>();
      final interceptor = _PerRequestIdentity();
      final identities = <String?>[];
      final client = ApiClient(
        baseUrl: 'https://api.example.test',
        networkInfo: _Online(),
        interceptors: [interceptor],
        client: MockClient((request) {
          identities.add(request.headers['authorization']);
          return pending.future;
        }),
      );
      addTearDown(client.close);
      final reads = [
        client.get('/users/me/stats'),
        client.get('/users/me/stats'),
      ];
      await _flushRequests();
      pending.complete(_ok());
      await Future.wait(reads);
      expect(interceptor.calls, 2);
      expect(identities, ['Bearer request-1', 'Bearer request-2']);
    },
  );
}
