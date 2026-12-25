import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:lexilingo_app/core/services/local_cache_service.dart';
import 'package:lexilingo_app/features/news/data/repositories/news_repository.dart';
import 'package:lexilingo_app/features/youtube/data/repositories/youtube_repository.dart';
import 'package:lexilingo_app/features/youtube/presentation/providers/youtube_provider.dart';

void main() {
  late LocalCacheService cache;
  late DateTime now;

  setUp(() {
    now = DateTime.utc(2026, 1, 1);
    cache = LocalCacheService.memory(now: () => now);
  });

  const page = 'news:articles:category:general:page:1';
  Future<Map<String, dynamic>?> read(
    Future<Map<String, dynamic>> Function() fetch, {
    String key = page,
    String type = 'news',
  }) => cache.getOrFetch(key: key, type: type, fetchFn: fetch);

  test('joined feed reads return independent nested JSON snapshots', () async {
    var calls = 0;
    Future<Map<String, dynamic>> fetch() async => {
      'items': [
        {'id': ++calls},
      ],
    };
    final first = read(fetch).then((data) {
      data!['items'][0]['id'] = -1;
      return data;
    });
    final results = await Future.wait([first, read(fetch), read(fetch)]);
    expect(calls, 1);
    results.first!['items'][0]['id'] = -1;
    expect(results[1]!['items'][0]['id'], 1);
    results[1]!['items'].clear();
    expect(results.last!['items'][0]['id'], 1);
    expect((await cache.get(page))['items'][0]['id'], 1);
  });

  test(
    'different pages, private reads and generated content stay separate',
    () async {
      var calls = 0;
      Future<Map<String, dynamic>> fetch() async => {'id': ++calls};
      final results = await Future.wait([
        read(fetch),
        read(fetch, key: 'news:articles:category:general:page:2'),
        for (final key in ['xp:learner', 'news:quiz:v3:id']) ...[
          read(fetch, key: key),
          read(fetch, key: key),
        ],
      ]);
      expect(results.map((r) => r!['id']).toSet(), hasLength(6));
    },
  );

  test(
    'concurrent full article POSTs do not share an in-flight response',
    () async {
      final methods = <String>[];
      final news = NewsRepository(
        cache: cache,
        client: MockClient((request) async {
          methods.add(request.method);
          return http.Response('{"content":"body"}', 200);
        }),
      );
      await Future.wait([
        for (var i = 0; i < 2; i++)
          news.getFullContent('https://example.test/a'),
      ]);
      expect(methods, ['POST', 'POST']);
    },
  );

  test('a late result cannot replace a refresh after invalidation', () async {
    final gate = Completer<Map<String, dynamic>>();
    final previous = read(() => gate.future);
    await cache.invalidate(page);
    final fresh = read(() async => {'id': 'new'});
    gate.complete({'id': 'old'});
    expect((await previous)!['id'], 'old');
    expect((await fresh)!['id'], 'new');
    expect((await cache.get(page))['id'], 'new');
  });

  test('a failed shared request releases its key for retry', () async {
    var calls = 0;
    Future<Map<String, dynamic>> fail() async {
      calls++;
      throw StateError('offline');
    }

    await expectLater(Future.wait([read(fail), read(fail)]), throwsStateError);
    expect(calls, 1);
    expect(await cache.get(page), isNull);
    expect(await read(() async => {'id': 2}), {'id': 2});
  });

  test(
    'a failed refresh can use the stale feed only during retention',
    () async {
      await cache.put(page, 'news', {'id': 1});
      now = now.add(const Duration(hours: 3));
      expect(await cache.isFresh(page, 'news'), isFalse);
      Future<Map<String, dynamic>> fail() async => throw StateError('offline');
      expect(await read(fail), {'id': 1});
      now = now.add(const Duration(hours: 1));
      await expectLater(read(fail), throwsStateError);
    },
  );

  const key = 'youtube:translate:bank:vi';
  const valid = '{"word":"bank","translation":"river bank"}';

  test(
    'HTTP failures and empty translations are retryable, successes cache',
    () async {
      final replies = [
        http.Response('{}', 503),
        http.Response('{"word":"bank","translation":""}', 200),
        http.Response(valid, 200),
      ];
      var calls = 0;
      final repo = YouTubeRepository(
        cache: cache,
        client: MockClient((_) async => replies[calls++]),
      );
      for (var i = 0; i < 2; i++) {
        expect((await repo.translateWord('bank')).hasContent, isFalse);
        expect(await cache.get(key), isNull);
      }
      expect((await repo.translateWord('bank')).translation, 'river bank');
      expect((await repo.translateWord('bank')).translation, 'river bank');
      expect(calls, 3);
    },
  );

  test('each sentence gets its own meaning', () async {
    final asked = <String?>[];
    final repo = YouTubeRepository(
      cache: cache,
      client: MockClient((request) async {
        final sentence = request.url.queryParameters['context'];
        asked.add(sentence);
        final meaning = sentence!.contains('river') ? 'shore' : 'money';
        return http.Response('{"word":"bank","translation":"$meaning"}', 200);
      }),
    );
    Future<String> look(String sentence) async =>
        (await repo.translateWord('bank', context: sentence)).translation;
    expect(await look('the river bank'), 'shore');
    expect(await look('my bank account'), 'money');
    expect(await look('The river  bank'), 'shore');
    expect(asked, ['the river bank', 'my bank account']);
  });

  test('a definition without a translation is shown but asked again', () async {
    final replies = [
      http.Response('{"word":"bank","translation":"","definition":"d"}', 200),
      http.Response(valid, 200),
    ];
    var calls = 0;
    final repo = YouTubeRepository(
      cache: cache,
      client: MockClient((_) async => replies[calls++]),
    );
    expect((await repo.translateWord('bank')).definition, 'd');
    expect((await repo.translateWord('bank')).translation, 'river bank');
  });

  test('an older cached placeholder is evicted on lookup', () async {
    await cache.put(key, 'dictionary', {'word': 'bank', 'translation': ''});
    final repo = YouTubeRepository(
      cache: cache,
      client: MockClient((_) async => http.Response(valid, 200)),
    );
    await repo.translateWord('bank');
    expect(await cache.get(key), isNull);
    expect((await repo.translateWord('bank')).translation, 'river bank');
  });

  test(
    'a translation survives a 503 after 31 days without extending its TTL',
    () async {
      var calls = 0;
      final repo = YouTubeRepository(
        cache: cache,
        client: MockClient(
          (_) async => ++calls == 1
              ? http.Response(valid, 200)
              : http.Response('{}', 503),
        ),
      );
      expect((await repo.translateWord('bank')).translation, 'river bank');
      now = now.add(const Duration(days: 31));
      expect((await repo.translateWord('bank')).translation, 'river bank');
      expect(calls, 2);
      expect(await cache.isFresh(key, 'dictionary'), isFalse);
      now = now.add(const Duration(days: 29));
      expect((await repo.translateWord('bank')).hasContent, isFalse);
      expect(await cache.get(key), isNull);
    },
  );

  test('an offline fallback does not hide recovery on the next tap', () async {
    await cache.put(key, 'dictionary', {'word': 'bank', 'translation': 'old'});
    now = now.add(const Duration(days: 31));
    var online = false;
    final provider = YouTubeProvider(
      repository: YouTubeRepository(
        cache: cache,
        client: MockClient(
          (_) async =>
              online ? http.Response(valid, 200) : http.Response('{}', 503),
        ),
      ),
    );
    addTearDown(provider.dispose);
    final old = await provider.translateWord('bank', videoId: 'v');
    expect(old.translation, 'old');
    expect(old.fromStaleCache, isTrue);
    online = true;
    final updated = await provider.translateWord('bank', videoId: 'v');
    expect(updated.translation, 'river bank');
    expect(updated.fromStaleCache, isFalse);
    expect(
      provider.translationHistoryFor('v').single.translation,
      'river bank',
    );
  });
}
