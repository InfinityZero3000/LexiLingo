import 'package:uuid/uuid.dart';

import '../../../../core/network/api_client.dart';
import '../../../../core/services/local_cache_service.dart';
import '../../domain/entities/game_entities.dart';

/// Repository for the Games feature — word games, XP system, and leaderboard.
///
/// Sessions are started with `protocol=2`: they arrive without their answers,
/// and every answer is graded by [attempt] (or [resolveItem]) on the server.
/// XP methods always bypass the cache (mutate server state).
class GamesRepository {
  final ApiClient _apiClient;
  final LocalCacheService _cache;

  GamesRepository({ApiClient? apiClient, LocalCacheService? cache})
    : _apiClient = apiClient ?? ApiClient(),
      _cache = cache ?? LocalCacheService.instance;

  // ── Word Scramble ─────────────────────────────────────────────────────────

  /// Full session — includes timer config and XP settings.
  Future<WordScrambleGame> getWordScramble({
    String level = 'A2',
    int count = 10,
    String? unitId,
  }) async {
    final route = Uri(
      path: '/games/word-scramble',
      queryParameters: {
        'protocol': '2',
        'level': level,
        'count': '$count',
        if (unitId != null) 'unit_id': unitId,
      },
    );
    final data = await _apiClient.get(route.toString());
    return WordScrambleGame.fromJson(data);
  }

  // ── Fill in the Blank ─────────────────────────────────────────────────────

  /// Full session — includes timer config and total XP.
  Future<FillBlankGame> getFillBlank({
    String level = 'B1',
    int count = 8,
  }) async {
    final data = await _apiClient.get(
      '/games/fill-blank?protocol=2&level=$level&count=$count',
    );
    return FillBlankGame.fromJson(data);
  }

  // ── Matching Game ─────────────────────────────────────────────────────────

  /// Full session — includes timer config and XP settings.
  Future<MatchingGame> getMatchingGame({
    String level = 'B1',
    String variant = 'definition',
  }) async {
    final data = await _apiClient.get(
      '/games/matching?protocol=2&level=$level&variant=$variant',
    );
    return MatchingGame.fromJson(data);
  }

  // ── Spelling Bee ──────────────────────────────────────────────────────────

  /// Full session — includes timer config.
  Future<SpellingBeeGame> getSpellingBee({
    String level = 'B1',
    int count = 8,
  }) async {
    final data = await _apiClient.get(
      '/games/spelling-bee?protocol=2&level=$level&count=$count',
    );
    return SpellingBeeGame.fromJson(data);
  }

  // ── Grammar Quiz ──────────────────────────────────────────────────────────

  /// Full session — includes timer config and topic info.
  Future<GrammarQuizGame> getGrammarQuiz({
    String level = 'B1',
    String? topic,
    int count = 10,
  }) async {
    final query = StringBuffer(
      '/games/grammar-quiz?protocol=2&level=$level&count=$count',
    );
    if (topic != null) query.write('&topic=$topic');
    final data = await _apiClient.get(query.toString());
    return GrammarQuizGame.fromJson(data);
  }

  // ── Hangman ───────────────────────────────────────────────────────────────

  /// Full session — includes tiered hints and max-lives config.
  Future<HangmanGame> getHangmanGame({
    String level = 'A2',
    String? category,
  }) async {
    final query = StringBuffer('/games/hangman?protocol=2&level=$level');
    if (category != null) query.write('&category=$category');
    final data = await _apiClient.get(query.toString());
    return HangmanGame.fromJson(data);
  }

  // ── Protocol 2: answers are graded on the server ─────────────────────────

  /// Grade one answer (a word, a pairing, an option or a hangman letter).
  Future<GameAttempt> attempt({
    required String sessionId,
    required String itemId,
    required String answer,
  }) async => GameAttempt.fromJson(
    await _apiClient.post(
      '/games/sessions/$sessionId/attempt',
      body: {
        'item_id': itemId,
        'answer': answer,
        'attempt_id': const Uuid().v4(),
      },
    ),
  );

  /// A skip, a timeout or giving up: counts as missed and returns the answer.
  Future<GameAttempt> resolveItem({
    required String sessionId,
    required String itemId,
  }) async => GameAttempt.fromJson(
    await _apiClient.post(
      '/games/sessions/$sessionId/resolve',
      body: {'item_id': itemId},
    ),
  );

  /// Hangman hint 2 (definition) or 3 (a letter); charged at completion.
  Future<Map<String, dynamic>> hangmanHint({
    required String sessionId,
    required String itemId,
    required int level,
  }) => _apiClient.post(
    '/games/sessions/$sessionId/hint',
    body: {'item_id': itemId, 'level': level},
  );

  Future<XPAwardResult> completeGameSession({
    required String sessionId,
    required List<Map<String, String>> answers,
    int? clientDurationSeconds,
    int hintsUsed = 0,
    List<String> rescuedIds = const [],
  }) async {
    final data = await _apiClient.post(
      '/games/sessions/$sessionId/complete',
      body: {
        'answers': answers,
        if (clientDurationSeconds != null)
          'client_duration_seconds': clientDurationSeconds,
        'hints_used': hintsUsed,
        if (rescuedIds.isNotEmpty) 'rescued_ids': rescuedIds,
      },
    );
    final xpData = data['xp_result'] as Map<String, dynamic>? ?? data;
    await _cache.invalidate('xp:profile:v1');
    await _cache.invalidate('xp:leaderboard:limit:20');
    return XPAwardResult.fromJson({
      ...xpData,
      'award_status': data['award_status'],
      'xp_reduced_by_repeats': data['xp_reduced_by_repeats'],
      if (data['bonus_gems_awarded'] case final int gems)
        'bonus_gems_awarded': gems,
      if (data['score'] case final int score) 'game_score': score,
    });
  }

  // ── XP System ─────────────────────────────────────────────────────────────

  /// Award XP to the current user after completing a game.
  ///
  /// POST /xp/award — always hits the network (mutates server state).
  ///
  /// [source] should match GameType.apiKey, e.g. 'word_scramble'.
  Future<XPAwardResult> awardXP({
    required String source,
    required int baseXp,
    String? sourceId,
    String? sourceDetail,
    int? durationSeconds,
    int? score,
    int? totalQuestions,
  }) async {
    final body = <String, dynamic>{
      'source': source,
      'base_xp': baseXp,
      if (sourceId != null) 'source_id': sourceId,
      if (sourceDetail != null) 'source_detail': sourceDetail,
      if (durationSeconds != null) 'duration_seconds': durationSeconds,
      if (score != null) 'score': score,
      if (totalQuestions != null) 'total_questions': totalQuestions,
    };
    final data = await _apiClient.post('/xp/award', body: body);
    await _cache.invalidate('xp:profile:v1');
    await _cache.invalidate('xp:leaderboard:limit:20');
    return XPAwardResult.fromJson(data);
  }

  /// Fetch the current user's XP profile.
  ///
  /// GET /xp/profile — local-first with short TTL to reduce repeated load.
  Future<XPProfile> getXPProfile() async {
    // Mutable learner statistics must not use public-content cache TTLs.
    // Providers retain their last successful snapshot when offline.
    final data = await _apiClient.get('/xp/profile');
    final profileData = data['profile'] as Map<String, dynamic>? ?? data;
    return XPProfile.fromJson(profileData);
  }

  /// Fetch the XP leaderboard.
  ///
  /// GET /xp/leaderboard?limit=20
  ///
  /// Returns the raw JSON map. Parse entries with [LeaderboardEntry.fromJson]
  /// (new, includes isCurrentUser) or [LeaderboardUser.fromJson] (legacy).
  Future<Map<String, dynamic>> getLeaderboard({int limit = 20}) =>
      _apiClient.get('/xp/leaderboard?limit=$limit');
}
