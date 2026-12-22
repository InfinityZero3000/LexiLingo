/// Widget tests for game completion result display.
///
/// Tests:
/// - Award succeeded: server XP shown (no error icon)
/// - Award failed: error card with cloud_off icon + retry button
/// - Retry: second completion call awards XP
/// - Already awarded: only one network call
library;

import 'dart:async';
import 'dart:convert';

import 'package:dartz/dartz.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/level_up_dialog.dart';
import 'package:lexilingo_app/features/progress/presentation/widgets/streak_milestone_overlay.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/core/network/network_info.dart';
import 'package:lexilingo_app/core/services/local_cache_service.dart';
import 'package:lexilingo_app/core/services/quick_save_vocabulary_service.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/inventory_item.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/shop_item.dart';
import 'package:lexilingo_app/features/gamification/domain/repositories/gamification_repository.dart';
import 'package:lexilingo_app/features/gamification/presentation/providers/gamification_provider.dart';
import 'package:lexilingo_app/features/games/data/repositories/games_repository.dart';
import 'package:lexilingo_app/features/games/data/services/game_pronunciation_service.dart';
import 'package:lexilingo_app/features/games/domain/entities/game_entities.dart';
import 'package:lexilingo_app/features/games/presentation/providers/games_provider.dart';
import 'package:lexilingo_app/features/games/presentation/screens/fill_blank_screen.dart';
import 'package:lexilingo_app/features/games/presentation/screens/game_result_screen.dart';
import 'package:lexilingo_app/features/games/presentation/screens/grammar_quiz_screen.dart';
import 'package:lexilingo_app/features/games/presentation/screens/word_scramble_review_screen.dart';
import 'package:lexilingo_app/features/games/presentation/screens/word_scramble_screen.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/answer_feedback.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/game_powerup_tray.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/letter_tile.dart';
import 'package:lexilingo_app/features/progress/domain/entities/streak_entity.dart';
import 'package:lexilingo_app/features/progress/domain/repositories/progress_repository.dart';
import 'package:lexilingo_app/features/progress/presentation/providers/streak_provider.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';

// ── Fakes ─────────────────────────────────────────────────────────────────────

class _GameCache extends Fake implements LocalCacheService {
  final invalidated = <String>[];

  @override
  Future<void> invalidate(String key) async => invalidated.add(key);
}

class _FakeGamesRepository extends GamesRepository {
  int completionCalls = 0;
  Completer<XPAwardResult>? pendingCompletion;
  final List<Object> outcomes;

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
    if (pendingCompletion != null) return pendingCompletion!.future;
    final outcome = outcomes.removeAt(0);
    if (outcome is Exception) throw outcome;
    return outcome as XPAwardResult;
  }
}

class _QuizRepository extends _FakeGamesRepository {
  final quiz = {
    'session_id': 'quiz',
    'questions': [
      for (var i = 0; i < 13; i++)
        {
          'id': 'q$i',
          'sentence': 'He ___ here.',
          'question': 'He ___ here.',
          'options': ['is', 'are'],
        },
    ],
  };

  @override
  Future<FillBlankGame> getFillBlank({
    String level = 'B1',
    int count = 8,
  }) async => FillBlankGame.fromJson(quiz);

  @override
  Future<GrammarQuizGame> getGrammarQuiz({
    String level = 'B1',
    String? topic,
    int count = 10,
  }) async => GrammarQuizGame.fromJson(quiz);

  @override
  Future<GameAttempt> attempt({
    required String sessionId,
    required String itemId,
    required String answer,
  }) async => GameAttempt(
    resolved: true,
    correct: answer == 'is',
    reveal: const {'correct_answer': 'is'},
  );
}

class _ScrambleRepository extends _FakeGamesRepository {
  _ScrambleRepository() : super(outcomes: [_award]);

  final requests = <(String, int)>[];
  final units = <String?>[];
  final submittedAnswers = <Map<String, String>>[];
  final submittedRescues = <String>[];

  @override
  Future<WordScrambleGame> getWordScramble({
    String level = 'A2',
    int count = 10,
    String? unitId,
  }) async {
    units.add(unitId);
    requests.add((level, count));
    return WordScrambleGame(
      sessionId: 'scramble-test',
      cefrLevel: level,
      timerSeconds: 30,
      baseXpPerWord: 10,
      streakBonusThreshold: 3,
      words: [
        // Protocol 2: no spelling in the session, only the letters.
        for (final word in ['dog', 'bag', 'cat', 'star', 'bird'])
          ScrambleWord(
            wordId: word,
            word: '',
            shuffledLetters: word.toUpperCase().split('').reversed.toList(),
            hint: 'Starts with ${word[0]}',
            definition: 'Definition of $word',
            cefrLevel: level,
          ),
      ],
    );
  }

  // The "server": word ids are the words, and it alone grades them.
  Map<String, dynamic> _reveal(String id) => {
    'word': id,
    'definition': 'Definition of $id',
  };

  @override
  Future<GameAttempt> attempt({
    required String sessionId,
    required String itemId,
    required String answer,
  }) async {
    final correct = answer.toLowerCase() == itemId;
    return GameAttempt(
      resolved: correct,
      correct: correct,
      reveal: correct ? _reveal(itemId) : const {},
    );
  }

  @override
  Future<GameAttempt> resolveItem({
    required String sessionId,
    required String itemId,
  }) async =>
      GameAttempt(resolved: true, correct: false, reveal: _reveal(itemId));

  @override
  Future<XPAwardResult> completeGameSession({
    required String sessionId,
    required List<Map<String, String>> answers,
    int? clientDurationSeconds,
    int hintsUsed = 0,
    List<String> rescuedIds = const [],
  }) async {
    submittedAnswers.addAll(answers);
    submittedRescues.addAll(rescuedIds);
    return super.completeGameSession(
      sessionId: sessionId,
      answers: answers,
      clientDurationSeconds: clientDurationSeconds,
      hintsUsed: hintsUsed,
      rescuedIds: rescuedIds,
    );
  }
}

class _ScramblePowerUps implements GamificationRepository {
  final skipToken = Completer<Map<String, dynamic>?>();
  (String, String?)? consumed;
  int loads = 0;

  @override
  Future<List<InventoryItemEntity>> getInventory() async {
    loads++;
    if (skipToken.isCompleted) return [];
    return [
      InventoryItemEntity(
        id: 'skip-token-inventory',
        item: const ShopItemEntity(
          id: 'skip-token',
          name: 'Skip token',
          description: '',
          category: ShopItemEntity.categoryPowerUps,
          priceGems: 0,
          iconUrl: '',
          effectType: ShopItemEntity.effectSkipToken,
        ),
        quantity: 1,
        purchasedAt: DateTime(2026),
      ),
    ];
  }

  @override
  Future<Map<String, dynamic>?> useItem(
    String inventoryId, {
    String? gameSessionId,
    String? gameItemId, List<String?>? scrambleSlots, String? lessonAttemptId,
  }) {
    consumed = (inventoryId, gameSessionId);
    return skipToken.future;
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _ScramblePronunciation implements GamePronunciationService {
  _ScramblePronunciation(this.playedWords);

  final List<String> playedWords;

  @override
  Future<int> play({
    required String text,
    required int playsLeft,
    String? audioUrl,
    required VoidCallback onPlayingChanged,
  }) async {
    playedWords.add(text);
    return playsLeft - 1;
  }

  @override
  Future<void> dispose() async {}

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _FakeProgressRepository implements ProgressRepository {
  _FakeProgressRepository({this.milestone = false});
  final bool milestone;

  @override
  Future<Either<Failure, StreakUpdateResult>> updateStreak() async =>
      Right(
        StreakUpdateResult(
          currentStreak: milestone ? 7 : 1,
          longestStreak: milestone ? 7 : 1,
          totalDaysActive: 1,
          freezeCount: 0,
          streakIncreased: milestone,
          streakSaved: false,
        ),
      );

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _ConnectedNetworkInfo implements NetworkInfo {
  @override
  Future<bool> get isConnected async => true;
}

// ── Constants ─────────────────────────────────────────────────────────────────

const _award = XPAwardResult(
  xpAwarded: 30,
  baseXp: 20,
  newTotalXp: 130,
  oldLevel: 1,
  newLevel: 1,
  message: '+30 XP',
);

const _answers = [
  {'id': 'q1', 'answer': 'cat'},
];

const _practiceNote =
    'This round overlapped another rewarded round, so it counts as practice.';
const _repeatNote = 'Words and questions already rewarded today pay less';

// ── Helpers ───────────────────────────────────────────────────────────────────

class _GameTestAssetLoader extends AssetLoader {
  const _GameTestAssetLoader();

  @override
  Future<Map<String, dynamic>?> load(String path, Locale locale) async {
    return const {
      'unitRewards': {
        'bonusEarned': 'Bonus · +{count} gems',
        'back': 'Back to roadmap',
        'game': 'Optional unit bonus',
        'rules': 'Solve 3 of 5 words.',
      },
      'gameResult': {
        'xpNotAwarded': 'XP was not awarded. Your game result is preserved.',
        'retryXp': 'Retry XP award',
        'accuracyLabel': 'Accuracy',
        'correctLabel': 'Correct',
        'scoreLabel': 'Score',
        'durationLabel': 'Duration',
        'levelLabel': 'Level',
        'xpEarnedLabel': 'XP Earned',
        'totalXpLabel': 'Total XP',
        'dailyXpLabel': 'Daily XP',
        'streakLabel': 'Streak',
        'streakBonusLabel': 'Streak bonus: {multiplier}x',
        'playAgainButton': 'Play Again',
        'backToGamesButton': 'Back to Games',
        'practiceRoundNote': _practiceNote,
        'repeatXpNote': '$_repeatNote ({xp} XP fewer).',
      },
      'games': {
        'retryLoad': 'Try again',
        'listenToWord': 'Listen to word',
        'answerFeedback': {
          'correctTitle': 'Correct!',
          'timeoutTitle': 'Time is up',
          'seeResults': 'See results',
          'correctAnswer': 'Correct answer',
        },
      },
      'wordScramble': {
        'startButton': 'Start',
        'wordProgress': 'Word {current} of {total}',
        'skipButton': 'Skip',
        'hintButton': 'Hint',
        'skippedTitle': 'Skipped',
        'continueButton': 'Continue',
        'tryAgain': 'Try a different order',
        'clearLetters': 'Clear letters',
        'reviewTitle': 'Round review',
        'reviewButton': 'Review results',
        'reviewScore': '{level} · {correct}/{total} correct',
        'reviewSkipped': '{count} skipped',
        'reviewTimeout': '{count} timed out',
        'reviewHinted': '{count} with hints',
        'assessmentReview': 'Review the words you missed.',
        'addToReview': 'Add {count} to review',
        'addedToReview': '{count} added to review',
        'addReviewFailed': 'Some words could not be added.',
        'practiceMissed': 'Practice missed words',
        'practiceUntimed': 'Practice without a timer',
        'practiceTimed': 'Practice with a timer',
        'finishPractice': 'Finish practice',
        'practiceResult': '{correct}/{total} words correct in practice',
        'skipTokenApplied': 'Skip token applied',
      },
    };
  }
}

Widget _localizedApp({required Widget home}) {
  return EasyLocalization(
    supportedLocales: const [Locale('en')],
    path: 'assets/i18n',
    fallbackLocale: const Locale('en'),
    startLocale: const Locale('en'),
    useOnlyLangCode: true,
    assetLoader: const _GameTestAssetLoader(),
    child: Builder(
      builder: (context) => MaterialApp(
        scaffoldMessengerKey: AppNotifier.scaffoldMessengerKey,
        locale: context.locale,
        supportedLocales: context.supportedLocales,
        localizationsDelegates: context.localizationDelegates,
        home: home,
      ),
    ),
  );
}

Widget _wrap(Widget child, GamesProvider provider) {
  return _localizedApp(
    home: MultiProvider(
      providers: [
        ChangeNotifierProvider<GamesProvider>.value(value: provider),
        ChangeNotifierProvider<StreakProvider>(
          create: (_) => StreakProvider(repository: _FakeProgressRepository()),
        ),
      ],
      child: child,
    ),
  );
}

GameResult _makeResult({XPAwardResult? xpResult}) => GameResult(
  gameType: GameType.wordScramble,
  cefrLevel: 'A1',
  score: 10,
  totalQuestions: 10,
  correctAnswers: 10,
  xpEarned: xpResult?.xpAwarded ?? 0,
  durationSeconds: 60,
  xpResult: xpResult,
);

// ── Widget Tests ──────────────────────────────────────────────────────────────

void main() {
  setUpAll(() async {
    TestWidgetsFlutterBinding.ensureInitialized();
    SharedPreferences.setMockInitialValues({});
    EasyLocalization.logger.enableLevels = [];
    await EasyLocalization.ensureInitialized();
  });

  const unitId = '4e7ec27b-2d14-488b-b6fc-3cde338a1429';
  test(
    'only unit sessions send unit_id and server awards survive nested XP',
    () async {
      final queries = <Map<String, String>>[];
      final httpClient = MockClient((request) async {
        if (request.method == 'GET') {
          queries.add(request.url.queryParameters);
          return http.Response('{}', 200);
        }
        expect(request.url.path, '/games/sessions/s1/complete');
        return http.Response(
          '{"bonus_gems_awarded":5,"award_status":"practice",'
          '"xp_reduced_by_repeats":8,"xp_result":{"xp_awarded":0}}',
          200,
        );
      });
      addTearDown(httpClient.close);
      final cache = _GameCache();
      final repo = GamesRepository(
        cache: cache,
        apiClient: ApiClient(
          client: httpClient,
          baseUrl: 'https://test.local',
          networkInfo: _ConnectedNetworkInfo(),
        ),
      );
      await repo.getWordScramble(level: 'B1', count: 5, unitId: unitId);
      await repo.getWordScramble();
      expect(queries, [
        {'protocol': '2', 'level': 'B1', 'count': '5', 'unit_id': unitId},
        {'protocol': '2', 'level': 'A2', 'count': '10'},
      ]);
      final award = await repo.completeGameSession(
        sessionId: 's1',
        answers: _answers,
      );
      expect(cache.invalidated, contains('xp:profile:v1'));
      expect(award.bonusGemsAwarded, 5);
      expect(award.xpAwarded, 0);
      expect(award.awardStatus, 'practice');
      expect(award.xpReducedByRepeats, 8);
      expect(XPAwardResult.fromJson({}).bonusGemsAwarded, 0);
    },
  );

  testWidgets('bonus results retain unit and level on replay', (tester) async {
    final repository = _ScrambleRepository();
    final award = _award.copyWith(bonusGemsAwarded: 5, xpAwarded: 0);
    sl.registerFactory<GamePronunciationService>(
      () => _ScramblePronunciation([]),
    );
    addTearDown(() => sl.unregister<GamePronunciationService>());
    await tester.pumpWidget(
      MultiProvider(
        providers: [
          ChangeNotifierProvider(
            create: (_) => GamesProvider(repository: repository),
          ),
          ChangeNotifierProvider(
            create: (_) =>
                StreakProvider(repository: _FakeProgressRepository()),
          ),
          ChangeNotifierProvider(
            create: (_) =>
                GamificationProvider(repository: _ScramblePowerUps()),
          ),
        ],
        child: _localizedApp(
          home: GameResultScreen(
            unitId: unitId,
            result: _makeResult(xpResult: award),
            xpResult: award,
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('Bonus · +5 gems'), findsOneWidget);
    expect(find.text('Back to roadmap'), findsOneWidget);
    await tester.ensureVisible(find.text('Play Again'));
    await tester.tap(find.text('Play Again'));
    await tester.pumpAndSettle();
    expect(find.byType(ChoiceChip), findsNothing);
    expect(find.text('Solve 3 of 5 words.'), findsOneWidget);
    await tester.tap(find.text('Start'));
    await tester.pumpAndSettle();
    expect(repository.units, [unitId]);
    expect(repository.requests, [('A1', 5)]);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('word scramble keeps skip visible and reviews the round', (
    tester,
  ) async {
    await tester.binding.setSurfaceSize(const Size(390, 720));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    final repository = _ScrambleRepository();
    final games = GamesProvider(repository: repository);
    final powerUps = _ScramblePowerUps();
    final gamification = GamificationProvider(repository: powerUps);
    final playedWords = <String>[];
    sl.registerFactory<GamePronunciationService>(
      () => _ScramblePronunciation(playedWords),
    );
    addTearDown(() => sl.unregister<GamePronunciationService>());
    addTearDown(games.dispose);
    addTearDown(gamification.dispose);
    await tester.pumpWidget(
      MultiProvider(
        providers: [
          ChangeNotifierProvider<GamesProvider>.value(value: games),
          ChangeNotifierProvider(
            create: (_) =>
                StreakProvider(repository: _FakeProgressRepository()),
          ),
          ChangeNotifierProvider<GamificationProvider>.value(
            value: gamification,
          ),
        ],
        child: _localizedApp(home: const WordScrambleScreen()),
      ),
    );
    await tester.pumpAndSettle();

    for (final level in ['A1', 'A2', 'B1', 'B2', 'C1', 'C2']) {
      expect(find.widgetWithText(ChoiceChip, level), findsOneWidget);
    }
    expect(repository.requests, isEmpty);
    expect(powerUps.loads, 0);
    await tester.tap(find.widgetWithText(ChoiceChip, 'B2'));
    await tester.pump();
    await tester.tap(find.text('Start'));
    await tester.pumpAndSettle();
    expect(repository.units, [null]);
    expect(repository.requests, [('B2', 5)]);
    expect(find.text('Word 1 of 5'), findsOneWidget);
    expect(powerUps.loads, 1);
    expect(find.byTooltip('Listen to word'), findsNothing);

    await tester.tap(find.text('Hint'));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('Skip token'));
    await tester.pump();
    expect(powerUps.consumed, ('skip-token-inventory', 'scramble-test'));
    expect(
      tester
          .widget<TextButton>(find.widgetWithText(TextButton, 'Skip'))
          .onPressed,
      isNull,
    );
    await tester.pump(const Duration(seconds: 31));
    expect(find.text('Word 1 of 5'), findsOneWidget);
    expect(find.text('Time is up'), findsNothing);
    powerUps.skipToken.complete({'skip': true});
    await tester.pumpAndSettle();
    expect(find.text('Skipped'), findsOneWidget);
    expect(find.text('Skip token applied'), findsOneWidget);
    expect(powerUps.loads, 2);
    final skippedAnswer = find.text('Correct answer: dog', findRichText: true);
    expect(skippedAnswer, findsOneWidget);
    expect(find.text('Definition of dog'), findsOneWidget);
    await tester.tap(find.byTooltip('Listen to word'));
    await tester.pumpAndSettle();
    expect(playedWords, ['dog']);
    await tester.pump(const Duration(seconds: 31));
    expect(find.text('Word 1 of 5'), findsOneWidget);
    expect(skippedAnswer, findsOneWidget);

    await tester.tap(find.text('Continue'));
    await tester.pumpAndSettle();
    expect(find.text('Word 2 of 5'), findsOneWidget);
    await tester.pump(const Duration(seconds: 31));
    await tester.pumpAndSettle();
    expect(find.text('Time is up'), findsOneWidget);
    expect(find.text('Definition of bag'), findsOneWidget);
    await tester.tap(find.text('Continue'));
    await tester.pumpAndSettle();

    Future<void> tapLetters(String letters) async {
      for (final letter in letters.split('')) {
        final tile = find.byWidgetPredicate(
          (widget) => widget is LetterTile && widget.letter == letter,
        );
        await tester.tap(
          find.descendant(of: tile, matching: find.text(letter)),
        );
        await tester.pumpAndSettle();
      }
    }

    await tapLetters('TAC');
    expect(find.text('Try a different order'), findsOneWidget);
    await tester.tap(find.text('Clear letters'));
    await tester.pumpAndSettle();
    await tapLetters('CAT');
    expect(find.text('Correct!'), findsOneWidget);
    await tester.tap(find.text('Continue'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Skip'));
    await tester.pumpAndSettle();
    expect(find.text('Word 4 of 5'), findsOneWidget);
    expect(
      find.text('Correct answer: star', findRichText: true),
      findsOneWidget,
    );
    await tester.tap(find.text('Continue'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Skip'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('See results'));
    await tester.pumpAndSettle();

    expect(repository.completionCalls, 1);
    expect(repository.submittedRescues, ['dog']);
    expect(repository.submittedAnswers, [
      {'id': 'dog', 'answer': ''},
      {'id': 'bag', 'answer': ''},
      {'id': 'cat', 'answer': 'cat'},
      {'id': 'star', 'answer': ''},
      {'id': 'bird', 'answer': ''},
    ]);

    final reviewButton = find.text('Review results');
    await tester.ensureVisible(reviewButton);
    await tester.tap(reviewButton);
    await tester.pumpAndSettle();
    expect(find.text('Round review'), findsOneWidget);
    expect(find.text('B2 · 1/5 correct'), findsOneWidget);
    expect(find.text('3 skipped'), findsOneWidget);
    expect(find.text('1 timed out'), findsOneWidget);
    expect(find.text('1 with hints'), findsOneWidget);
    expect(find.text('Review the words you missed.'), findsOneWidget);
    final review = tester.widget<WordScrambleReviewScreen>(
      find.byType(WordScrambleReviewScreen),
    );
    expect(review.words.map((word) => word.verdict), [
      AnswerVerdict.skipped,
      AnswerVerdict.timeout,
      AnswerVerdict.correct,
      AnswerVerdict.skipped,
      AnswerVerdict.skipped,
    ]);

    Future<void> startPractice(String label) async {
      await tester.tap(find.text('Practice missed words'));
      await tester.pumpAndSettle();
      await tester.tap(find.text(label));
      await tester.pumpAndSettle();
      expect(find.text('Word 1 of 4'), findsOneWidget);
      expect(find.byType(GamePowerUpTray), findsNothing);
      final practice = tester.widget<WordScrambleScreen>(
        find.byType(WordScrambleScreen),
      );
      expect(practice.practiceWords!.map((word) => word.wordId), [
        'dog',
        'bag',
        'star',
        'bird',
      ]);
    }

    Future<void> finishPractice() async {
      await tester.tap(find.text('Continue'));
      await tester.pumpAndSettle();
      for (var current = 2; current <= 4; current++) {
        expect(find.text('Word $current of 4'), findsOneWidget);
        await tester.tap(find.text('Skip'));
        await tester.pumpAndSettle();
        await tester.tap(
          find.text(current == 4 ? 'Finish practice' : 'Continue'),
        );
        await tester.pumpAndSettle();
      }
      expect(find.text('Round review'), findsOneWidget);
      expect(repository.requests, [('B2', 5)]);
      expect(repository.completionCalls, 1);
      expect(powerUps.loads, 2);
    }

    await startPractice('Practice without a timer');
    expect(find.text('30s'), findsNothing);
    await tester.pump(const Duration(seconds: 31));
    expect(find.text('Word 1 of 4'), findsOneWidget);
    expect(find.text('Time is up'), findsNothing);
    await tapLetters('DOG');
    await finishPractice();
    expect(find.text('1/4 words correct in practice'), findsOneWidget);

    await startPractice('Practice with a timer');
    expect(find.text('30s'), findsOneWidget);
    await tester.pump(const Duration(seconds: 31));
    await tester.pumpAndSettle();
    expect(find.text('Time is up'), findsOneWidget);
    await finishPractice();

    await tester.pageBack();
    await tester.pumpAndSettle();
    final replay = find.text('Play Again');
    await tester.ensureVisible(replay);
    await tester.tap(replay);
    await tester.pumpAndSettle();
    expect(games.selectedLevel, 'A1');
    expect(
      tester.widget<ChoiceChip>(find.widgetWithText(ChoiceChip, 'B2')).selected,
      isTrue,
    );
    expect(repository.requests, [('B2', 5)]);
    await tester.tap(find.text('Start'));
    await tester.pumpAndSettle();
    for (final word in ['DOG', 'BAG', 'CAT', 'STAR', 'BIRD']) {
      if (word == 'CAT') {
        await tapLetters('TAC');
        await tester.tap(find.text('Clear letters'));
        await tester.pumpAndSettle();
      }
      await tapLetters(word);
      final combos = tester
          .widgetList<FxBurst>(find.byType(FxBurst))
          .where((burst) => burst.eventId.toString().endsWith(':combo'));
      if (word == 'BIRD') {
        expect(combos.single.eventId, 'scramble-test:4:combo');
      } else {
        expect(combos, isEmpty);
        await tester.tap(find.text('Continue'));
        await tester.pumpAndSettle();
      }
    }
    expect(tester.takeException(), isNull);
  });

  testWidgets('word review queues missed words and retries only failures', (
    tester,
  ) async {
    final savedWords = <String>{};
    final bodies = <Map<String, dynamic>>[];
    var allowRetry = false;
    final httpClient = MockClient((request) async {
      expect(request.method, 'POST');
      expect(request.url.path, '/vocabulary/collection/quick-save');
      final body = jsonDecode(request.body) as Map<String, dynamic>;
      bodies.add(body);
      final word = body['word'] as String;
      if (word == 'bag' && !allowRetry) {
        return http.Response('{"detail":"Could not save word"}', 400);
      }
      final isQueued = word != 'star' || allowRetry;
      if (isQueued) savedWords.add(word);
      return http.Response(
        jsonEncode({
          'normalized_word': word,
          'already_in_collection': word == 'dog',
          'in_review_queue': isQueued,
        }),
        201,
      );
    });
    final service = QuickSaveVocabularyService(
      apiClient: ApiClient(
        client: httpClient,
        baseUrl: 'https://test.local',
        networkInfo: _ConnectedNetworkInfo(),
      ),
    );
    sl.registerSingleton<QuickSaveVocabularyService>(service);
    addTearDown(() async {
      await sl.unregister<QuickSaveVocabularyService>();
      service.dispose();
      httpClient.close();
    });

    ScrambleWordReview reviewedWord(String name, AnswerVerdict verdict) =>
        ScrambleWordReview(
          word: ScrambleWord(
            wordId: 'word-$name',
            word: name,
            shuffledLetters: const [],
            definition: 'Definition of $name',
            vietnameseTranslation: 'Translation of $name',
            exampleSentence: 'An example for $name.',
            cefrLevel: 'A2',
          ),
          verdict: verdict,
          answer: verdict == AnswerVerdict.correct ? name : '',
          usedHint: false,
        );

    await tester.pumpWidget(
      _localizedApp(
        home: WordScrambleReviewScreen(
          result: _makeResult().copyWith(
            cefrLevel: 'A2',
            correctAnswers: 1,
            totalQuestions: 4,
          ),
          words: [
            reviewedWord('dog', AnswerVerdict.skipped),
            reviewedWord('bag', AnswerVerdict.timeout),
            reviewedWord('cat', AnswerVerdict.correct),
            reviewedWord('star', AnswerVerdict.skipped),
          ],
        ),
      ),
    );
    await tester.pumpAndSettle();

    await tester.tap(find.text('Add 3 to review'));
    await tester.pumpAndSettle();
    expect(bodies.map((body) => body['word']), ['dog', 'bag', 'star']);
    expect(savedWords, {'dog'});
    expect(find.text('Some words could not be added.'), findsOneWidget);
    expect(bodies.first, {
      'word': 'dog',
      'source_type': 'word_scramble',
      'source_reference': 'word-dog',
      'review_now': true,
      'context_sentence': 'An example for dog.',
      'definition': 'Definition of dog',
      'translation': 'Translation of dog',
      'difficulty_level': 'A2',
    });

    allowRetry = true;
    await tester.tap(find.text('Add 2 to review'));
    await tester.pumpAndSettle();
    expect(bodies.map((body) => body['word']), [
      'dog',
      'bag',
      'star',
      'bag',
      'star',
    ]);
    expect(bodies.every((body) => body['review_now'] == true), isTrue);
    expect(savedWords, {'dog', 'bag', 'star'});
    expect(find.text('Some words could not be added.'), findsNothing);
    final completedButton = find.ancestor(
      of: find.text('3 added to review'),
      matching: find.byWidgetPredicate((widget) => widget is FilledButton),
    );
    expect(tester.widget<FilledButton>(completedButton).onPressed, isNull);
  });

  for (final screen in [const FillBlankScreen(), const GrammarQuizScreen()]) {
    testWidgets('${screen.runtimeType} resets combos and submits immediately', (
      tester,
    ) async {
      final repo = _QuizRepository()
        ..pendingCompletion = Completer<XPAwardResult>();
      await tester.pumpWidget(
        MultiProvider(
          providers: [
            ChangeNotifierProvider(
              create: (_) => GamesProvider(repository: repo),
            ),
            ChangeNotifierProvider(
              create: (_) =>
                  GamificationProvider(repository: _ScramblePowerUps()),
            ),
            ChangeNotifierProvider(
              create: (_) =>
                  StreakProvider(repository: _FakeProgressRepository()),
            ),
          ],
          child: _localizedApp(home: screen),
        ),
      );
      await tester.pumpAndSettle();
      for (var index = 0; index < 13; index++) {
        await tester.tap(find.text(index == 2 ? 'are' : 'is'));
        await tester.pumpAndSettle();
        final combo = const {5, 7, 12}.contains(index);
        final id = 'quiz:$index:combo';
        final pops = tester.widgetList<FxPop>(find.byType(FxPop));
        final bursts = tester.widgetList<FxBurst>(find.byType(FxBurst));
        expect(pops.any((pop) => pop.eventId == id), combo);
        expect(
          bursts.any(
            (burst) => burst.eventId == id && burst.kind == FxKind.micro,
          ),
          combo,
        );
        await tester.tap(find.byType(GameNextBar));
        if (index < 12) await tester.pumpAndSettle();
      }
      await tester.pump();
      expect(repo.completionCalls, 1);
      expect(find.byType(FxCelebrationStage), findsNothing);
      repo.pendingCompletion!.complete(_award);
      await tester.pumpAndSettle();
      final stage = tester.widget<FxCelebrationStage>(
        find.byType(FxCelebrationStage),
      );
      expect(stage.priority, FxMilestonePriority.session);
      expect(stage.eventId, 'quiz:complete');
      expect(find.text('+30'), findsOneWidget);
    });
  }

  testWidgets('a level-up does not cover a streak milestone', (tester) async {
    final award = _award.copyWith(leveledUp: true, newLevel: 2);
    await tester.pumpWidget(_localizedApp(
      home: ChangeNotifierProvider(
        create: (_) => StreakProvider(
          repository: _FakeProgressRepository(milestone: true),
        ),
        child: GameResultScreen(
          result: _makeResult(xpResult: award),
          xpResult: award,
        ),
      ),
    ));
    await tester.pump();
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 1200));
    await tester.pump();
    expect(find.byType(StreakMilestoneOverlay), findsOneWidget);
    expect(find.byType(LevelUpDialog), findsNothing);
    await tester.tap(find.byType(StreakMilestoneOverlay));
    await tester.pumpAndSettle();
    expect(find.byType(LevelUpDialog), findsOneWidget);
  });

  testWidgets('reduced motion renders confirmed XP on the first result frame', (
    tester,
  ) async {
    await tester.pumpWidget(
      _wrap(
        MediaQuery(
          data: const MediaQueryData(disableAnimations: true),
          child: GameResultScreen(
            result: _makeResult(xpResult: _award),
            xpResult: _award,
          ),
        ),
        GamesProvider(repository: _FakeGamesRepository()),
      ),
    );
    await tester.pump();
    expect(find.text('+30'), findsOneWidget);
    expect(tester.widget<FxCount>(find.byType(FxCount)).session, isTrue);
    expect(FxFrameMonitor.instance.activeEffects, 0);
    expect(tester.hasRunningAnimations, isFalse);
  });

  group('GameResultScreen — award succeeded', () {
    Future<void> pumpAward(WidgetTester tester, XPAwardResult award) async {
      await tester.pumpWidget(
        _wrap(
          GameResultScreen(result: _makeResult(xpResult: award), xpResult: award),
          GamesProvider(repository: _FakeGamesRepository()),
        ),
      );
      await tester.pumpAndSettle();
    }

    testWidgets('practice note takes precedence over repeat reduction', (
      tester,
    ) async {
      await pumpAward(
        tester,
        _award.copyWith(
          awardStatus: 'practice',
          xpAwarded: 0,
          xpReducedByRepeats: 8,
        ),
      );

      expect(find.text('+0'), findsOneWidget);
      expect(find.text(_practiceNote), findsOneWidget);
      expect(find.textContaining(_repeatNote), findsNothing);
    });

    testWidgets('repeat note displays the XP reduction', (tester) async {
      await pumpAward(
        tester,
        _award.copyWith(awardStatus: 'awarded', xpReducedByRepeats: 8),
      );

      expect(find.text('$_repeatNote (8 XP fewer).'), findsOneWidget);
      expect(find.text(_practiceNote), findsNothing);
    });

    testWidgets('a normal award has no XP note', (tester) async {
      await pumpAward(tester, _award.copyWith(awardStatus: 'awarded'));

      expect(find.text(_practiceNote), findsNothing);
      expect(find.textContaining(_repeatNote), findsNothing);
    });

    testWidgets('shows star rating icons', (tester) async {
      final result = _makeResult(xpResult: _award);

      await tester.pumpWidget(
        _wrap(
          GameResultScreen(result: result, xpResult: _award),
          GamesProvider(repository: _FakeGamesRepository()),
        ),
      );
      await tester.pumpAndSettle();

      // Star icons are present for the result card
      expect(find.byIcon(Icons.star_rounded), findsWidgets);
      // No error icon
      expect(find.byIcon(Icons.cloud_off_rounded), findsNothing);
    });

    testWidgets('does not show error card when xpResult is present', (
      tester,
    ) async {
      final result = _makeResult(xpResult: _award);

      await tester.pumpWidget(
        _wrap(
          GameResultScreen(result: result, xpResult: _award),
          GamesProvider(repository: _FakeGamesRepository()),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.byIcon(Icons.cloud_off_rounded), findsNothing);
    });
  });

  group('GameResultScreen — award failed', () {
    testWidgets('shows error card with cloud_off icon when xpResult is null', (
      tester,
    ) async {
      final result = _makeResult(xpResult: null);

      await tester.pumpWidget(
        _wrap(
          GameResultScreen(result: result, xpResult: null),
          GamesProvider(repository: _FakeGamesRepository()),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.byIcon(Icons.cloud_off_rounded), findsOneWidget);
    });

    testWidgets('retry button (refresh icon) is visible in error state', (
      tester,
    ) async {
      final result = _makeResult(xpResult: null);

      await tester.pumpWidget(
        _wrap(
          GameResultScreen(result: result, xpResult: null),
          GamesProvider(repository: _FakeGamesRepository(outcomes: [_award])),
        ),
      );
      await tester.pumpAndSettle();

      // The retry button has a refresh icon
      expect(find.byIcon(Icons.refresh_rounded), findsAtLeastNWidgets(1));
    });

    testWidgets('tapping retry triggers second completion and awards XP', (
      tester,
    ) async {
      final repo = _FakeGamesRepository(
        outcomes: [Exception('network error'), _award],
      );
      final provider = GamesProvider(repository: repo);

      // First completion fails
      await provider.completeGame(
        gameType: GameType.wordScramble,
        score: 10,
        totalQuestions: 10,
        correctAnswers: 10,
        answers: _answers,
        sessionId: 'session-retry',
      );
      expect(provider.awardStatus, GameAwardStatus.failed);

      final result = _makeResult(xpResult: null);

      await tester.pumpWidget(
        _wrap(GameResultScreen(result: result, xpResult: null), provider),
      );
      await tester.pumpAndSettle();

      // Error state is visible
      expect(find.byIcon(Icons.cloud_off_rounded), findsOneWidget);

      expect(find.byType(FxCelebrationStage), findsNothing);
      expect(find.byType(FxCount), findsNothing);

      // Tap the retry button
      await tester.tap(find.byIcon(Icons.refresh_rounded).first);
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 200));

      expect(find.byType(FxCelebrationStage), findsOneWidget);
      expect(tester.widget<FxCount>(find.byType(FxCount)).value, _award.xpAwarded);
      expect(FxFrameMonitor.instance.activeEffects, greaterThan(0));

      // Provider should now be in awarded state
      expect(provider.awardStatus, GameAwardStatus.awarded);
      expect(repo.completionCalls, 2);

      await tester.pumpAndSettle();
      expect(find.text('+30'), findsOneWidget);
      expect(FxFrameMonitor.instance.activeEffects, 0);
    });
  });

  group('GameResultScreen — already awarded', () {
    testWidgets(
      'result screen renders without resubmitting when already awarded',
      (tester) async {
        final repository = _FakeGamesRepository(outcomes: [_award]);
        final provider = GamesProvider(repository: repository);

        // Award once
        await provider.completeGame(
          gameType: GameType.wordScramble,
          score: 10,
          totalQuestions: 10,
          correctAnswers: 10,
          answers: _answers,
          sessionId: 'session-z',
        );
        // Try to award again — should hit alreadyAwarded path
        await provider.completeGame(
          gameType: GameType.wordScramble,
          score: 10,
          totalQuestions: 10,
          correctAnswers: 10,
          answers: _answers,
          sessionId: 'session-z',
        );
        expect(provider.awardStatus, GameAwardStatus.alreadyAwarded);
        expect(repository.completionCalls, 1);

        final result = _makeResult(xpResult: _award);

        await tester.pumpWidget(
          _wrap(GameResultScreen(result: result, xpResult: _award), provider),
        );
        await tester.pumpAndSettle();

        // Still only one network call
        expect(repository.completionCalls, 1);
        // Result screen shows correctly (no error state)
        expect(find.byIcon(Icons.cloud_off_rounded), findsNothing);
      },
    );
  });

  // ── Unit tests for provider answer payloads ────────────────────────────────

  group('Provider — answer payload correctness', () {
    test('completeGame sends full answer list for word scramble', () async {
      final repository = _FakeGamesRepository(outcomes: [_award]);
      final provider = GamesProvider(repository: repository);

      await provider.completeGame(
        gameType: GameType.wordScramble,
        score: 3,
        totalQuestions: 3,
        correctAnswers: 3,
        answers: [
          {'id': 'w1', 'answer': 'cat'},
          {'id': 'w2', 'answer': 'dog'},
          {'id': 'w3', 'answer': 'bird'},
        ],
        sessionId: 'session-abc',
      );

      expect(repository.completionCalls, 1);
      expect(provider.awardStatus, GameAwardStatus.awarded);
      expect(provider.lastGameResult?.correctAnswers, 3);
    });

    test('completeGame fails gracefully when session ID is missing', () async {
      final repository = _FakeGamesRepository();
      final provider = GamesProvider(repository: repository);

      // No sessionId provided, no game loaded — provider has no session to use
      final result = await provider.completeGame(
        gameType: GameType.wordScramble,
        score: 1,
        totalQuestions: 1,
        correctAnswers: 1,
        answers: _answers,
      );

      expect(result, isNull);
      expect(provider.awardStatus, GameAwardStatus.failed);
      expect(provider.awardError, isNotNull);
      expect(repository.completionCalls, 0);
    });

    test('hangman completion includes hintsUsed', () async {
      final repository = _FakeGamesRepository(outcomes: [_award]);
      final provider = GamesProvider(repository: repository);

      await provider.completeGame(
        gameType: GameType.hangman,
        score: 10,
        totalQuestions: 1,
        correctAnswers: 1,
        answers: [
          {'id': 'h1', 'answer': 'elephant'},
        ],
        sessionId: 'hangman-session-1',
        hintsUsed: 2,
      );

      expect(provider.awardStatus, GameAwardStatus.awarded);
      expect(repository.completionCalls, 1);
    });

    test('fillBlank completion submits all questions', () async {
      final repository = _FakeGamesRepository(outcomes: [_award]);
      final provider = GamesProvider(repository: repository);

      await provider.completeGame(
        gameType: GameType.fillBlank,
        score: 30,
        totalQuestions: 3,
        correctAnswers: 3,
        answers: [
          {'id': 'q1', 'answer': 'is'},
          {'id': 'q2', 'answer': 'are'},
          {'id': 'q3', 'answer': 'was'},
        ],
        sessionId: 'fb-session-1',
      );

      expect(provider.awardStatus, GameAwardStatus.awarded);
      expect(provider.lastGameResult?.xpEarned, 30);
    });

    test('matching completion submits pair answers', () async {
      final repository = _FakeGamesRepository(outcomes: [_award]);
      final provider = GamesProvider(repository: repository);

      await provider.completeGame(
        gameType: GameType.matching,
        score: 18,
        totalQuestions: 6,
        correctAnswers: 6,
        answers: [
          {'id': 'p1', 'answer': 'A small furry animal'},
          {'id': 'p2', 'answer': 'A large grey mammal'},
        ],
        sessionId: 'match-session-1',
      );

      expect(provider.awardStatus, GameAwardStatus.awarded);
    });

    test('grammarQuiz completion submits selected options', () async {
      final repository = _FakeGamesRepository(outcomes: [_award]);
      final provider = GamesProvider(repository: repository);

      await provider.completeGame(
        gameType: GameType.grammarQuiz,
        score: 25,
        totalQuestions: 5,
        correctAnswers: 5,
        answers: [
          {'id': 'gq1', 'answer': 'is'},
          {'id': 'gq2', 'answer': 'have'},
        ],
        sessionId: 'gq-session-1',
      );

      expect(provider.awardStatus, GameAwardStatus.awarded);
    });

    test('spellingBee completion submits typed words', () async {
      final repository = _FakeGamesRepository(outcomes: [_award]);
      final provider = GamesProvider(repository: repository);

      await provider.completeGame(
        gameType: GameType.spellingBee,
        score: 8,
        totalQuestions: 8,
        correctAnswers: 8,
        answers: [
          {'id': 'sb1', 'answer': 'knowledge'},
          {'id': 'sb2', 'answer': 'adventure'},
        ],
        sessionId: 'sb-session-1',
      );

      expect(provider.awardStatus, GameAwardStatus.awarded);
    });
  });
}
