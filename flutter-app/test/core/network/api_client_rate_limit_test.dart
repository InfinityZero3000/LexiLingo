import 'dart:async';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/error/exceptions.dart';
import 'package:lexilingo_app/core/error/failure_mapper.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/core/services/progress_refresh_coordinator.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/network/network_info.dart';
import 'package:lexilingo_app/core/network/response_models.dart';

class _Online implements NetworkInfo {
  @override
  Future<bool> get isConnected async => true;
}

const _limited =
    '''{"error":{"code":"RATE_LIMITED","message":"Too many requests. Please try again later.","details":{"retry_after_seconds":60}},"meta":{"request_id":"test","timestamp":"2026-12-04T00:00:00Z"}}''';
void main() {
  test(
    'old-session 429 cannot impose a cooldown on the next account',
    () async {
      final coordinator = ProgressRefreshCoordinator()..setSession('old');
      final pending = Completer<http.Response>();
      final started = Completer<void>();
      var calls = 0;
      final client = ApiClient(
        baseUrl: 'https://api.example.test',
        networkInfo: _Online(),
        progressCoordinator: coordinator,
        client: MockClient((_) async {
          calls++;
          if (calls == 1) {
            started.complete();
            return pending.future;
          }
          return http.Response('{"data":{"ok":true}}', 200);
        }),
      );
      final first = client.get('/courses');
      final rejected = expectLater(
        first,
        throwsA(isA<UnauthorizedException>()),
      );
      await started.future;
      coordinator.setSession('new');
      pending.complete(
        http.Response(_limited, 429, headers: {'retry-after': '60'}),
      );
      await rejected;
      expect(await client.get('/courses'), {'ok': true});
      expect(calls, 2);
      client.close();
      coordinator.dispose();
    },
  );

  test(
    'read retry taps honor Retry-After across tabs and resume on expiry',
    () async {
      var now = DateTime.utc(2026, 12, 4);
      final calls = <String>[];
      final client = ApiClient(
        baseUrl: 'https://api.example.test',
        networkInfo: _Online(),
        now: () => now,
        client: MockClient((request) async {
          calls.add(request.url.path);
          if (calls.length == 1) {
            return http.Response(_limited, 429, headers: {'retry-after': '12'});
          }
          return http.Response('{"data":{"ok":true}}', 200);
        }),
      );
      final rateLimited = throwsA(
        isA<ApiErrorException>().having((e) => e.code, 'code', 'RATE_LIMITED'),
      );
      await expectLater(client.get('/courses'), rateLimited);
      now = now.add(const Duration(seconds: 11));
      await expectLater(client.get('/courses'), rateLimited);
      await expectLater(client.get('/xp/profile'), rateLimited);
      expect(calls, ['/courses']);
      now = now.add(const Duration(seconds: 1));
      expect(await client.get('/courses'), {'ok': true});
      expect(calls, ['/courses', '/courses']);
      client.close();
    },
  );
  test(
    'read cooldown leaves writes and other API origins independent',
    () async {
      final calls = <String>[];
      final client = ApiClient(
        baseUrl: 'https://api.example.test',
        networkInfo: _Online(),
        client: MockClient((request) async {
          calls.add('${request.method} ${request.url.host}${request.url.path}');
          if (calls.length == 1) return http.Response(_limited, 429);
          return http.Response('{"data":{"ok":true}}', 200);
        }),
      );
      await expectLater(
        client.get('/courses'),
        throwsA(isA<ApiErrorException>()),
      );
      expect(await client.post('/auth/login'), {'ok': true});
      expect(await client.get('https://other.example.test/catalog'), {
        'ok': true,
      });
      expect(calls.length, 3);
      client.close();
    },
  );
  test('missing or malformed Retry-After uses a 60-second cooldown', () async {
    for (final retryAfter in <String?>[null, 'invalid']) {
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
                  _limited,
                  429,
                  headers: {if (retryAfter != null) 'retry-after': retryAfter},
                )
              : http.Response('{"data":{"ok":true}}', 200);
        }),
      );
      await expectLater(
        client.get('/courses'),
        throwsA(isA<ApiErrorException>()),
      );
      now = now.add(const Duration(seconds: 59));
      await expectLater(
        client.get('/courses'),
        throwsA(isA<ApiErrorException>()),
      );
      expect(calls, 1);
      now = now.add(const Duration(seconds: 1));
      expect(await client.get('/courses'), {'ok': true});
      client.close();
    }
  });

  group('ai-service 429 (FastAPI detail body)', () {
    const freeCap =
        '{"detail":{"message":"Free daily AI chat limit reached","reason":"free_daily_limit","rpd_limit":30,"retry_after":7000}}';
    const abuse = '{"detail":{"message":"AI request quota exceeded"}}';

    ApiClient clientAnswering(String body) => ApiClient(
      baseUrl: 'https://ai.example.test',
      networkInfo: _Online(),
      client: MockClient((_) async => http.Response(body, 429)),
    );

    test('a POST keeps the reason and still reads as status 429', () async {
      final client = clientAnswering(freeCap);
      addTearDown(client.close);
      await expectLater(
        client.post('/lexi/chat', body: {'message': 'hi'}),
        throwsA(
          isA<RateLimitedException>()
              .having((e) => e.isFreeChatLimit, 'isFreeChatLimit', isTrue)
              .having((e) => e.retryAfterSeconds, 'retryAfterSeconds', 7000)
              .having((e) => e.message, 'message', contains('status 429')),
        ),
      );
    });

    test('an SSE POST keeps the reason too', () async {
      final client = clientAnswering(freeCap);
      addTearDown(client.close);
      await expectLater(
        client.postStream('/lexi/stream', body: {'message': 'hi'}).drain<void>(),
        throwsA(
          isA<RateLimitedException>().having(
            (e) => e.isFreeChatLimit,
            'isFreeChatLimit',
            isTrue,
          ),
        ),
      );
    });

    test('maps to FreeChatLimitFailure only for the Free cap', () async {
      final client = clientAnswering(abuse);
      addTearDown(client.close);
      Object? error;
      try {
        await client.post('/chat/messages', body: {'message': 'hi'});
      } catch (e) {
        error = e;
      }
      expect(error, isA<RateLimitedException>());
      final failure = mapFailure(error!);
      expect(failure, isA<RateLimitFailure>());
      expect(failure, isNot(isA<FreeChatLimitFailure>()));
      expect(
        mapFailure(
          const RateLimitedException('x', reason: kFreeChatLimitReason),
        ),
        isA<FreeChatLimitFailure>(),
      );
    });
  });
}
