import 'dart:async';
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
  final calls = <(String, bool, int)>[];
  bool offline = false;
  bool popularOnly = false;
  Completer<void>? pause;
  final started = Completer<void>();

  @override
  Future<YouTubeSearchResult> searchVideos({
    required String query,
    bool popular = false,
    int maxResults = 10,
    String? channelId,
    String? pageToken,
  }) async {
    calls.add((query, popular, maxResults));
    if (!started.isCompleted) started.complete();
    if (pause != null) await pause!.future;
    if (offline || (popularOnly && !popular)) throw StateError('offline');
    final videos = popular
        ? [_video('hot')]
        : [_video('seen'), _video('skip'), _video('one'), _video('two')];
    return YouTubeSearchResult(videos: videos, totalResults: videos.length);
  }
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
      expect(discovery.topicQuery(), 'English conversation practice');
      final ranked = discovery.rank(
        general: [
          for (var i = 0; i < 12; i++) _video('advanced$i', level: 'C2'),
          for (var i = 0; i < 3; i++)
            _video('match$i', title: 'Airport hotel', level: 'A2'),
        ],
        topic: [],
        popular: [],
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
    final ranked = discovery.rank(
      general: pool,
      topic: pool,
      popular: pool,
      previous: [],
    );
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
      expect(
        repo.calls,
        unorderedEquals([
          ('English intermediate B1 B2 lessons', false, 25),
          ('English pronunciation practice', false, 25),
          ('Learn English', true, 25),
        ]),
      );
      expect(
        provider.recommendedVideos.map((v) => v.videoId),
        unorderedEquals(['one', 'two', 'hot']),
      );
      final lead = provider.recommendedVideos.first.videoId;
      await load();
      expect(provider.recommendedVideos.first.videoId, isNot(lead));
      expect(repo.calls.where((call) => call.$2), hasLength(2));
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
      expect(repo.calls, hasLength(3));
      expect(
        provider.recommendedVideos.map((v) => v.videoId),
        unorderedEquals(['hot', 'one', 'two']),
      );
    },
  );

  test(
    'a saved topic shapes discovery and popular results do not dominate',
    () async {
      await provider.saveVideo(_video('saved', title: 'Grammar tenses'));
      await provider.loadRecommendations();
      expect(repo.calls.any((c) => c.$1 == 'English grammar practice'), isTrue);
      final discovery = VideoDiscovery(
        random: Random(4),
        level: 'B1',
        studyTerms: [],
        history: [],
        saved: provider.savedVideos,
        completion: {},
      );
      final feed = discovery.rank(
        general: [for (var i = 0; i < 24; i++) _video('level$i')],
        topic: [],
        popular: [
          for (var i = 0; i < 24; i++) _video('hot$i', title: 'Grammar tenses'),
        ],
        previous: [],
      );
      expect(feed.where((v) => v.videoId.startsWith('hot')), hasLength(1));
    },
  );

  test('account reset drops in-flight results', () async {
    repo.pause = Completer<void>();
    final pending = provider.loadRecommendations();
    await repo.started.future;
    expect(repo.calls, isNotEmpty);
    provider.reset();
    repo.pause!.complete();
    await pending;
    expect(provider.recommendedVideos, isEmpty);
    expect(provider.isLoadingRecommendations, isFalse);
  });
}
