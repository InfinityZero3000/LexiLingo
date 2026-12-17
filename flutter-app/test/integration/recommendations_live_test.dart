import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/io_client.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/network/network_info.dart';
import 'package:lexilingo_app/core/network/token_subject.dart';
import 'package:lexilingo_app/core/services/local_cache_service.dart';
import 'package:lexilingo_app/core/services/progress_refresh_coordinator.dart';
import 'package:lexilingo_app/features/games/data/repositories/games_repository.dart';
import 'package:lexilingo_app/features/gamification/data/datasources/gamification_remote_data_source.dart';
import 'package:lexilingo_app/features/learning/data/datasources/learning_remote_datasource.dart';
import 'package:lexilingo_app/features/recommendations/recommendation_store.dart';
import 'package:lexilingo_app/features/vocabulary/data/datasources/vocabulary_remote_datasource.dart';
import 'package:shared_preferences/shared_preferences.dart';

// The VM runner has no device SQLite plugin. Wallet reads still use HTTP.
class _DeviceCache extends Fake implements LocalCacheService {
  @override
  Future<void> invalidate(String key) async {}
}

class _LoopbackNetwork implements NetworkInfo {
  @override
  Future<bool> get isConnected async => true;
}

// Only the dedicated client uses real sockets, leaving the test binding intact.
class _RealSockets extends HttpOverrides {}

void main() {
  const token = String.fromEnvironment('RECSYS_TEST_TOKEN');
  const url = String.fromEnvironment('RECSYS_TEST_API_URL');
  test(
    'Flutter reads B1 recommendations and persists feedback on a live backend',
    () async {
      final endpoint = Uri.parse(url);
      expect(endpoint.scheme, 'http');
      expect(endpoint.host, isIn(['127.0.0.1', 'localhost', '::1']));
      final userId = tokenSubject(token)!;
      SharedPreferences.setMockInitialValues({'active_user_id': userId});
      final session = ProgressRefreshCoordinator()..setSession(userId);
      final socket = HttpOverrides.runWithHttpOverrides(
        () => HttpClient(),
        _RealSockets(),
      );
      final api = ApiClient(
        baseUrl: url,
        client: IOClient(socket),
        networkInfo: _LoopbackNetwork(),
        progressCoordinator: session,
        authHeaderProvider: () async => {'Authorization': 'Bearer $token'},
      );
      final store = RecommendationStore(api, session);
      addTearDown(() {
        store.dispose();
        session.dispose();
        api.close();
      });

      Future<List<Recommendation>> read(RecSurface surface) async {
        await store.load(surface, force: true);
        expect(
          store.failed(surface),
          isFalse,
          reason: 'Failed to load $surface',
        );
        final feed = store.feed(surface)!;
        expect(feed.enabled, isTrue);
        return feed.items;
      }

      final words = await read(RecSurface.vocab);
      expect(words, hasLength(10));
      expect(
        words.every((word) => word.type == 'vocab' && !word.isDue),
        isTrue,
      );
      expect(words.map((word) => word.level), contains('B1'));
      final chosen = words.first;
      expect(chosen.recommendationId, isNotEmpty);
      expect(chosen.version, '2');
      final vocabulary = VocabularyRemoteDataSourceImpl(apiClient: api);
      final detail = await vocabulary.getVocabularyItem(chosen.id);
      expect(detail.word, chosen.title);
      await store.feedback(chosen, WordFeedback.skip);
      final updated = await read(RecSurface.vocab);
      expect(updated.map((item) => item.id), isNot(contains(chosen.id)));
      final daily = await api.get('/vocabulary/word-of-day/me');
      expect(daily['id'], isNot(chosen.id));
      expect((await vocabulary.getWordOfDay()).id, daily['id']);
      expect(await read(RecSurface.home), isNotEmpty);
      final path = await read(RecSurface.path);
      expect(path.first.type, 'lesson');
      expect(path.first.courseId, isNotEmpty);
      expect(path.last.type, 'course');
      expect(path.last.level, 'B2');
      final courses = await read(RecSurface.course);
      expect(courses.map((course) => course.id), contains(path.last.id));

      // Follow the recommended lesson right through its unit and bonus game.
      final learning = LearningRemoteDataSourceImpl(apiClient: api);
      final courseId = path.first.courseId!;
      final attempt = (await learning.startLesson(path.first.id)).data;
      const answers = [
        ('multiple_choice', 'Grammar fundamentals'),
        ('fill_blank', 'am'),
      ];
      for (final (index, answer) in answers.indexed) {
        await learning.submitAnswer(
          attemptId: attempt.attemptId,
          questionId: '00000000-0000-0000-0000-00000000000${index + 1}',
          questionType: answer.$1,
          userAnswer: answer.$2,
          timeSpentMs: 5000,
        );
      }
      final wallet = GamificationRemoteDataSourceImpl(api);
      Future<int> gems() async => (await wallet.getWallet())['gems'] as int;
      final before = await gems();
      final result = await learning.completeLesson(attempt.attemptId);
      expect(result.data.unitGemsAwarded, 10);
      final unit = (await learning.getCourseRoadmap(
        courseId,
      )).data.units.single;
      expect(unit.rewardClaimed, isTrue);
      expect(unit.bonusClaimed, isFalse);
      expect(await gems(), before + 10);

      final games = GamesRepository(apiClient: api, cache: _DeviceCache());
      final game = await games.getWordScramble(unitId: unit.unitId);
      expect(game.words, hasLength(5));
      expect(game.cefrLevel, 'B1');
      for (final item in game.words) {
        await games.attempt(
          sessionId: game.sessionId,
          itemId: item.wordId,
          answer: (item.shuffledLetters.toList()..sort()).join().toLowerCase(),
        );
      }
      // Keep the real server's minimum play time and retry semantics.
      await Future<void>.delayed(const Duration(seconds: 5));
      for (var i = 0; i < 2; i++) {
        final award = await games.completeGameSession(
          sessionId: game.sessionId,
          answers: const [],
        );
        expect(award.bonusGemsAwarded, 5);
        expect(await gems(), before + 15);
      }
      final refreshed = await learning.getCourseRoadmap(courseId);
      expect(refreshed.data.units.single.bonusClaimed, isTrue);
    },
    skip: token.isEmpty && url.isEmpty
        ? 'Set RECSYS_TEST_TOKEN and RECSYS_TEST_API_URL for the local fixture'
        : false,
  );
}
