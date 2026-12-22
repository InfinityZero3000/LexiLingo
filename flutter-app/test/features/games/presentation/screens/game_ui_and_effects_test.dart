import 'package:confetti/confetti.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';
import 'package:lexilingo_app/features/games/data/repositories/games_repository.dart';
import 'package:lexilingo_app/features/games/domain/entities/game_entities.dart';
import 'package:lexilingo_app/features/games/presentation/providers/games_provider.dart';
import 'package:lexilingo_app/features/games/presentation/screens/matching_game_screen.dart';
import 'package:lexilingo_app/features/games/presentation/screens/word_scramble_screen.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/game_powerup_tray.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/game_progress_bar.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/letter_tile.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/inventory_item.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/leaderboard_entry.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/shop_item.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/starter_reward.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/wallet.dart';
import 'package:lexilingo_app/features/gamification/domain/repositories/gamification_repository.dart';
import 'package:lexilingo_app/features/gamification/presentation/providers/gamification_provider.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/shop_inventory_sheet.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _TestAssetLoader extends AssetLoader {
  const _TestAssetLoader();

  @override
  Future<Map<String, dynamic>?> load(String path, Locale locale) async {
    return const {
      'wordScramble': {
        'startButton': 'Start',
        'wordProgress': 'Word {current} of {total}',
        'yourAnswerLabel': 'Your answer:',
        'availableLettersLabel': 'Available letters:',
        'hintButton': 'Hint',
        'skipButton': 'Skip',
        'continueButton': 'Continue',
        'tryAgain': 'Try again',
        'clearLetters': 'Clear letters',
        'chooseLevel': 'Choose level',
        'roundDescription': 'Solve {count} words',
      },
      'matchingGame': {
        'title': 'Matching Game',
        'matchedProgress': '{matched}/{total} matched',
        'wordsColumnLabel': 'Words',
        'definitionsLabel': 'Definitions',
        'matchesLabel': 'Matches',
      },
      'games': {
        'powerUps': 'Power-ups',
        'luckyCloverActive': 'Lucky Clover Active',
        'buyAndUseNow': 'Buy & Use Now',
        'fx': {'reveal_hint': 'Revealed', 'lucky_clover': 'Lucky Clover on'},
        'answerFeedback': {
          'correctTitle': 'Correct!',
          'seeResults': 'See results',
        },
      },
      'shop': {
        'buy': 'Buy',
        'inventoryTitle': 'Inventory',
        'equipNow': 'Equip now',
        'openGames': 'Open games',
        'useInProfile': 'Equip in profile',
        'usedInGames': 'Use in {games}',
      },
      'course': {
        'difficulty': {'beginner': 'Beginner'},
      },
    };
  }
}

class _FakeGamesRepo extends GamesRepository {
  int lostResolveReplies = 0;

  /// The server ends an item after this many misses (0: never).
  int missesBeforeLoss = 0;
  final _misses = <String, int>{};

  GameAttempt? _lostAfterMisses(String itemId, Map<String, dynamic> reveal) {
    if (missesBeforeLoss == 0) return null;
    final misses = _misses[itemId] = (_misses[itemId] ?? 0) + 1;
    if (misses < missesBeforeLoss) return null;
    return GameAttempt(resolved: true, correct: false, reveal: reveal);
  }

  @override
  Future<WordScrambleGame> getWordScramble({
    String level = 'A1',
    int count = 5,
    String? unitId,
  }) async {
    return WordScrambleGame(
      sessionId: 'ws-1',
      cefrLevel: level,
      timerSeconds: 45,
      baseXpPerWord: 10,
      streakBonusThreshold: 3,
      words: [
        const ScrambleWord(
          wordId: 'water',
          word: '',
          shuffledLetters: ['E', 'R', 'A', 'T', 'W'],
          hint: 'You drink this every day',
          cefrLevel: 'A1',
        ),
        ScrambleWord(
          wordId: 'apple',
          word: '',
          shuffledLetters: ['P', 'L', 'E', 'A', 'P'],
          hint: 'A red fruit',
          cefrLevel: 'A1',
        ),
      ],
    );
  }

  @override
  Future<MatchingGame> getMatchingGame({
    String level = 'A1',
    int pairs = 4,
    String variant = 'definition',
  }) async {
    return const MatchingGame(
      sessionId: 'm-1',
      cefrLevel: 'A1',
      variant: 'definition',
      timerSeconds: 45,
      timeBonusThreshold: 0.5,
      baseXp: 20,
      pairs: [
        MatchingPair(wordId: 'w_cat', word: 'cat', matchText: ''),
        MatchingPair(wordId: 'w_dog', word: 'dog', matchText: ''),
      ],
      wordsColumn: ['cat', 'dog'],
      definitionsColumn: ['Meows', 'Barks'],
    );
  }

  @override
  Future<GameAttempt> attempt({
    required String sessionId,
    required String itemId,
    required String answer,
  }) async {
    if (sessionId == 'ws-1') {
      final ok = answer.toLowerCase() == itemId;
      if (!ok) {
        final lost = _lostAfterMisses(itemId, {'word': itemId});
        if (lost != null) return lost;
      }
      return GameAttempt(
        resolved: ok,
        correct: ok,
        reveal: ok ? {'word': itemId, 'definition': 'Def $itemId'} : const {},
      );
    }
    // Matching: cat -> Meows, dog -> Barks
    final expected = itemId == 'w_cat' ? 'Meows' : 'Barks';
    final ok = answer == expected;
    if (!ok) {
      final lost = _lostAfterMisses(itemId, {'match_text': expected});
      if (lost != null) return lost;
    }
    return GameAttempt(resolved: ok, correct: ok);
  }

  @override
  Future<GameAttempt> resolveItem({
    required String sessionId,
    required String itemId,
  }) async {
    if (lostResolveReplies > 0) {
      lostResolveReplies--;
      throw Exception('reply lost');
    }
    if (sessionId == 'm-1') {
      final trueMatch = itemId == 'w_cat' ? 'Meows' : 'Barks';
      return GameAttempt(
        resolved: true,
        correct: false,
        reveal: {'word': itemId, 'match_text': trueMatch},
      );
    }
    return GameAttempt(
      resolved: true,
      correct: false,
      reveal: {'word': itemId},
    );
  }
}

class _FakeGamificationRepo implements GamificationRepository {
  _FakeGamificationRepo({
    this.inventory = const [],
    this.effectsByInventoryId = const {},
  });

  final List<InventoryItemEntity> inventory;
  final Map<String, Map<String, dynamic>> effectsByInventoryId;
  List<String?>? lastScrambleSlots;

  @override
  Future<List<InventoryItemEntity>> getInventory() async => inventory;

  @override
  Future<Map<String, dynamic>?> useItem(
    String inventoryId, {
    String? gameSessionId,
    String? gameItemId,
    List<String?>? scrambleSlots,
    String? lessonAttemptId,
  }) async {
    lastScrambleSlots = scrambleSlots;
    return effectsByInventoryId[inventoryId];
  }

  @override
  Future<WalletEntity> getWallet() async =>
      const WalletEntity(id: 'w', userId: 'u', gems: 100);

  @override
  Future<List<ShopItemEntity>> getShopItems() async => const [];

  @override
  Future<List<WalletTransactionEntity>> getTransactions({
    int limit = 50,
    int offset = 0,
  }) async => const [];

  @override
  Future<StarterRewardEntity?> getPendingStarterReward() async => null;

  @override
  Future<bool> acknowledgeStarterReward() async => false;

  @override
  Future<bool> purchaseItem(String itemId, {int quantity = 1}) async => false;

  @override
  Future<String?> equipAvatar(String inventoryId) async =>
      'https://avatar/test.svg';

  @override
  Future<LeaderboardEntity> getLeaderboard(String league) async =>
      throw UnimplementedError();

  @override
  Future<LeagueStatusEntity> getLeagueStatus() async =>
      throw UnimplementedError();
}

Widget _app({
  required Widget home,
  required GamesProvider games,
  required GamificationProvider gamification,
}) {
  return EasyLocalization(
    supportedLocales: const [Locale('en')],
    path: 'assets/i18n',
    fallbackLocale: const Locale('en'),
    startLocale: const Locale('en'),
    useOnlyLangCode: true,
    assetLoader: const _TestAssetLoader(),
    child: Builder(
      builder: (context) => MultiProvider(
        providers: [
          ChangeNotifierProvider<GamesProvider>.value(value: games),
          ChangeNotifierProvider<GamificationProvider>.value(
            value: gamification,
          ),
        ],
        child: MaterialApp(
          scaffoldMessengerKey: AppNotifier.scaffoldMessengerKey,
          locale: context.locale,
          supportedLocales: context.supportedLocales,
          localizationsDelegates: context.localizationDelegates,
          home: home,
        ),
      ),
    ),
  );
}

void main() {
  setUpAll(() async {
    TestWidgetsFlutterBinding.ensureInitialized();
    SharedPreferences.setMockInitialValues({});
    EasyLocalization.logger.enableLevels = [];
    await EasyLocalization.ensureInitialized();
  });

  testWidgets(
    'WordScramble reveals after a typed prefix, keeps only the hint on clear and repairs duplicates',
    (tester) async {
      await tester.binding.setSurfaceSize(const Size(412, 860));
      addTearDown(() => tester.binding.setSurfaceSize(null));

      final games = GamesProvider(repository: _FakeGamesRepo());
      final repo = _FakeGamificationRepo(
        inventory: [
          InventoryItemEntity(
            id: 'inv_reveal',
            item: const ShopItemEntity(
              id: 'item_reveal',
              name: 'Magnifying Glass',
              description: 'Reveal next letter',
              category: ShopItemEntity.categoryPowerUps,
              priceGems: 8,
              iconUrl: '',
              effectType: ShopItemEntity.effectRevealHint,
            ),
            quantity: 2,
            purchasedAt: DateTime(2026),
          ),
        ],
        effectsByInventoryId: {
          'inv_reveal': {
            'item_type': 'reveal_hint',
            'reveal': {'position': 1, 'letter': 'A'},
          },
        },
      );
      final gamification = GamificationProvider(repository: repo);
      addTearDown(games.dispose);
      addTearDown(gamification.dispose);

      await tester.pumpWidget(
        _app(
          home: const WordScrambleScreen(),
          games: games,
          gamification: gamification,
        ),
      );
      await tester.pumpAndSettle();

      await tester.tap(find.text('Start'));
      await tester.pumpAndSettle();

      // Rounded GameProgressBar and always-visible GamePowerUpTray are shown
      expect(find.byType(GameProgressBar), findsWidgets);
      expect(find.byType(GamePowerUpTray), findsOneWidget);
      // No per-question ConfettiWidget mounted in WordScrambleScreen
      expect(find.byType(ConfettiWidget), findsNothing);

      Future<void> placeLetters(String letters) async {
        for (final letter in letters.split('')) {
          final tile = find.byWidgetPredicate(
            (w) => w is LetterTile && w.letter == letter,
          );
          await tester.tap(
            find.descendant(of: tile.first, matching: find.text(letter)),
          );
          await tester.pumpAndSettle();
        }
      }

      await placeLetters('W');
      await tester.tap(find.byTooltip('Magnifying Glass'));
      await tester.pumpAndSettle();
      expect(repo.lastScrambleSlots, ['W', null, null, null, null]);
      expect(find.byIcon(Icons.lock_rounded), findsOneWidget);
      expect(find.text('2/5'), findsOneWidget);
      final tray = tester.widget<GamePowerUpTray>(find.byType(GamePowerUpTray));
      expect(
        find.descendant(
          of: find.byKey(tray.feedback.answer),
          matching: find.text('A'),
        ),
        findsOneWidget,
      );

      await placeLetters('ERT');
      expect(find.text('Try again'), findsOneWidget);
      await tester.tap(find.text('Clear letters'));
      await tester.pumpAndSettle();
      expect(find.byIcon(Icons.lock_rounded), findsOneWidget);
      expect(find.text('1/5'), findsOneWidget);
      // The manual W can be placed again. A must stay locked at index 1.
      await placeLetters('WTER');
      expect(find.text('Correct!'), findsOneWidget);
      expect(find.byType(ConfettiWidget), findsNothing);

      await tester.tap(find.text('Continue'));
      await tester.pumpAndSettle();
      expect(find.byIcon(Icons.lock_rounded), findsNothing);
      await placeLetters('APLPE');
      expect(find.text('Try again'), findsOneWidget);
      // The first P is correct. Only swapping the second P with L solves APPLE.
      repo.effectsByInventoryId['inv_reveal'] = {
        'item_type': 'reveal_hint',
        'reveal': {'position': 2, 'letter': 'P', 'source_position': 3},
      };
      await tester.tap(find.byTooltip('Magnifying Glass'));
      await tester.pumpAndSettle();
      expect(repo.lastScrambleSlots, 'APLPE'.split(''));
      expect(find.text('Correct!'), findsOneWidget);
    },
  );

  testWidgets(
    'MatchingGame Lucky Clover rescue removes true match instead of corrupting remaining pair',
    (tester) async {
      await tester.binding.setSurfaceSize(const Size(412, 860));
      addTearDown(() => tester.binding.setSurfaceSize(null));

      final games = GamesProvider(repository: _FakeGamesRepo());
      final gamification = GamificationProvider(
        repository: _FakeGamificationRepo(
          inventory: [
            InventoryItemEntity(
              id: 'inv_clover',
              item: const ShopItemEntity(
                id: 'item_clover',
                name: 'Lucky Clover',
                description: 'Rescue wrong match',
                category: ShopItemEntity.categoryPowerUps,
                priceGems: 20,
                iconUrl: '',
                effectType: ShopItemEntity.effectLuckyClover,
              ),
              quantity: 1,
              purchasedAt: DateTime(2026),
            ),
          ],
          effectsByInventoryId: {
            'inv_clover': {'item_type': 'lucky_clover', 'rescue': true},
          },
        ),
      );
      addTearDown(games.dispose);
      addTearDown(gamification.dispose);

      await tester.pumpWidget(
        _app(
          home: const MatchingGameScreen(),
          games: games,
          gamification: gamification,
        ),
      );
      await tester.pumpAndSettle();

      // Activate Lucky Clover
      await tester.tap(find.byTooltip('Lucky Clover'));
      await tester.pumpAndSettle();

      // Pair 'cat' with WRONG definition 'Barks' — Lucky Clover rescues 'cat'
      await tester.tap(find.text('cat'));
      await tester.pump();
      await tester.tap(find.text('Barks'));
      await tester.pumpAndSettle();

      // 'cat' and its TRUE definition ('Meows') were removed, leaving 'dog' and 'Barks' intact!
      expect(find.text('dog'), findsOneWidget);
      expect(find.text('Barks'), findsOneWidget);
      expect(find.text('Meows'), findsNothing);
    },
  );

  testWidgets(
    'MatchingGame keeps the clover on its pair when the rescue reply is lost',
    (tester) async {
      await tester.binding.setSurfaceSize(const Size(412, 860));
      addTearDown(() => tester.binding.setSurfaceSize(null));

      final games = GamesProvider(
        repository: _FakeGamesRepo()..lostResolveReplies = 1,
      );
      final gamification = GamificationProvider(
        repository: _FakeGamificationRepo(
          inventory: [
            InventoryItemEntity(
              id: 'inv_clover',
              item: const ShopItemEntity(
                id: 'item_clover',
                name: 'Lucky Clover',
                description: 'Rescue wrong match',
                category: ShopItemEntity.categoryPowerUps,
                priceGems: 20,
                iconUrl: '',
                effectType: ShopItemEntity.effectLuckyClover,
              ),
              quantity: 1,
              purchasedAt: DateTime(2026),
            ),
          ],
          effectsByInventoryId: {
            'inv_clover': {'item_type': 'lucky_clover', 'rescue': true},
          },
        ),
      );
      addTearDown(games.dispose);
      addTearDown(gamification.dispose);

      await tester.pumpWidget(
        _app(
          home: const MatchingGameScreen(),
          games: games,
          gamification: gamification,
        ),
      );
      await tester.pumpAndSettle();

      // Activate Lucky Clover
      await tester.tap(find.byTooltip('Lucky Clover'));
      await tester.pumpAndSettle();

      Future<void> pair(String word, String definition) async {
        await tester.tap(find.text(word));
        await tester.pump();
        await tester.tap(find.text(definition));
        await tester.pumpAndSettle();
      }

      await pair('cat', 'Barks');
      // A miss elsewhere must not spend the clover the server may hold on 'cat'.
      await pair('dog', 'Meows');
      expect(find.text('Lucky Clover Active'), findsOneWidget);
      await pair('cat', 'Barks');

      expect(find.text('Lucky Clover Active'), findsNothing);
      expect(find.text('dog'), findsOneWidget);
      expect(find.text('Meows'), findsNothing);
    },
  );

  testWidgets(
    'MatchingGame locks a pair the server ended after three misses',
    (tester) async {
      await tester.binding.setSurfaceSize(const Size(412, 860));
      addTearDown(() => tester.binding.setSurfaceSize(null));

      final games = GamesProvider(
        repository: _FakeGamesRepo()..missesBeforeLoss = 3,
      );
      final gamification = GamificationProvider(
        repository: _FakeGamificationRepo(),
      );
      addTearDown(games.dispose);
      addTearDown(gamification.dispose);

      await tester.pumpWidget(
        _app(
          home: const MatchingGameScreen(),
          games: games,
          gamification: gamification,
        ),
      );
      await tester.pumpAndSettle();

      for (var i = 0; i < 3; i++) {
        await tester.tap(find.text('cat'));
        await tester.pump();
        await tester.tap(find.text('Barks'));
        await tester.pumpAndSettle();
        await tester.pump(const Duration(milliseconds: 800));
      }

      // 'cat' left with its true match; 'dog' and 'Barks' are still to play.
      expect(find.text('Meows'), findsNothing);
      expect(find.text('dog'), findsOneWidget);
      expect(find.text('Barks'), findsOneWidget);
    },
  );

  testWidgets('WordScramble moves on after the third miss', (tester) async {
    await tester.binding.setSurfaceSize(const Size(412, 860));
    addTearDown(() => tester.binding.setSurfaceSize(null));

    final games = GamesProvider(
      repository: _FakeGamesRepo()..missesBeforeLoss = 3,
    );
    final gamification = GamificationProvider(
      repository: _FakeGamificationRepo(),
    );
    addTearDown(games.dispose);
    addTearDown(gamification.dispose);

    await tester.pumpWidget(
      _app(
        home: const WordScrambleScreen(),
        games: games,
        gamification: gamification,
      ),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.text('Start'));
    await tester.pumpAndSettle();

    Future<void> placeLetters(String letters) async {
      for (final letter in letters.split('')) {
        final tile = find.byWidgetPredicate(
          (w) => w is LetterTile && w.letter == letter,
        );
        await tester.tap(
          find.descendant(of: tile.first, matching: find.text(letter)),
        );
        await tester.pumpAndSettle();
      }
    }

    for (var i = 0; i < 3; i++) {
      if (i > 0) {
        await tester.tap(find.text('Clear letters'));
        await tester.pumpAndSettle();
      }
      await placeLetters('ERATW');
    }

    expect(find.text('Continue'), findsOneWidget);
    expect(find.text('Try again'), findsNothing);
  });

  testWidgets(
    'ShopInventorySheet displays Equip for avatars and Open games for game power-ups',
    (tester) async {
      final games = GamesProvider(repository: _FakeGamesRepo());
      final gamification = GamificationProvider(
        repository: _FakeGamificationRepo(
          inventory: [
            InventoryItemEntity(
              id: 'inv_avatar',
              item: const ShopItemEntity(
                id: 'av1',
                name: 'Sunny Avatar',
                description: 'Avatar',
                category: ShopItemEntity.categoryCosmetics,
                priceGems: 10,
                iconUrl: 'https://avatar/sunny.png',
                effectType: ShopItemEntity.effectAvatar,
                effects: {'avatar_url': 'https://avatar/sunny.png'},
              ),
              quantity: 1,
              purchasedAt: DateTime(2026),
            ),
            InventoryItemEntity(
              id: 'inv_freeze',
              item: const ShopItemEntity(
                id: 'tf1',
                name: 'Time Freeze',
                description: 'Pause timer',
                category: ShopItemEntity.categoryPowerUps,
                priceGems: 10,
                iconUrl: '',
                effectType: ShopItemEntity.effectTimeFreeze,
              ),
              quantity: 2,
              purchasedAt: DateTime(2026),
            ),
          ],
        ),
      );
      await gamification.loadInventory();
      addTearDown(games.dispose);
      addTearDown(gamification.dispose);

      await tester.pumpWidget(
        _app(
          home: const Scaffold(body: ShopInventorySheet()),
          games: games,
          gamification: gamification,
        ),
      );
      await tester.pumpAndSettle();

      expect(find.text('Equip now'), findsOneWidget);
      expect(find.text('Open games'), findsOneWidget);
    },
  );
}
