import 'dart:async';
import 'dart:convert';

import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:just_audio/just_audio.dart' show PlayerState;
import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/core/services/local_cache_service.dart';
import 'package:lexilingo_app/core/services/notification_service.dart';
import 'package:lexilingo_app/core/services/podcast_audio_handler.dart';
import 'package:lexilingo_app/core/services/ram_cache.dart';
import 'package:lexilingo_app/features/podcast/domain/entities/podcast_entities.dart';
import 'package:lexilingo_app/features/podcast/presentation/screens/podcast_player_screen.dart';
import 'package:lexilingo_app/features/podcast/presentation/widgets/audio_player_controls.dart';
import 'package:lexilingo_app/features/podcast/presentation/widgets/player_header.dart';
import 'package:lexilingo_app/features/youtube/data/repositories/youtube_repository.dart';
import 'package:lexilingo_app/features/youtube/domain/entities/youtube_entities.dart';
import 'package:lexilingo_app/features/youtube/presentation/providers/youtube_provider.dart';
import 'package:timezone/timezone.dart' as tz;

class _Dictionary extends Fake implements YouTubeRepository {
  int reads = 0;
  @override
  Future<WordTranslation> translateWord(
    String word, {
    String lang = 'vi',
    String context = '',
  }) async {
    reads++;
    return WordTranslation(word: word, translation: 'meaning');
  }
}

class _Player extends Fake implements PodcastAudioHandler {
  final positions = StreamController<Duration>.broadcast(sync: true);
  @override
  Stream<Duration> get positionStream => positions.stream;
  @override
  Stream<Duration?> get durationStream =>
      Stream.value(const Duration(minutes: 6));
  @override
  Stream<PlayerState> get playerStateStream => const Stream.empty();
  @override
  Stream<int?> get sleepTimerSecondsStream => const Stream.empty();
  @override
  int? get sleepTimerSecondsRemaining => null;
  @override
  double get speed => 1;
  @override
  bool get playing => true;
  @override
  Duration get currentPosition => Duration.zero;
  @override
  Future<bool> setEpisode(
    PodcastEpisode episode, {
    String podcastTitle = '',
    String artworkUrl = '',
  }) async => false;
}

void report(Map<String, int> values) =>
    debugPrintSynchronously('runtime-metric ${jsonEncode(values)}');

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  EasyLocalization.logger.enableLevels = [];
  test('notification bootstrap needs no regional database', () async {
    debugDefaultTargetPlatformOverride = TargetPlatform.android;
    AndroidFlutterLocalNotificationsPlugin.registerWith();
    const channel = MethodChannel('dexterous.com/flutter/local_notifications');
    final messenger =
        TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
    addTearDown(() {
      messenger.setMockMethodCallHandler(channel, null);
      debugDefaultTargetPlatformOverride = null;
    });
    final calls = <String>[];
    messenger.setMockMethodCallHandler(channel, (call) async {
      calls.add(call.method);
      return call.method == 'initialize' ? true : null;
    });
    final stopwatch = Stopwatch()..start();
    await NotificationService().ensureInitialized();
    stopwatch.stop();
    final zones = tz.timeZoneDatabase.locations.length;
    report({
      'zones': zones,
      'notificationInitUs': stopwatch.elapsedMicroseconds,
    });
    expect(calls, contains('getNotificationAppLaunchDetails'));
    expect(zones, 0);
  });

  test('warm cache reads and bounded session lookups', () async {
    final cache = RamCache<int>(maxEntries: 256, maxBytes: 4096);
    final keys = List.generate(256, (i) => 'key-$i');
    for (var i = 0; i < keys.length; i++) {
      cache.put(
        keys[i],
        i,
        sizeBytes: 16,
        retention: const Duration(minutes: 1),
      );
    }
    int exercise(int count) {
      var sum = 0;
      for (var i = 0; i < count; i++) {
        sum += cache.get(keys[i % 256])!;
      }
      return sum;
    }

    exercise(1024);
    final sw = Stopwatch()..start();
    final sum = exercise(25600);
    sw.stop();
    expect(sum, 3264000);
    final repo = _Dictionary();
    final provider = YouTubeProvider(repository: repo);
    addTearDown(provider.dispose);
    for (var i = 0; i < 1000; i++) {
      await provider.translateWord('term-$i');
    }
    final cold = repo.reads;
    for (var i = 999; i >= 0; i--) {
      await provider.translateWord('term-$i');
    }
    final hits = 1000 - (repo.reads - cold);
    report({
      'cacheReadUs': sw.elapsedMicroseconds,
      'residentTranslations': hits,
    });
    expect(hits, 256);
  });

  testWidgets('playback ticks update controls without rebuilding artwork', (
    tester,
  ) async {
    final player = _Player();
    sl.registerSingleton<PodcastAudioHandler>(player);
    addTearDown(() async {
      await sl.unregister<PodcastAudioHandler>();
      await player.positions.close();
    });
    await tester.pumpWidget(
      const MaterialApp(
        home: PodcastPlayerScreen(
          episode: PodcastEpisode(
            guid: 'one',
            title: 'Title',
            audioUrl: 'https://example.test/audio',
            durationSeconds: 360,
            feedUrl: 'feed://one',
          ),
          artworkUrl: '',
        ),
      ),
    );
    await tester.pumpAndSettle();
    PlayerHeader header() =>
        tester.widget<PlayerHeader>(find.byType(PlayerHeader));
    var previous = header();
    var replacements = 0;
    final sw = Stopwatch()..start();
    for (var i = 1; i <= 60; i++) {
      player.positions.add(Duration(seconds: i));
      await tester.pump(const Duration(seconds: 1));
      final next = header();
      if (!identical(previous, next)) replacements++;
      previous = next;
    }
    sw.stop();
    report({'headerUpdates': replacements, 'pumpUs': sw.elapsedMicroseconds});
    expect(
      tester
          .widget<AudioPlayerControls>(find.byType(AudioPlayerControls))
          .position,
      const Duration(minutes: 1),
    );
    await tester.pumpWidget(const SizedBox.shrink());
    expect(player.positions.hasListener, isFalse);
    expect(replacements, 0);
  });

  test('simultaneous caption taps share the same read', () async {
    final repo = _Dictionary();
    final provider = YouTubeProvider(repository: repo);
    addTearDown(provider.dispose);
    final results = await Future.wait(
      List.generate(
        20,
        (i) => provider.translateWord(
          'word',
          videoId: 'v$i',
          contextSentence: 'A word.',
        ),
      ),
    );
    expect(results, everyElement(isA<WordTranslation>()));
    for (var i = 0; i < 20; i++) {
      expect(
        provider.translationHistoryFor('v$i').single.contextSentence,
        'A word.',
      );
    }
    report({'dictionaryReads': repo.reads});
    expect(repo.reads, 1);
  });

  test('public feed cold misses share a fetch per key', () async {
    final cache = LocalCacheService.memory();
    var calls = 0;
    final feeds = [
      ('news', 'news:categories'),
      ('podcast', 'podcast:episodes:feed:20'),
      ('book', 'books:recommended:all'),
      ('youtube', 'youtube:captions:v2:vid:en'),
    ];
    final results = await Future.wait([
      for (final (type, key) in feeds)
        for (var i = 0; i < 10; i++)
          cache.getOrFetch(
            key: key,
            type: type,
            fetchFn: () async {
              calls++;
              return {'key': key};
            },
          ),
    ]);
    expect(
      results.map((item) => item!['key']).toSet(),
      feeds.map((e) => e.$2).toSet(),
    );
    report({'feedFetches': calls});
    expect(calls, feeds.length);
  });
}
