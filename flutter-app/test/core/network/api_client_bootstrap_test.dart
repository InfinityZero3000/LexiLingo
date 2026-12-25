import 'dart:convert';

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

const _base = 'https://api.example.test/api/v1';

String _bundle() => jsonEncode({
  'data': {
    'sections': {
      'user': {
        'path': '/users/me',
        'status': 200,
        'body': {'name': 'seeded'},
      },
      'enrolled': {
        'path': '/courses/enrolled?page=1&page_size=10',
        'status': 200,
        'body': {'items': []},
      },
      'wallet': {'path': '/gamification/wallet', 'status': 500, 'body': null},
    },
  },
});

void main() {
  late List<http.Request> requests;
  late ProgressRefreshCoordinator coordinator;
  late ApiClient client;

  ApiClient build({int bootstrapStatus = 200}) {
    return ApiClient(
      baseUrl: _base,
      networkInfo: _Online(),
      progressCoordinator: coordinator,
      client: MockClient((request) async {
        requests.add(request);
        if (request.url.path.endsWith('/users/me/bootstrap')) {
          return http.Response(
            bootstrapStatus == 200 ? _bundle() : '{}',
            bootstrapStatus,
          );
        }
        return http.Response('{"data":{"name":"live"}}', 200);
      }),
    );
  }

  setUp(() {
    requests = [];
    coordinator = ProgressRefreshCoordinator()..setSession('learner');
    client = build();
  });
  tearDown(() => client.close());

  int network(String suffix) =>
      requests.where((r) => r.url.toString().endsWith(suffix)).length;

  test('a seeded read is answered without a request, once', () async {
    await client.primeBootstrap();
    expect(requests.length, 1);

    expect(await client.get('/users/me'), {'name': 'seeded'});
    expect(requests.length, 1, reason: 'served from the bundle');

    expect(await client.get('/users/me'), {'name': 'live'});
    expect(network('/users/me'), 1, reason: 'the seed is single use');
  });

  test(
    'query order does not matter and a failed section is not seeded',
    () async {
      await client.primeBootstrap();
      await client.get('/courses/enrolled?page_size=10&page=1');
      await client.get('/gamification/wallet');
      expect(
        network('page=1&page_size=10') + network('page_size=10&page=1'),
        0,
      );
      expect(network('/gamification/wallet'), 1);
    },
  );

  test(
    'a write discards the seeds, so an edited profile is never shown stale',
    () async {
      await client.primeBootstrap();
      await client.put('/users/me', body: {'display_name': 'new'});
      expect(await client.get('/users/me'), {'name': 'live'});
    },
  );

  test('a progress mutation discards the seeds', () async {
    await client.primeBootstrap();
    coordinator.mutationCommitted(sessionEpoch: coordinator.sessionEpoch);
    expect(await client.get('/users/me'), {'name': 'live'});
  });

  test('another account never receives them', () async {
    await client.primeBootstrap();
    coordinator.setSession('someone-else');
    expect(await client.get('/users/me'), {'name': 'live'});
  });

  test(
    'priming is skipped inside its window and repeats after a mutation',
    () async {
      await client.primeBootstrap();
      await client.primeBootstrap();
      expect(network('/users/me/bootstrap'), 1);
      coordinator.mutationCommitted(sessionEpoch: coordinator.sessionEpoch);
      await client.primeBootstrap();
      expect(network('/users/me/bootstrap'), 2);
    },
  );

  test('reads sent while the bundle is loading wait for it', () async {
    final priming = client.primeBootstrap();
    final results = await Future.wait([
      client.get('/users/me'),
      client.get('/courses/enrolled?page=1&page_size=10'),
      client.get('/notifications'),
      client.primeBootstrap().then((_) => <String, dynamic>{}),
      priming.then((_) => <String, dynamic>{}),
    ]);

    expect(results.first, {'name': 'seeded'});
    expect(requests.map((r) => r.url.path.split('/api/v1').last), [
      '/users/me/bootstrap',
      '/notifications',
    ]);
  });

  test('checking the subscription at start-up keeps the bundle', () async {
    final priming = client.primeBootstrap();
    await client.post('/entitlements/sync?entitlement_id=premium');
    await priming;
    expect(await client.get('/users/me'), {'name': 'seeded'});
  });

  test(
    'a read waiting for the bundle is dropped when the account changes',
    () async {
      final priming = client.primeBootstrap();
      final read = client.get('/users/me');
      final dropped = expectLater(read, throwsA(anything));
      coordinator.setSession('someone-else');
      await priming;
      await dropped;
      expect(network('/users/me'), 0);
    },
  );

  test('an older server without the endpoint just means no seeds', () async {
    client.close();
    client = build(bootstrapStatus: 404);
    await client.primeBootstrap();
    expect(await client.get('/users/me'), {'name': 'live'});
  });
}
