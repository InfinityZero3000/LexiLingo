import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/network/network_info.dart';
import 'package:lexilingo_app/features/games/data/repositories/games_repository.dart';
import 'package:lexilingo_app/features/games/domain/entities/game_entities.dart';
import 'package:lexilingo_app/features/gamification/data/datasources/gamification_remote_data_source.dart';
import 'package:uuid/uuid.dart';

class _Online implements NetworkInfo {
  @override
  Future<bool> get isConnected async => true;
}

// Simulate a lost first response. Capture requests after ApiClient has
// serialized the body so a fresh UUID inside the retry loop fails this test.
ApiClient _client(List<http.Request> requests, Map<String, dynamic> reply) =>
    ApiClient(
      baseUrl: 'https://test.invalid',
      networkInfo: _Online(),
      client: MockClient((request) async {
        requests.add(request);
        if (requests.length == 1) return http.Response('', 502);
        return http.Response(jsonEncode(reply), 200);
      }),
    );

void main() {
  test('a power-up retry keeps its use ID, a new tap gets another', () async {
    final requests = <http.Request>[];
    final source = GamificationRemoteDataSourceImpl(
      _client(requests, {
        'data': {
          'effects_applied': {'seconds': 20},
        },
      }),
    );
    for (var tap = 0; tap < 2; tap++) {
      final result = await source.useItem(
        'inv-1',
        gameSessionId: 's',
        gameItemId: 'w',
      );
      expect(result?['seconds'], 20);
    }

    expect(requests, hasLength(3));
    for (final request in requests) {
      expect(request.method, 'POST');
      expect(request.url.path, startsWith('/gamification/inventory/game-use/'));
      expect(
        Uuid.isValidUUID(fromString: request.url.pathSegments.last),
        isTrue,
      );
    }
    expect(requests[1].url, requests.first.url);
    expect(requests[1].body, requests.first.body);
    expect(requests[2].url, isNot(requests.first.url));
  });

  test(
    'identical spelling guesses share an ID only on transport retry',
    () async {
      final requests = <http.Request>[];
      final games = GamesRepository(
        apiClient: _client(requests, {
          'resolved': false,
          'correct': false,
          'shield_used': true,
        }),
      );
      for (var guess = 0; guess < 2; guess++) {
        final result = await games.attempt(
          sessionId: 's',
          itemId: 'w',
          answer: 'kat',
        );
        expect(result.shieldUsed, isTrue);
      }
      expect(requests, hasLength(3));
      final ids = [
        for (final request in requests)
          jsonDecode(request.body)['attempt_id'] as String,
      ];
      expect(Uuid.isValidUUID(fromString: ids.first), isTrue);
      expect(ids[1], ids.first);
      expect(ids[2], isNot(ids.first));
    },
  );

  test('a non-game inventory write is never retried', () async {
    final requests = <http.Request>[];
    final source = GamificationRemoteDataSourceImpl(_client(requests, {}));
    await expectLater(source.useItem('inv-1'), throwsException);
    expect(requests.single.url.path, '/gamification/inventory/use');
  });

  test('skip reads the resolved word and falls back for legacy replies', () {
    final skipped = GameAttempt.fromSkip({
      'skip_result': {
        'resolved': true,
        'correct': false,
        'reveal': {'word': 'cat'},
      },
    });
    expect(skipped?.resolved, isTrue);
    expect(skipped?.correct, isFalse);
    expect(skipped?.reveal['word'], 'cat');
    expect(GameAttempt.fromSkip({'item_type': 'skip_token'}), isNull);
  });
}
