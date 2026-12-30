import 'dart:async';
import 'dart:convert';

import 'package:connectivity_plus/connectivity_plus.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:lexilingo_app/core/error/exceptions.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/services/user_scope_service.dart';
import 'package:lexilingo_app/core/services/progress_refresh_coordinator.dart';
import 'package:lexilingo_app/core/network/network_info.dart';
import 'package:lexilingo_app/core/services/background_sync_queue_service.dart';
import 'package:lexilingo_app/core/services/sync_queue_lifecycle_runner.dart';
import 'package:shared_preferences/shared_preferences.dart';

Map<String, String> _headers(String owner) {
  final payload = base64Url.encode(utf8.encode(jsonEncode({'sub': owner})));
  return {'Authorization': 'Bearer header.$payload.signature'};
}

class _Online implements NetworkInfo {
  @override
  Future<bool> get isConnected async => true;
}

class _Connectivity extends Fake implements Connectivity {
  _Connectivity([this.network = ConnectivityResult.wifi]);
  final ConnectivityResult network;

  @override
  Future<List<ConnectivityResult>> checkConnectivity() async => [network];

  @override
  Stream<List<ConnectivityResult>> get onConnectivityChanged =>
      const Stream.empty();
}

/// Run one item and distinguish session suspension from transient failure.
class _FakeQueue implements BackgroundSyncQueueService {
  _FakeQueue(this.item);
  final SyncQueueItem item;
  int calls = 0;
  Future<void> Function()? beforeItem;
  bool suspended = false;
  bool dropped = false;
  bool retried = false;
  String? rejected;
  final enqueued = StreamController<String>.broadcast();
  final madeReady = <String>[];

  @override
  Stream<String> get onItemEnqueued => enqueued.stream;

  @override
  Future<void> retryNow({
    required String userScope,
    required String queueType,
  }) async => madeReady.add('$userScope:$queueType');

  @override
  Future<void> processPending({
    required String userScope,
    required Future<void> Function(SyncQueueItem item) processor,
    int limit = 50,
  }) async {
    calls++;
    await beforeItem?.call();
    try {
      await processor(item);
      dropped = true;
    } on UnauthorizedException {
      suspended = true;
    } on SyncItemRejectedException catch (e) {
      rejected = e.reason;
    } catch (_) {
      retried = true;
    }
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

SyncQueueItem _lexiItem() => SyncQueueItem(
  id: 1,
  userScope: 'u1',
  queueType: 'lexi.chat.send.v1',
  payload: {'user_id': 'u1', 'session_id': 'dead-session', 'message': 'hi'},
  idempotencyKey: 'k1',
  retryCount: 0,
  nextRetryAt: DateTime(2026),
);

SyncQueueItem _wordItem(Map<String, dynamic> payload) => SyncQueueItem(
  id: 1,
  userScope: 'u1',
  queueType: 'vocab.add_word.v1',
  payload: payload,
  idempotencyKey: 'word-1',
  retryCount: 0,
  nextRetryAt: DateTime(2026),
);

Future<_FakeQueue> _run(int status, String body, [SyncQueueItem? item]) async {
  SharedPreferences.setMockInitialValues({'active_user_id': 'u1'});
  final queue = _FakeQueue(item ?? _lexiItem());
  final runner = SyncQueueLifecycleRunner(
    apiClient: ApiClient(
      authHeaderProvider: () async => _headers('u1'),
      client: MockClient((_) async => http.Response(body, status)),
      baseUrl: 'http://test',
      networkInfo: _Online(),
    ),
    queueService: queue,
  );
  await runner.processPending(reason: 'test');
  return queue;
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late _FakeQueue queue;
  late ProgressRefreshCoordinator coordinator;
  late List<http.Request> sent;
  late String tokenOwner;

  SyncQueueLifecycleRunner runner({
    Future<bool> Function()? refresh,
    ConnectivityResult network = ConnectivityResult.wifi,
  }) => SyncQueueLifecycleRunner(
    queueService: queue,
    connectivity: _Connectivity(network),
    apiClient: ApiClient(
      progressCoordinator: coordinator,
      baseUrl: 'http://test',
      networkInfo: _Online(),
      authHeaderProvider: () async => _headers(tokenOwner),
      onUnauthorized: refresh,
      client: MockClient((request) async {
        sent.add(request);
        return http.Response('{}', refresh == null ? 200 : 401);
      }),
    ),
  );

  setUp(() {
    SharedPreferences.setMockInitialValues({'active_user_id': 'u1'});
    tokenOwner = 'u1';
    coordinator = ProgressRefreshCoordinator()..setSession('u1');
    sent = [];
    queue = _FakeQueue(
      SyncQueueItem(
        id: 1,
        userScope: 'u1',
        queueType: 'vocab.add_word.v1',
        payload: {'word': 'private'},
        idempotencyKey: 'word-1',
        retryCount: 0,
        nextRetryAt: DateTime(2026),
      ),
    );
  });

  test('a running listener only drains on a matching sign-in', () async {
    coordinator.setSession(null);
    final sync = runner();
    await sync.start();
    expect(queue.calls, 0);
    coordinator.setSession('u2');
    await pumpEventQueue();
    expect(queue.calls, 0);
    coordinator.setSession('u1');
    await pumpEventQueue();
    expect(sent, hasLength(1));
    await sync.stop();
    coordinator.setSession(null);
    coordinator.setSession('u1');
    await pumpEventQueue();
    expect(queue.calls, 1);
  });

  test('a word added while the app is open is sent at once', () async {
    final sync = runner();
    await sync.start();
    sent.clear();

    queue.enqueued.add('vocab.add_word.v1');
    await pumpEventQueue();
    expect(sent, hasLength(1));

    queue.enqueued.add('lexi.chat.send.v1');
    await pumpEventQueue();
    expect(sent, hasLength(1), reason: 'a chat turn waits for reconnecting');
    await sync.stop();
  });

  test('a word added during a batch gets a batch of its own', () async {
    final sync = runner();
    await sync.start();
    final gate = Completer<void>();
    queue.beforeItem = () => gate.future;
    final batch = sync.onAppResumed();
    await pumpEventQueue();
    queue.enqueued.add('vocab.add_word.v1');
    await pumpEventQueue();
    expect(queue.calls, 2);

    queue.beforeItem = null;
    gate.complete();
    await batch;
    await pumpEventQueue();
    expect(queue.calls, 3);
    await sync.stop();
  });

  test('a word added offline is left for the reconnect', () async {
    final sync = runner(network: ConnectivityResult.none);
    await sync.start();
    final calls = queue.calls;
    queue.enqueued.add('vocab.add_word.v1');
    await pumpEventQueue();
    expect(queue.calls, calls);
    await sync.stop();
  });

  test(
    'a sign-out waits for the running batch, then sends the words',
    () async {
      final sync = runner();
      final gate = Completer<void>();
      queue.beforeItem = () => gate.future;
      final batch = sync.onAppResumed();
      await pumpEventQueue();
      final signOut = sync.sendWordsBeforeSignOut();
      await pumpEventQueue();
      expect(queue.madeReady, isEmpty);

      queue.beforeItem = null;
      gate.complete();
      await Future.wait([batch, signOut]);
      expect(queue.madeReady, ['u1:vocab.add_word.v1']);
      expect(sent, hasLength(2));
    },
  );

  test('a queued word is sent whole', () async {
    queue = _FakeQueue(
      _wordItem({
        'word': 'procrastinate',
        'definition': 'to delay',
        'partOfSpeech': 'verb',
        'example': '  Do not procrastinate. ',
        'pronunciation': null,
        'source_type': 'manual',
      }),
    );
    await runner().onAppResumed();
    expect(jsonDecode(sent.single.body), {
      'word': 'procrastinate',
      'source_type': 'manual',
      'definition': 'to delay',
      'part_of_speech': 'verb',
      'context_sentence': 'Do not procrastinate.',
    });
  });

  for (final (status, rejected) in [
    (400, true),
    (409, true),
    (422, true),
    (500, false),
    (429, false),
  ]) {
    test(
      'a word answered $status is ${rejected ? 'dropped' : 'kept'}',
      () async {
        final queue = await _run(
          status,
          '{"detail":"x"}',
          _wordItem({'word': '?'}),
        );
        expect(queue.rejected, rejected ? isNotNull : isNull);
        expect(queue.retried, !rejected);
      },
    );
  }

  test('resume and reconnect claim one batch before scope lookup', () async {
    final sync = runner();
    await Future.wait([
      sync.onAppResumed(),
      sync.processPending(reason: 'reconnect'),
    ]);
    expect(queue.calls, 1);
    expect(sent.single.headers['X-Idempotency-Key'], 'word-1');
    expect(queue.dropped, isTrue);
  });

  test('empty scope and queue failure both release the runner', () async {
    final sync = runner();
    await UserScopeService.clearActiveUserId();
    await sync.onAppResumed();
    expect(queue.calls, 0);
    await UserScopeService.setActiveUserId('u1');
    queue.beforeItem = () async => throw StateError('read failed');
    await sync.onAppResumed();
    queue.beforeItem = null;
    await sync.onAppResumed();
    expect(sent, hasLength(1));
  });

  test(
    'switch during a pending batch keeps the old job for its owner',
    () async {
      final sync = runner();
      queue.beforeItem = () async {
        tokenOwner = 'u2';
        await UserScopeService.setActiveUserId('u2');
        coordinator.setSession('u2');
      };
      await sync.onAppResumed();
      expect(queue.suspended, isTrue);
      expect(queue.dropped, isFalse);
      expect(sent, isEmpty);
      queue.beforeItem = null;
      tokenOwner = 'u1';
      coordinator.setSession('u1');
      await UserScopeService.setActiveUserId('u1');
      await sync.onAppResumed();
      expect(sent, hasLength(1));
      expect(queue.dropped, isTrue);
    },
  );

  test('scope change without coordinator event blocks chat dispatch', () async {
    queue = _FakeQueue(_lexiItem())
      ..beforeItem = () => UserScopeService.setActiveUserId('u2');
    await runner().onAppResumed();
    expect(sent, isEmpty);
    expect(queue.suspended, isTrue);
  });

  test(
    'a foreign JWT before the scope switch cannot send private data',
    () async {
      tokenOwner = 'u2';
      await runner().onAppResumed();
      expect(sent, isEmpty);
      expect(queue.suspended, isTrue);
    },
  );

  test('a token refresh cannot replay a write as a different user', () async {
    final sync = runner(
      refresh: () async {
        tokenOwner = 'u2';
        return true;
      },
    );
    await sync.onAppResumed();
    expect(
      sent.single.headers['Authorization'],
      _headers('u1')['Authorization'],
    );
    expect(queue.suspended, isTrue);
    expect(queue.dropped, isFalse);
  });

  test(
    'lexi message queued against a missing session is dropped on 404',
    () async {
      final queue = await _run(404, '{"detail":"Session not found"}');
      expect(queue.dropped, isTrue);
      expect(queue.retried, isFalse);
    },
  );

  test('lexi message is still retried on a 400', () async {
    final queue = await _run(400, '{"detail":"bad"}');
    expect(queue.retried, isTrue);
    expect(queue.dropped, isFalse);
  });

  test('a lexi message over the Free cap leaves the queue as rejected', () async {
    final queue = await _run(
      429,
      '{"detail":{"reason":"free_daily_limit","retry_after":3600}}',
    );
    expect(queue.rejected, 'free_daily_limit');
    expect(queue.retried, isFalse);
    expect(queue.dropped, isFalse);
  });

  test('another 429 on a lexi message is retried later', () async {
    final queue = await _run(429, '{"detail":"slow down"}');
    expect(queue.retried, isTrue);
    expect(queue.rejected, isNull);
  });
}
