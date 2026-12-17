import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/core/navigation/token_routes.dart';
import 'package:lexilingo_app/core/navigation/word_link.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/network/network_info.dart';
import 'package:lexilingo_app/core/services/analytics_service.dart';
import 'package:lexilingo_app/core/services/progress_refresh_coordinator.dart';
import 'package:lexilingo_app/core/services/user_scope_service.dart';
import 'package:lexilingo_app/features/notifications/domain/entities/notification_entity.dart';
import 'package:lexilingo_app/features/recommendations/recommendation_section.dart';
import 'package:lexilingo_app/features/recommendations/recommendation_store.dart';
import 'package:lexilingo_app/features/vocabulary/data/datasources/vocabulary_remote_datasource.dart';
import 'package:lexilingo_app/features/vocabulary/data/repositories/vocabulary_repository_impl.dart';
import 'package:lexilingo_app/features/vocabulary/domain/repositories/vocabulary_repository.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/screens/word_of_day_screen.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _Online implements NetworkInfo {
  @override
  Future<bool> get isConnected async => true;
}

class _Translations extends AssetLoader {
  @override
  Future<Map<String, dynamic>> load(String path, Locale locale) async =>
      jsonDecode(File('$path/${locale.languageCode}.json').readAsStringSync());
}

Map<String, dynamic> _word(int i) => {
  'item_id': '00000000-0000-4000-8000-${i.toString().padLeft(12, '0')}',
  'item_type': 'vocab',
  'title': 'word $i',
  'description': 'definition $i',
  'recommendation_id': 'rec-$i',
  'level': 'B1',
  'difficulty_band': 'current',
  'reason_code': 'goal',
};

Map<String, dynamic> _feed({int start = 1}) => {
  'strategy_version': '2',
  'strategy': 'personalized',
  'items': [
    {
      ..._word(0),
      'payload': {'is_due': true},
    },
    for (int i = start; i <= start + 9; i++) _word(i),
  ],
};

http.Response _response(Object data, {int status = 200}) => http.Response(
  jsonEncode(data),
  status,
  headers: {'content-type': 'application/json'},
);

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late ProgressRefreshCoordinator session;
  late RecommendationStore store;
  late AnalyticsService analytics;
  late ApiClient api;
  late List<http.Request> requests;
  late Future<http.Response> Function(http.Request) respond;

  setUpAll(() async {
    SharedPreferences.setMockInitialValues({});
    await EasyLocalization.ensureInitialized();
    EasyLocalization.logger.enableLevels = [];
  });

  setUp(() {
    SharedPreferences.setMockInitialValues({'active_user_id': 'A'});
    session = ProgressRefreshCoordinator()..setSession('A');
    requests = [];
    respond = (request) async {
      switch (request.url.path) {
        case '/recommendations':
          return _response({'data': _feed()});
        case '/recommendations/feedback':
          return _response({
            'data': {'accepted': true},
          });
        case '/analytics/events':
          return _response({'accepted': 1}, status: 202);
        case '/vocabulary/collection':
          return _response({
            'id': 'entry',
            'user_id': 'A',
            'vocabulary_id': request.url.queryParameters['vocabulary_id'],
            'status': 'learning',
            'next_review_date': '2026-12-16',
            'added_at': '2026-12-15',
          });
        default:
          return _response({}, status: 404);
      }
    };
    api = ApiClient(
      baseUrl: 'http://test.local',
      networkInfo: _Online(),
      progressCoordinator: session,
      authHeaderProvider: () async {
        final body = base64Url.encode(
          utf8.encode(jsonEncode({'sub': session.sessionUserId})),
        );
        return {'Authorization': 'Bearer header.$body.signature'};
      },
      client: MockClient((request) async {
        requests.add(request);
        return respond(request);
      }),
    );
    store = RecommendationStore(api, session);
    analytics = AnalyticsService(
      apiClient: api,
      flushInterval: const Duration(hours: 1),
      batchSize: 20,
    );
    sl.registerSingleton<RecommendationStore>(store);
    sl.registerSingleton<AnalyticsService>(analytics);
    sl.registerSingleton<VocabularyRepository>(
      VocabularyRepositoryImpl(
        remoteDataSource: VocabularyRemoteDataSourceImpl(apiClient: api),
      ),
    );
  });

  tearDown(() async {
    store.dispose();
    analytics.dispose();
    session.dispose();
    api.close();
    await sl.reset();
  });

  Future<void> mount(
    WidgetTester tester,
    Widget child, {
    String locale = 'en',
  }) async {
    tester.view.physicalSize = const Size(390, 720);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(
      EasyLocalization(
        supportedLocales: [Locale(locale)],
        startLocale: Locale(locale),
        saveLocale: false,
        path: 'assets/i18n',
        assetLoader: _Translations(),
        child: Builder(
          builder: (context) => MaterialApp(
            locale: context.locale,
            supportedLocales: context.supportedLocales,
            localizationsDelegates: context.localizationDelegates,
            onGenerateRoute: (settings) => queryRoute(settings, {
              dailyWordPath: (_) => const WordOfDayScreen(),
            }),
            home: Scaffold(body: SingleChildScrollView(child: child)),
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();
  }

  Iterable<Map> interactions() => requests
      .where((r) => r.url.path == '/analytics/events')
      .expand((r) => (jsonDecode(r.body)['events'] as List).cast<Map>())
      .map((event) => event['properties'] as Map);

  testWidgets(
    'library discovery keeps review separate, saves and persists known and skip once',
    (tester) async {
      await mount(
        tester,
        const RecommendationSection(RecSurface.vocab, launcher: true),
      );
      await tester.tap(find.byKey(const Key('recommended-words')));
      await tester.pumpAndSettle();
      expect(find.text('word 0'), findsNothing);
      expect(find.text('word 10'), findsOneWidget);
      expect(requests.single.url.queryParameters, {
        'surface': 'vocab',
        'limit': '10',
      });
      await analytics.flush();
      final initial = interactions().toList();
      expect(initial.length, inInclusiveRange(1, 5));
      expect(initial.first, containsPair('recommendation_id', 'rec-1'));
      expect(initial.first, containsPair('strategy_version', '2'));
      expect(initial.first, containsPair('surface', 'vocab'));
      expect(initial.first, containsPair('position', 2));
      await tester.tap(find.text('Save').first);
      await tester.pumpAndSettle();
      expect(find.text('word 1'), findsNothing);
      expect(
        requests
            .singleWhere((r) => r.url.path == '/vocabulary/collection')
            .url
            .queryParameters['vocabulary_id'],
        _word(1)['item_id'],
      );
      await tester.tap(find.text('Already know').first);
      await tester.pumpAndSettle();
      await tester.tap(find.text('Skip').first);
      await tester.pumpAndSettle();
      expect(find.text('word 2'), findsNothing);
      expect(find.text('word 3'), findsNothing);
      final choices = requests
          .where((r) => r.url.path == '/recommendations/feedback')
          .map((r) => jsonDecode(r.body));
      expect(choices.map((c) => c['action']), ['known', 'skip']);
      expect(choices.map((c) => c['recommendation_id']), ['rec-2', 'rec-3']);
      await analytics.flush();
      expect(interactions().where((i) => i['action'] == 'save'), hasLength(1));
      expect(
        interactions().where(
          (i) =>
              i['action'] == 'impression' && i['recommendation_id'] == 'rec-1',
        ),
        hasLength(1),
      );
    },
  );

  testWidgets('failure keeps the card and retry reuses the event id', (
    tester,
  ) async {
    final normal = respond;
    var fail = true;
    respond = (request) async => fail && request.url.path.endsWith('/feedback')
        ? _response({}, status: 400)
        : normal(request);
    await mount(
      tester,
      const RecommendationSection(RecSurface.vocab),
      locale: 'vi',
    );
    await tester.tap(find.text('Đã biết').first);
    await tester.pumpAndSettle();
    expect(find.text('word 1'), findsOneWidget);
    fail = false;
    await tester.tap(find.text('Đã biết').first);
    await tester.pumpAndSettle();
    expect(find.text('word 1'), findsNothing);
    final calls = requests
        .where((r) => r.url.path.endsWith('/feedback'))
        .toList();
    await analytics.flush();
    expect(calls, hasLength(2));
    expect(
      jsonDecode(calls.first.body)['event_id'],
      jsonDecode(calls.last.body)['event_id'],
    );
  });

  test(
    'late requests, pending analytics and cache cannot cross accounts',
    () async {
      await store.load(RecSurface.vocab);
      await store.load(RecSurface.vocab);
      expect(requests, hasLength(1));
      final old = store.feed(RecSurface.vocab)!.items.first;
      store.impression(old);
      final started = Completer<void>();
      final lateResponse = Completer<http.Response>();
      respond = (request) async {
        started.complete();
        return lateResponse.future;
      };
      final waiting = store.load(RecSurface.home);
      await started.future;
      session.setSession('B');
      await UserScopeService.setActiveUserId('B');
      expect(store.feed(RecSurface.vocab), isNull);
      await analytics.flush();
      expect(interactions(), isEmpty);
      respond = (r) async => _response({'data': _feed(start: 21)});
      await store.load(RecSurface.home);
      lateResponse.complete(_response({'data': _feed()}));
      await waiting;
      expect(store.feed(RecSurface.home)!.items.last.title, 'word 29');
      expect(store.failed(RecSurface.home), isFalse);
      expect(store.contains(old), isFalse);
    },
  );

  testWidgets('disabled discovery hides the launcher and path', (tester) async {
    respond = (r) async => _response({
      'data': {'strategy': 'legacy', 'enabled': false},
    });
    await mount(
      tester,
      const Column(
        children: [
          RecommendationSection(RecSurface.vocab, launcher: true),
          RecommendationSection(RecSurface.path),
        ],
      ),
    );
    expect(find.byKey(const Key('recommended-words')), findsNothing);
    expect(find.text('Your next steps'), findsNothing);
  });

  testWidgets(
    'path shows current lesson and next course with localized reasons',
    (tester) async {
      respond = (r) async => _response({
        'data': {
          'enabled': true,
          'current_lesson': {
            ..._word(1),
            'title': 'Lesson',
            'item_type': 'lesson',
            'payload': {'course_id': 'my-course'},
          },
          'next_course': {
            ..._word(2),
            'title': 'Course',
            'item_type': 'course',
          },
          'weak_skills': ['speaking'],
        },
      });
      await mount(
        tester,
        const RecommendationSection(RecSurface.path, courseId: 'my-course'),
      );
      expect(find.text('Lesson'), findsOneWidget);
      expect(find.text('Course'), findsOneWidget);
      expect(find.textContaining('Fits your learning goal'), findsNWidgets(2));
      expect(requests.single.url.path, '/recommendations/learning-path');
      await analytics.flush();
    },
  );

  testWidgets(
    'daily word push opens its exact word even after the daily selection changes',
    (tester) async {
      final id = _word(1)['item_id'];
      final notification = NotificationEntity.fromFcm(
        id: 'n',
        title: 'Today',
        body: 'word',
        data: {
          'type': 'word_of_day',
          'route': dailyWordPath,
          'vocabulary_id': id,
        },
      );
      respond = (r) async => _response({
        'id': id,
        'word': 'persevere',
        'definition': 'keep trying',
        'part_of_speech': 'verb',
        'difficulty_level': 'B1',
        'created_at': '2026-12-15',
      });
      await mount(
        tester,
        Builder(
          builder: (context) => TextButton(
            onPressed: () =>
                Navigator.of(context).pushNamed(notification.destinationRoute!),
            child: const Text('push'),
          ),
        ),
      );
      await tester.tap(find.text('push'));
      await tester.pumpAndSettle();
      expect(requests.single.url.path, '/vocabulary/items/$id');
      expect(find.text('persevere'), findsOneWidget);
      expect(dailyWordRoute('../invalid'), dailyWordPath);
    },
  );

  test(
    'an empty personalized selection does not show a previously dismissed public word',
    () async {
      respond = (r) async => _response({}, status: 404);
      final result = await sl<VocabularyRepository>().getWordOfDay();
      expect(result.isLeft(), isTrue);
      expect(requests.single.url.path, '/vocabulary/word-of-day/me');
    },
  );

  testWidgets(
    'offline suggestions retry without replacing the surrounding page',
    (tester) async {
      final normal = respond;
      respond = (_) async => _response({}, status: 400);
      await mount(tester, const RecommendationSection(RecSurface.home));
      expect(find.textContaining('Retry'), findsOneWidget);
      respond = normal;
      await tester.tap(find.textContaining('Retry'));
      await tester.pumpAndSettle();
      expect(find.text('word 0'), findsOneWidget);
      await tester.tap(find.byIcon(Icons.chevron_right));
      await tester.pumpAndSettle();
      expect(find.text('word 1'), findsOneWidget);
      await tester.tap(find.byIcon(Icons.chevron_left));
      await tester.pumpAndSettle();
      await analytics.flush();
      expect(interactions().map((i) => i['recommendation_id']), [
        'rec-0',
        'rec-1',
      ]);
    },
  );

  test('a concurrent refresh cannot resurrect a dismissed word', () async {
    await store.load(RecSurface.vocab);
    final word = store.feed(RecSurface.vocab)!.items.first;
    final normal = respond;
    final lateResponse = Completer<http.Response>();
    respond = (request) async => request.url.path == '/recommendations'
        ? lateResponse.future
        : normal(request);
    final loading = store.load(RecSurface.home);
    await store.feedback(word, WordFeedback.skip);
    lateResponse.complete(_response({'data': _feed()}));
    await loading;
    expect(
      store.feed(RecSurface.home)!.items.map((i) => i.id),
      isNot(contains(word.id)),
    );
  });

  testWidgets('empty courses can be refreshed and exclude unrelated words', (
    tester,
  ) async {
    var empty = true;
    respond = (r) async => _response({
      'data': {
        'strategy': 'local',
        'items': [
          _word(1),
          if (!empty) {..._word(2), 'item_type': 'course', 'title': 'Fluency'},
        ],
      },
    });
    await mount(tester, const RecommendationSection(RecSurface.course));
    expect(find.text('word 1'), findsNothing);
    expect(find.textContaining('Refresh'), findsOneWidget);
    empty = false;
    await tester.tap(find.textContaining('Refresh'));
    await tester.pumpAndSettle();
    expect(find.text('Fluency'), findsOneWidget);
    await analytics.flush();
  });

  testWidgets(
    'opening a fresh word resolves detail and records a single open',
    (tester) async {
      final normal = respond;
      respond = (request) async =>
          request.url.path.startsWith('/vocabulary/items/')
          ? _response({
              'id': _word(1)['item_id'],
              'word': 'word 1',
              'definition': 'definition 1',
              'part_of_speech': 'noun',
              'difficulty_level': 'B1',
              'created_at': '2026-12-15',
            })
          : normal(request);
      await mount(tester, const RecommendationSection(RecSurface.vocab));
      await tester.tap(find.text('word 1'));
      await tester.pumpAndSettle();
      expect(
        requests.where(
          (r) => r.url.path == '/vocabulary/items/${_word(1)['item_id']}',
        ),
        hasLength(1),
      );
      expect(find.byType(DraggableScrollableSheet), findsOneWidget);
      await analytics.flush();
      expect(
        interactions().singleWhere(
          (i) => i['action'] == 'open',
        )['recommendation_id'],
        'rec-1',
      );
    },
  );

  for (final reload in [false, true]) {
    test(
      'progress change discards delayed recommendations (explicit reload: $reload)',
      () async {
        final started = Completer<void>();
        final delayed = Completer<http.Response>();
        var calls = 0;
        // Keep transport retries out of this test. The store must enforce
        // revision ownership even after the client has checked a response.
        final client = ApiClient(
          baseUrl: 'http://test.local',
          networkInfo: _Online(),
          client: MockClient((request) async {
            if (++calls == 1) {
              started.complete();
              return delayed.future;
            }
            return _response({'data': _feed(start: 21)});
          }),
        );
        final cache = RecommendationStore(client, session);
        addTearDown(() {
          cache.dispose();
          client.close();
        });
        final old = cache.load(RecSurface.vocab);
        await started.future;
        session.mutationCommitted(sessionEpoch: session.sessionEpoch);
        if (reload) {
          await Future.wait([
            cache.load(RecSurface.vocab),
            cache.load(RecSurface.vocab),
          ]);
          expect(cache.feed(RecSurface.vocab)!.items.first.title, 'word 21');
        }
        delayed.complete(_response({'data': _feed()}));
        await old;
        expect(cache.feed(RecSurface.vocab)!.items.first.title, 'word 21');
        expect(cache.failed(RecSurface.vocab), isFalse);
        await cache.load(RecSurface.vocab);
        expect(calls, 2);
      },
    );
  }
}
