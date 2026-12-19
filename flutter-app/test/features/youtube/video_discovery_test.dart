import 'dart:async';
import 'dart:convert';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'dart:math';

import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/youtube/domain/services/playback_progress.dart';
import 'package:lexilingo_app/core/services/user_scope_service.dart';
import 'package:lexilingo_app/features/youtube/data/repositories/youtube_repository.dart';
import 'package:lexilingo_app/features/youtube/domain/entities/youtube_entities.dart';
import 'package:lexilingo_app/features/youtube/domain/services/video_discovery.dart';
import 'package:lexilingo_app/features/youtube/presentation/providers/youtube_provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

YouTubeVideo _video(
  String id, {
  String? title,
  String? channel,
  String level = '',
}) => YouTubeVideo(
  videoId: id,
  title: title ?? 'Video $id',
  description: '',
  channelTitle: channel ?? id,
  channelId: channel ?? id,
  publishedAt: '',
  thumbnailUrl: '',
  cefrLevel: level,
);

class _Repo extends Fake implements YouTubeRepository {
  @override
  List<YouTubeVideo> get fallbackVideos => const [];
  @override
  String? get discoveryStatus => null;
  int calls = 0;
  bool offline = false;
  bool popularOnly = false;
  Completer<void>? pause;
  final started = Completer<void>();

  @override
  Future<List<YouTubeVideo>> discoveryVideos() async {
    calls++;
    if (!started.isCompleted) started.complete();
    if (pause != null) await pause!.future;
    if (offline) throw StateError('offline');
    return [
      _video('hot'),
      if (!popularOnly) ...[
        _video('seen'),
        _video('skip'),
        _video('one'),
        _video('two'),
      ],
    ];
  }
}

class _DelayedChannelRepo extends YouTubeRepository {
  final gate = Completer<YouTubeSearchResult>();
  @override
  Future<YouTubeSearchResult> getChannelVideos(
    String channelId, {
    int maxResults = 10,
    String? pageToken,
  }) => gate.future;
  @override
  Future<List<YouTubeChannel>> getCuratedChannels({String? category}) async =>
      [];
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late _Repo repo;
  late YouTubeProvider provider;
  setUp(() async {
    SharedPreferences.setMockInitialValues({});
    await UserScopeService.setActiveUserId('learner');
    repo = _Repo();
    provider = YouTubeProvider(repository: repo, random: Random(12));
  });
  tearDown(() => provider.dispose());

  test(
    'matching study and level candidates outrank unrelated advanced material',
    () {
      final discovery = VideoDiscovery(
        random: Random(4),
        level: 'a2',
        history: [],
        saved: [],
        completion: {},
        studyTerms: ['airport hotel'],
      );
      expect(discovery.preferredTopic(), 'conversation');
      final ranked = discovery.rank(
        videos: [
          for (var i = 0; i < 12; i++) _video('advanced$i', level: 'C2'),
          for (var i = 0; i < 3; i++)
            _video('match$i', title: 'Airport hotel', level: 'A2'),
        ],
        previous: [],
      );
      expect(ranked.first.videoId, startsWith('match'));
    },
  );

  test('caps the feed and channel repetition across overlapping pools', () {
    final discovery = VideoDiscovery(
      random: Random(9),
      level: '',
      history: [_video('seen')],
      saved: [],
      completion: {},
      studyTerms: [],
    );
    final pool = [
      _video('seen'),
      _video(''),
      _video('invalid', title: ' '),
      for (var i = 0; i < 50; i++) _video('v$i', channel: 'channel${i % 9}'),
    ];
    final ranked = discovery.rank(videos: [...pool, ...pool], previous: []);
    final ids = ranked.map((v) => v.videoId).toSet();
    expect(ranked, hasLength(20));
    expect(ids, hasLength(20));
    expect(ids.intersection({'seen', '', 'invalid'}), isEmpty);
    for (final v in ranked) {
      expect(
        ranked.where((x) => x.channelId == v.channelId).length,
        lessThanOrEqualTo(3),
      );
    }
  });

  test(
    'restores completion, excludes history and skipped videos and rotates the lead',
    () async {
      final first = YouTubeProvider(repository: repo);
      await first.addToHistory(
        _video('seen', title: 'pronunciation'),
        fraction: 1,
      );
      await first.addToHistory(
        _video('short', title: 'grammar'),
        fraction: .05,
      );
      first.dispose();
      provider.skipVideo('skip');
      Future<void> load() => provider.loadRecommendations(
        level: 'B1',
        studyTerms: ['privateword'],
      );
      await load();
      expect(repo.calls, 1);
      final restored = VideoDiscovery(
        random: Random(2),
        level: 'B1',
        history: provider.watchHistory,
        saved: [],
        completion: {'seen': 1, 'short': .05},
        studyTerms: [],
      );
      expect(restored.preferredTopic(), 'pronunciation');
      expect(
        provider.recommendedVideos.map((v) => v.videoId),
        unorderedEquals(['one', 'two', 'hot']),
      );
      final lead = provider.recommendedVideos.first.videoId;
      await load();
      expect(provider.recommendedVideos.first.videoId, isNot(lead));
      expect(repo.calls, 2);
    },
  );

  test(
    'one successful pool is usable and total failure keeps eligible results',
    () async {
      repo.popularOnly = true;
      await provider.loadRecommendations();
      expect(provider.recommendedVideos.single.videoId, 'hot');
      expect(provider.recommendationError, isNull);
      repo.offline = true;
      await provider.loadRecommendations();
      expect(provider.recommendationError, contains('offline'));
      expect(provider.isLoadingRecommendations, isFalse);
      expect(provider.recommendedVideos.single.videoId, 'hot');
      provider.skipVideo('hot');
      await provider.loadRecommendations();
      expect(provider.recommendedVideos, isEmpty);
    },
  );

  test('brief visits do not count and longer playback reports progress', () {
    final view = PlaybackProgress();
    expect(view.advance(0, 40000), isFalse);
    expect(view.isSkip, isFalse);
    expect(view.advance(1000, 40000), isFalse);
    expect(view.isSkip, isTrue);
    expect(view.advance(9000, 40000), isTrue);
    expect(view.isSkip, isFalse);
    expect(view.fraction, .25);
    expect(view.advance(500, 40000), isFalse);
    expect(view.advance(9500, 40000), isTrue);
    expect(view.fraction, .5);
    expect(PlaybackProgress().advance(3000, 6000), isTrue);
  });

  test(
    'concurrent refreshes share requests and honor new skips and watches',
    () async {
      repo.pause = Completer<void>();
      final first = provider.loadRecommendations();
      await repo.started.future;
      final second = provider.loadRecommendations();
      await provider.addToHistory(_video('seen'));
      provider.skipVideo('skip');
      repo.pause!.complete();
      await Future.wait([first, second]);
      expect(repo.calls, 1);
      expect(
        provider.recommendedVideos.map((v) => v.videoId),
        unorderedEquals(['hot', 'one', 'two']),
      );
    },
  );

  test(
    'a saved topic shapes discovery without remote keyword searches',
    () async {
      await provider.saveVideo(_video('saved', title: 'Grammar tenses'));
      final discovery = VideoDiscovery(
        random: Random(4),
        level: 'B1',
        studyTerms: [],
        history: [],
        saved: provider.savedVideos,
        completion: {},
      );
      expect(discovery.preferredTopic(), 'grammar');
    },
  );

  test(
    'opening, refreshing and filtering channels use one shared read',
    () async {
      final urls = <Uri>[];
      final repository = YouTubeRepository(
        client: MockClient((request) async {
          urls.add(request.url);
          return http.Response(
            jsonEncode({
              'channels': [
                {'id': 'c', 'category': 'academic'},
              ],
              'videos': [_video('a').toJson(), _video('b').toJson()],
            }),
            200,
          );
        }),
      );
      final learner = YouTubeProvider(repository: repository);
      addTearDown(learner.dispose);
      await Future.wait([
        learner.loadChannels(),
        learner.loadRecommendations(level: 'A2', studyTerms: ['secret']),
      ]);
      expect(learner.recommendedVideos, hasLength(2));
      final lead = learner.recommendedVideos.first.videoId;
      await learner.loadRecommendations();
      await learner.loadChannels(category: 'academic');
      expect(learner.channels.single.id, 'c');
      expect(learner.recommendedVideos.first.videoId, isNot(lead));
      expect(urls.single.path, endsWith('/youtube/discovery'));
      expect(urls.single.query, isEmpty);
    },
  );

  test(
    'empty worker snapshot exposes fallback without personalizing it and retry refreshes',
    () async {
      var calls = 0;
      final repository = YouTubeRepository(
        client: MockClient((_) async {
          calls++;
          return http.Response(
            jsonEncode({
              'channels': [
                {'id': 'c', 'category': 'academic'},
              ],
              'status': calls == 1 ? 'unavailable' : 'ready',
              'videos': calls == 1 ? [] : [_video('verified').toJson()],
              'fallback_videos': calls == 1 ? [_video('cached').toJson()] : [],
            }),
            200,
          );
        }),
      );
      final learner = YouTubeProvider(repository: repository);
      addTearDown(learner.dispose);
      await Future.wait([
        learner.loadChannels(),
        learner.loadRecommendations(),
      ]);
      expect(calls, 1);
      expect(learner.recommendedVideos, isEmpty);
      expect(learner.recommendationError, contains('503'));
      expect(learner.fallbackVideos.single.videoId, 'cached');
      learner.invalidateDiscovery();
      await Future.wait([
        learner.loadChannels(),
        learner.loadRecommendations(),
      ]);
      expect(calls, 2);
      expect(learner.recommendationError, isNull);
      expect(learner.fallbackVideos, isEmpty);
      expect(learner.recommendedVideos.single.videoId, 'verified');
    },
  );

  test(
    'channel response cannot repopulate results after back or reset',
    () async {
      final repo = _DelayedChannelRepo();
      final learner = YouTubeProvider(repository: repo);
      addTearDown(learner.dispose);
      final pending = learner.loadChannelVideos('test', channelName: 'Test');
      expect(learner.isLoading, isTrue);
      learner.clearSearch();
      repo.gate.complete(
        YouTubeSearchResult(videos: [_video('late')], totalResults: 1),
      );
      await pending;
      expect(learner.searchResults, isEmpty);
      expect(learner.searchQuery, isEmpty);
      expect(learner.isLoading, isFalse);
    },
  );

  test('loading channels does not clear a channel browse spinner', () async {
    final repo = _DelayedChannelRepo();
    final learner = YouTubeProvider(repository: repo);
    addTearDown(learner.dispose);
    final pending = learner.loadChannelVideos('test', channelName: 'Test');
    await learner.loadChannels();
    expect(learner.isLoading, isTrue);
    repo.gate.complete(const YouTubeSearchResult(videos: [], totalResults: 0));
    await pending;
    expect(learner.isLoading, isFalse);
  });

  test(
    'same 2500 candidates yield different personalized feeds across seeds',
    () {
      final videos = List.generate(2500, (i) {
        final basic = i.isEven;
        return YouTubeVideo.fromJson({
          'video_id': 'video$i',
          'channel_id': 'channel${i % 50}',
          'title': basic ? 'Hotel conversation $i' : 'Business interview $i',
          'estimated_level': basic ? 'A1' : 'C1',
          'topic': basic ? 'conversation' : 'business',
          'views': i * 10,
          'has_captions': true,
        });
      });
      for (final level in ['A1', 'C1']) {
        final term = level == 'A1' ? 'Hotel' : 'Business';
        for (var seed = 0; seed < 10; seed++) {
          final engine = VideoDiscovery(
            random: Random(seed),
            level: level,
            studyTerms: [term],
            history: [],
            saved: [],
            completion: {},
          );
          final picks = engine.rank(videos: videos, previous: []);
          expect(picks, hasLength(20));
          expect(
            picks.where((v) => v.title.startsWith(term)).length,
            greaterThanOrEqualTo(18),
          );
        }
      }
    },
  );

  test('account reset drops in-flight results', () async {
    repo.pause = Completer<void>();
    final pending = provider.loadRecommendations();
    await repo.started.future;
    expect(repo.calls, 1);
    provider.reset();
    repo.pause!.complete();
    await pending;
    expect(provider.recommendedVideos, isEmpty);
    expect(provider.isLoadingRecommendations, isFalse);
  });
}
