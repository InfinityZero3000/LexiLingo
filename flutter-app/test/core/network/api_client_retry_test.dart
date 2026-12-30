import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/network/network_info.dart';

class _Online implements NetworkInfo {
  @override
  Future<bool> get isConnected async => true;
}

ApiClient _client(List<int> statuses, List<String> calls) => ApiClient(
  baseUrl: 'http://x',
  networkInfo: _Online(),
  client: MockClient((request) async {
    calls.add(request.method);
    final status = statuses[calls.length - 1];
    return http.Response(status == 200 ? '{"data":{"ok":true}}' : '', status);
  }),
);

void main() {
  test('a read outlasts a short gateway outage', () async {
    final calls = <String>[];
    final result = await _client([502, 502, 502, 200], calls).get('/a');
    expect(result, {'ok': true});
    expect(calls.length, 4);
  });

  test('a repeatable write is retried only once', () async {
    final calls = <String>[];
    await expectLater(
      _client([502, 502, 502], calls).post('/mistakes'),
      throwsException,
    );
    expect(calls.length, 2);
  });

  // A lost response would otherwise charge, add a row or refuse a success.
  for (final path in [
    '/xp/award',
    '/gamification/shop/purchase',
    '/gamification/inventory/use',
    '/chat/messages',
    '/lexi/chat',
    '/lexi/sessions',
    '/topics/topic-sessions',
    '/topics/topic-sessions/s1/messages',
    '/vocabulary/decks?name=x',
    '/progress/streak/claim-daily-reward',
    '/an/endpoint/added/later',
  ]) {
    test('$path is never resent', () async {
      final calls = <String>[];
      await expectLater(_client([502, 200], calls).post(path), throwsException);
      expect(calls.length, 1);
    });
  }
}
