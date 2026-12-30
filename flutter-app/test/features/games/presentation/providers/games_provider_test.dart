import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/features/games/data/repositories/games_repository.dart';
import 'package:lexilingo_app/features/games/domain/entities/game_entities.dart';
import 'package:lexilingo_app/features/games/presentation/providers/games_provider.dart';

class _GameRequests extends Fake implements ApiClient {
  final calls = <(String, String?)>[];

  @override
  Future<Map<String, dynamic>> get(
    String path, {
    Map<String, String>? headers,
    Duration? timeout,
  }) async {
    final uri = Uri.parse(path);
    calls.add((uri.path, uri.queryParameters['level']));
    return {};
  }
}

class _FakeGamesRepository extends GamesRepository {
  int completionCalls = 0;
  final List<Object> outcomes;
  Completer<XPAwardResult>? pendingCompletion;
  List<String>? lastRescuedIds;

  _FakeGamesRepository({List<Object> outcomes = const []})
    : outcomes = List<Object>.of(outcomes);

  @override
  Future<XPAwardResult> completeGameSession({
    required String sessionId,
    required List<Map<String, String>> answers,
    int? clientDurationSeconds,
    int hintsUsed = 0,
    List<String> rescuedIds = const [],
  }) async {
    completionCalls++;
    lastRescuedIds = rescuedIds;
    if (pendingCompletion != null) return pendingCompletion!.future;
    final outcome = outcomes.removeAt(0);
    if (outcome is Exception) throw outcome;
    return outcome as XPAwardResult;
  }

  @override
  Future<WordScrambleGame> getWordScramble({
    String level = 'A2',
    int count = 10,
    String? unitId,
  }) => throw Exception('no words');
}

const _award = XPAwardResult(
  xpAwarded: 10,
  baseXp: 10,
  newTotalXp: 110,
  oldLevel: 1,
  newLevel: 1,
  currentXpInLevel: 10,
);

const _answers = [
  {'id': 'q1', 'answer': 'cat'},
];

void main() {
  test(
    'every game sends the selected CEFR level without fetching a profile',
    () async {
      final api = _GameRequests();
      final games = GamesProvider(repository: GamesRepository(apiClient: api));
      addTearDown(games.dispose);
      for (final level in ['A1', 'A2', 'B1', 'B2', 'C1', 'C2']) {
        games.setLevel(level);
        await games.loadWordScramble();
        await games.loadFillBlank();
        await games.loadMatchingGame();
        await games.loadSpellingBee();
        await games.loadGrammarQuiz();
        await games.loadHangman();
        expect(api.calls, [
          ('/games/word-scramble', level),
          ('/games/fill-blank', level),
          ('/games/matching', level),
          ('/games/spelling-bee', level),
          ('/games/grammar-quiz', level),
          ('/games/hangman', level),
        ]);
        api.calls.clear();
      }
    },
  );

  test('rescued ids reach the repository and survive a retry', () async {
    final repository = _FakeGamesRepository(
      outcomes: [Exception('offline'), _award],
    );
    final provider = GamesProvider(repository: repository);

    await provider.completeGame(
      gameType: GameType.fillBlank,
      score: 1,
      totalQuestions: 1,
      correctAnswers: 1,
      answers: _answers,
      sessionId: 'session-1',
      rescuedIds: ['q1'],
    );
    expect(repository.lastRescuedIds, ['q1']);

    repository.lastRescuedIds = null;
    await provider.retryLastCompletion();
    expect(repository.lastRescuedIds, ['q1']);
  });

  test('successful completion applies server award', () async {
    final repository = _FakeGamesRepository(outcomes: [_award]);
    final provider = GamesProvider(repository: repository);

    final result = await provider.completeGame(
      gameType: GameType.wordScramble,
      score: 1,
      totalQuestions: 1,
      correctAnswers: 1,
      answers: _answers,
      sessionId: 'session-1',
    );

    expect(result?.xpAwarded, 10);
    expect(provider.lastGameResult?.xpEarned, 10);
    expect(provider.awardStatus, GameAwardStatus.awarded);
    expect(repository.completionCalls, 1);
  });

  test('failed completion preserves payload and can retry', () async {
    final repository = _FakeGamesRepository(
      outcomes: [Exception('offline'), _award],
    );
    final provider = GamesProvider(repository: repository);

    final first = await provider.completeGame(
      gameType: GameType.wordScramble,
      score: 1,
      totalQuestions: 1,
      correctAnswers: 1,
      answers: _answers,
      sessionId: 'session-1',
    );
    final retried = await provider.retryLastCompletion();

    expect(first, isNull);
    expect(retried?.xpAwarded, 10);
    expect(provider.awardStatus, GameAwardStatus.awarded);
    expect(repository.completionCalls, 2);
  });

  test('completion cannot be submitted twice while in flight', () async {
    final repository = _FakeGamesRepository()
      ..pendingCompletion = Completer<XPAwardResult>();
    final provider = GamesProvider(repository: repository);

    final first = provider.completeGame(
      gameType: GameType.wordScramble,
      score: 1,
      totalQuestions: 1,
      correctAnswers: 1,
      answers: _answers,
      sessionId: 'session-1',
    );
    final second = await provider.completeGame(
      gameType: GameType.wordScramble,
      score: 1,
      totalQuestions: 1,
      correctAnswers: 1,
      answers: _answers,
      sessionId: 'session-1',
    );

    expect(second, isNull);
    expect(repository.completionCalls, 1);
    repository.pendingCompletion!.complete(_award);
    expect((await first)?.xpAwarded, 10);
  });

  test('already awarded completion returns cached result', () async {
    final repository = _FakeGamesRepository(outcomes: [_award]);
    final provider = GamesProvider(repository: repository);

    await provider.completeGame(
      gameType: GameType.wordScramble,
      score: 1,
      totalQuestions: 1,
      correctAnswers: 1,
      answers: _answers,
      sessionId: 'session-1',
    );
    final repeated = await provider.completeGame(
      gameType: GameType.wordScramble,
      score: 1,
      totalQuestions: 1,
      correctAnswers: 1,
      answers: _answers,
      sessionId: 'session-1',
    );

    expect(repeated?.xpAwarded, 10);
    expect(provider.awardStatus, GameAwardStatus.alreadyAwarded);
    expect(repository.completionCalls, 1);
  });

  for (final succeeds in [true, false]) {
    test(
      'a late ${succeeds ? 'reward' : 'failure'} leaves the next game alone',
      () async {
        final slow = Completer<XPAwardResult>();
        final repository = _FakeGamesRepository(outcomes: [_award])
          ..pendingCompletion = slow;
        final provider = GamesProvider(repository: repository);
        addTearDown(provider.dispose);
        Future<XPAwardResult?> complete(String session) =>
            provider.completeGame(
              gameType: GameType.wordScramble,
              score: 1,
              totalQuestions: 1,
              correctAnswers: 1,
              answers: _answers,
              sessionId: session,
            );

        final first = complete('session-1');
        await provider.loadWordScramble();
        succeeds
            ? slow.complete(_award)
            : slow.completeError(Exception('offline'));
        await first;
        expect(provider.awardStatus, GameAwardStatus.idle);
        expect(provider.lastXPResult, isNull);

        repository.pendingCompletion = null;
        expect((await complete('session-2'))?.xpAwarded, 10);
        expect(repository.completionCalls, 2);
      },
    );
  }
}
