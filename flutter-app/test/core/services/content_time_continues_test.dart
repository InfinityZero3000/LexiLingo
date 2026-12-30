import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/network/network_info.dart';
import 'package:lexilingo_app/core/services/content_time_tracker.dart';
import 'package:lexilingo_app/core/services/local_cache_service.dart';
import 'package:lexilingo_app/core/services/user_scope_service.dart';
import 'package:lexilingo_app/features/games/data/repositories/games_repository.dart';
import 'package:lexilingo_app/features/games/di/games_di.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// Whole path from the tracker to the request, against a server that pays each
/// id once.
void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  late _Server server;

  setUp(() async {
    SharedPreferences.setMockInitialValues({});
    await sl.reset();
    await UserScopeService.setActiveUserId('ann');
    server = _Server();
    sl.registerSingleton<ApiClient>(
      ApiClient(
        baseUrl: 'http://x',
        networkInfo: _Online(),
        client: MockClient(server.answer),
      ),
    );
    registerGamesModule();
    sl.unregister<GamesRepository>();
    sl.registerSingleton<GamesRepository>(
      GamesRepository(apiClient: sl(), cache: LocalCacheService.memory()),
    );
  });
  tearDown(() => sl.reset());

  Future<void> read(int minutes, {String prefix = 'read:book-1'}) async {
    final tracker = ContentTimeTracker(
      source: 'book',
      sourceIdPrefix: prefix,
      sourceDetail: 'reading_time',
    );
    tracker.add(Duration(minutes: minutes));
    for (var i = 0; i < 300; i++) {
      await Future<void>.delayed(Duration.zero);
    }
    tracker.stop();
  }

  test('a later visit is credited with new ids', () async {
    await read(10);
    await read(10);

    expect(server.paid, [
      'read:book-1:0',
      'read:book-1:1',
      'read:book-1:2',
      'read:book-1:3',
    ]);
    expect(server.requests, 4, reason: 'no id is asked twice');
  });

  test('a new device finds a free id for a book read elsewhere', () async {
    server.paid.addAll([for (var i = 0; i < 2; i++) 'read:book-1:$i']);

    await read(5);

    expect(server.paid, hasLength(3));
  });

  test('a lost reply does not pay the same five minutes twice', () async {
    server.loseReplies = 1;
    await read(5);
    await Future<void>.delayed(const Duration(milliseconds: 1200));
    await read(5);

    expect(server.paid, ['read:book-1:0', 'read:book-1:1']);
  });

  test('a chunk refused for the budget is paid later', () async {
    server.budgetFull = true;
    await read(5);
    expect(server.paid, isEmpty);

    server.budgetFull = false;
    await read(5);

    expect(server.paid, ['read:book-1:0', 'read:book-1:1']);
  });
}

class _Online implements NetworkInfo {
  @override
  Future<bool> get isConnected async => true;
}

class _Server {
  final paid = <String>[];
  int requests = 0;
  int loseReplies = 0;
  bool budgetFull = false;

  Future<http.Response> answer(http.Request request) async {
    requests++;
    if (budgetFull) {
      return _refuse(429, 'RATE_LIMITED', {'reason': 'content_budget'});
    }
    final id = (jsonDecode(request.body) as Map)['source_id'] as String;
    if (paid.contains(id)) return _refuse(409, 'CONFLICT', null);
    paid.add(id);
    if (loseReplies > 0) {
      loseReplies--;
      throw http.ClientException('connection reset');
    }
    return http.Response('{"data":{"xp_awarded":5}}', 200);
  }

  http.Response _refuse(int status, String code, Map<String, dynamic>? why) =>
      http.Response(
        jsonEncode({
          'error': {'code': code, 'message': 'no', 'details': why},
          'meta': {'request_id': 'r', 'timestamp': '2026-01-01T00:00:00Z'},
        }),
        status,
      );
}
