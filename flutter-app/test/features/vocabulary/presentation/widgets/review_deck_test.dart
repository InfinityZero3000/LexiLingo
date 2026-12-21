import 'dart:io';
import 'dart:ui' as ui;

import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/features/progress/presentation/providers/streak_provider.dart';
import 'package:lexilingo_app/features/voice/presentation/providers/tts_settings_provider.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/providers/flashcard_provider.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/screens/flashcard_review_screen.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/widgets/review_quality_buttons.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/review_session_entity.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/user_vocabulary_entity.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/vocabulary_item_entity.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/screens/session_complete_screen.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/widgets/flashcard_widget.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/widgets/review_deck.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/widgets/session_header.dart';

ReviewCardEntity _card(String word) => ReviewCardEntity(
  userVocabulary: UserVocabularyEntity(
    id: word,
    userId: 'u',
    vocabularyId: word,
    status: VocabularyStatus.learning,
    nextReviewDate: DateTime(2026),
    addedAt: DateTime(2026),
  ),
  vocabularyItem: VocabularyItemEntity(
    id: word,
    word: word,
    definition: 'someone who speaks or acts for other people',
    pronunciation: '/ˌreprɪˈzentətɪv/',
    partOfSpeech: 'noun',
    difficultyLevel: 'B2',
    createdAt: DateTime(2026),
  ),
);

ReviewSessionEntity _session({required int total, int reviewed = 0}) =>
    ReviewSessionEntity(
      cards: [for (var i = 0; i < total; i++) _card('word$i')],
      startedAt: DateTime(2026),
      totalCards: total,
      reviewedCards: reviewed,
      correctCount: reviewed,
      totalXpEarned: reviewed * 10,
    );

Future<AnimationController> _pump(
  WidgetTester tester,
  ReviewSessionEntity session, {
  double width = 390,
}) async {
  tester.view.physicalSize = Size(width, 800);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  final exit = AnimationController(
    vsync: tester,
    duration: const Duration(milliseconds: 320),
  );
  addTearDown(exit.dispose);
  await tester.pumpWidget(
    MaterialApp(
      theme: ThemeData(fontFamily: 'Roboto'),
      home: Scaffold(
        body: RepaintBoundary(
          key: const Key('shot'),
          child: ColoredBox(
            color: const Color(0xFFF4F7FB),
            child: Column(
              children: [
                const SizedBox(height: 12),
                SessionHeader(session: session),
                Expanded(
                  child: Center(
                    child: Padding(
                      padding: const EdgeInsets.symmetric(horizontal: 28),
                      child: ReviewDeck(
                        behind: session.remainingCards - 1,
                        exit: exit,
                        child: FlashcardWidget(
                          card: session.currentCard!,
                          isFlipped: false,
                          onTap: () {},
                        ),
                      ),
                    ),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    ),
  );
  await tester.pump(const Duration(milliseconds: 400));
  return exit;
}

class _NoStrings extends AssetLoader {
  const _NoStrings();
  @override
  Future<Map<String, dynamic>> load(String path, Locale locale) async => {};
}

/// The card's back reads `context.locale`, so it needs the real scope.
Widget _localized(Widget child) => EasyLocalization(
  supportedLocales: const [Locale('en')],
  path: 'unused',
  fallbackLocale: const Locale('en'),
  startLocale: const Locale('en'),
  assetLoader: const _NoStrings(),
  child: Builder(
    builder: (context) => MaterialApp(
      locale: context.locale,
      supportedLocales: context.supportedLocales,
      localizationsDelegates: context.localizationDelegates,
      home: Scaffold(body: child),
    ),
  ),
);

class _Streak extends Fake with ChangeNotifier implements StreakProvider {
  @override
  Future<bool> updateStreak() async => false;
  @override
  bool get milestoneJustReached => false;
}

class _Review extends Fake with ChangeNotifier implements FlashcardProvider {
  _Review(int total) : currentSession = _session(total: total);

  final ratings = <ReviewQuality>[];
  @override
  ReviewSessionEntity currentSession;
  @override
  bool isCardFlipped = false;
  @override
  bool get isLoading => false;
  @override
  bool get isSaving => false;
  @override
  int get unsavedCount => 0;
  @override
  bool get completedDeck => currentSession.isCompleted;
  @override
  bool get hasSession => true;
  @override
  String? get errorMessage => null;
  @override
  bool get nothingDue => false;
  @override
  int resetEpoch = 0;
  @override
  bool isStale(int epoch) => epoch != resetEpoch;

  @override
  void flipCard() {
    isCardFlipped = !isCardFlipped;
    notifyListeners();
  }

  @override
  Future<void> submitReview(ReviewQuality quality) async {
    ratings.add(quality);
    currentSession = currentSession.copyWith(
      reviewedCards: ratings.length,
      completedAt: ratings.length == currentSession.totalCards
          ? DateTime(2026, 1, 1, 0, 1)
          : null,
    );
    isCardFlipped = false;
    notifyListeners();
  }
}

Future<_Review> _openReview(
  WidgetTester tester, {
  Size size = const Size(412, 900),
  int total = 3,
  bool reduced = false,
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  final provider = _Review(total);
  addTearDown(provider.dispose);
  await tester.pumpWidget(
    ChangeNotifierProvider<StreakProvider>(
      create: (_) => _Streak(),
      child: _localized(
        MultiProvider(
          providers: [
            ChangeNotifierProvider<FlashcardProvider>.value(value: provider),
            ChangeNotifierProvider(create: (_) => TtsSettingsProvider()),
          ],
          child: Theme(
            data: ThemeData.dark(),
            child: Builder(
              builder: (context) => MediaQuery(
                data: MediaQuery.of(context).copyWith(
                  disableAnimations: reduced,
                  textScaler: TextScaler.linear(reduced ? 2 : 1),
                ),
                child: const FlashcardReviewScreen(),
              ),
            ),
          ),
        ),
      ),
    ),
  );
  await tester.pumpAndSettle();
  expect(find.byType(FlashcardWidget).hitTestable(), findsOneWidget);
  await tester.tap(find.byType(FlashcardWidget));
  await tester.pump();
  if (!reduced) await tester.pumpAndSettle();
  expect(find.text('vocabulary.tapToReveal'), findsNothing);
  return provider;
}

Finder _layers() => find.byWidgetPredicate(
  (w) =>
      w.key is ValueKey<String> &&
      (w.key! as ValueKey<String>).value.startsWith('deck-layer-'),
);

void main() {
  final fontDir =
      '${Platform.environment['FLUTTER_ROOT'] ?? '/usr/local/share/flutter'}'
      '/bin/cache/artifacts/material_fonts';
  final hasFont = File('$fontDir/Roboto-Regular.ttf').existsSync();

  setUpAll(() async {
    SharedPreferences.setMockInitialValues({});
    EasyLocalization.logger.enableLevels = [];
    await EasyLocalization.ensureInitialized();
    // Ahem (the default test font) is a full em wide and reports overflows
    // no device has.
    if (!hasFont) return;
    final loader = FontLoader('Roboto');
    for (final f in ['Regular', 'Bold']) {
      final bytes = File('$fontDir/Roboto-$f.ttf').readAsBytesSync();
      loader.addFont(Future.value(ByteData.sublistView(bytes)));
    }
    await loader.load();
  });

  testWidgets('self-rated cards show progress and XP without a grade', (
    tester,
  ) async {
    final session = _session(
      total: 37,
      reviewed: 37,
    ).copyWith(correctCount: 32, completedAt: DateTime(2026, 1, 1, 0, 2));
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(body: SessionHeader(session: session)),
      ),
    );
    expect(find.text('37/37'), findsOneWidget);
    expect(find.text('+370'), findsOneWidget);
    expect(find.byIcon(Icons.check_circle_rounded), findsNothing);
    expect(find.text('32'), findsNothing);

    for (final quiz in [false, true]) {
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: SingleChildScrollView(
              child: ReviewSessionStats(
                key: ValueKey(quiz),
                session: session,
                isQuiz: quiz,
              ),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('flashcard.wordsReviewed'), findsOneWidget);
      expect(find.text('flashcard.xpEarned'), findsOneWidget);
      expect(find.text('flashcard.timeSpent'), findsOneWidget);
      for (final key in ['correctAnswers', 'accuracySubtitle']) {
        expect(
          find.text('flashcard.$key'),
          quiz ? findsOneWidget : findsNothing,
        );
      }
    }
  });

  testWidgets('the pile shows what is left, never more than it has', (
    tester,
  ) async {
    await _pump(tester, _session(total: 29));
    expect(_layers(), findsNWidgets(3)); // two fanned + the one that stays put

    await _pump(tester, _session(total: 3, reviewed: 1));
    expect(_layers(), findsNWidgets(1));

    await _pump(tester, _session(total: 3, reviewed: 2));
    expect(_layers(), findsNothing); // last card stands alone
  });

  testWidgets('throwing the top card moves it off and the pile up', (
    tester,
  ) async {
    final exit = await _pump(tester, _session(total: 29));
    final card = find.byType(FlashcardWidget);
    final before = tester.getCenter(card).dx;

    exit.value = 1;
    await tester.pump();

    expect(tester.getCenter(card).dx, lessThan(before - 300));
    expect(tester.takeException(), isNull);
  });

  testWidgets('header and deck fit a 320px phone', skip: !hasFont, (
    tester,
  ) async {
    await _pump(tester, _session(total: 120, reviewed: 99), width: 320);
    expect(tester.takeException(), isNull);
  });

  testWidgets('a new card is face up at once, never mid-flip', (tester) async {
    Widget host(String word, {required bool flipped}) => _localized(
      FlashcardWidget(
        key: ValueKey(word),
        card: _card(word),
        isFlipped: flipped,
        onTap: () {},
      ),
    );

    await tester.pumpWidget(host('alpha', flipped: true));
    await tester.pumpAndSettle();
    expect(find.text('vocabulary.tapToReveal'), findsNothing); // on its back

    await tester.pumpWidget(host('beta', flipped: false));
    await tester.pump(); // one frame: no flip-back to sit through

    expect(find.text('vocabulary.tapToReveal'), findsOneWidget);
    expect(
      find.text('someone who speaks or acts for other people'),
      findsNothing,
    );
  });

  testWidgets('flipping takes the card to its back and stays there', (
    tester,
  ) async {
    Widget host({required bool flipped}) => _localized(
      FlashcardWidget(
        key: const ValueKey('w'),
        card: _card('gamma'),
        isFlipped: flipped,
        onTap: () {},
      ),
    );
    await tester.pumpWidget(host(flipped: false));
    await tester.pumpAndSettle();
    await tester.pumpWidget(host(flipped: true));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 200));
    expect(find.text('vocabulary.tapToReveal'), findsOneWidget); // before 90°
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('vocabulary.tapToReveal'), findsNothing);
    expect(find.text('gamma'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'the same flipped card moves between layouts and only rated words enter the desktop history',
    (tester) async {
      final provider = await _openReview(tester, size: const Size(1366, 850));
      final card = find.byType(FlashcardWidget);
      final original = tester.element(card);
      final session = provider.currentSession;
      final controls = find.byType(ReviewQualityButtons);
      final history = find.text('flashcard.wordsReviewed');
      expect(
        tester.getTopLeft(controls).dx,
        greaterThan(tester.getTopRight(card).dx),
      );
      expect(history, findsNothing);
      for (final size in [const Size(844, 390), const Size(390, 844)]) {
        tester.view.physicalSize = size;
        await tester.pumpAndSettle();
        expect(tester.element(card), same(original));
        expect(provider.currentSession, same(session));
        expect(tester.widget<FlashcardWidget>(card).isFlipped, isTrue);
        expect(
          tester.getTopLeft(controls).dy,
          greaterThanOrEqualTo(tester.getBottomLeft(card).dy),
        );
        expect(find.text('flashcard.cardsRemaining'), findsNothing);
        expect(tester.takeException(), isNull);
      }
      await tester.tap(find.text('flashcard.goodDifficulty'));
      await tester.pumpAndSettle();
      expect(provider.ratings, [ReviewQuality.good]);
      expect(find.text('word1'), findsOneWidget);
      tester.view.physicalSize = const Size(1366, 850);
      await tester.pumpAndSettle();
      expect(history, findsOneWidget);
      expect(find.text('word0'), findsOneWidget);
      expect(find.text('word2'), findsNothing);
      expect(find.textContaining('%'), findsNothing);
      expect(find.byIcon(Icons.check_circle_rounded), findsNothing);
      expect(controls, findsNothing);
      await tester.tap(find.byIcon(Icons.flip_rounded));
      await tester.pumpAndSettle();
      expect(tester.widget<FlashcardWidget>(card).isFlipped, isTrue);
      expect(controls, findsOneWidget);
      expect(provider.ratings, [ReviewQuality.good]);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'two quick ratings submit once and the next card starts face up',
    (tester) async {
      final provider = await _openReview(tester);
      await tester.tap(find.text('flashcard.goodDifficulty'));
      await tester.tap(find.text('flashcard.again'));
      await tester.pump();
      expect(
        tester
            .widget<ReviewQualityButtons>(find.byType(ReviewQualityButtons))
            .selected,
        ReviewQuality.good,
      );
      expect(FxFrameMonitor.instance.activeEffects, greaterThan(0));
      await tester.pumpAndSettle();
      expect(provider.ratings, [ReviewQuality.good]);
      expect(find.text('1/3'), findsOneWidget);
      expect(find.text('vocabulary.tapToReveal'), findsOneWidget);
      expect(FxFrameMonitor.instance.activeEffects, 0);
    },
  );

  testWidgets('final confirmed deck rating opens one shared celebration', (
    tester,
  ) async {
    final provider = await _openReview(tester, total: 1);
    await tester.tap(find.text('flashcard.goodDifficulty'));
    await tester.pumpAndSettle();
    expect(provider.ratings, [ReviewQuality.good]);
    expect(find.byType(SessionCompleteScreen), findsOneWidget);
    expect(find.byType(FxCelebrationStage), findsOneWidget);
    expect(find.byIcon(Icons.style_rounded), findsOneWidget);
    expect(FxFrameMonitor.instance.activeEffects, 0);
  });

  testWidgets('disposing the screen mid-exit cancels the outgoing rating', (
    tester,
  ) async {
    final provider = await _openReview(tester);
    await tester.tap(find.text('flashcard.again'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    await tester.pumpWidget(const SizedBox());
    await tester.pumpAndSettle();
    expect(provider.ratings, isEmpty);
    expect(FxFrameMonitor.instance.activeEffects, 0);
    expect(tester.hasRunningAnimations, isFalse);
    expect(tester.takeException(), isNull);
  });

  testWidgets('an account reset during the exit discards the stale rating', (
    tester,
  ) async {
    final provider = await _openReview(tester);
    await tester.tap(find.text('flashcard.again'));
    await tester.pump();
    provider.resetEpoch++;
    await tester.pumpAndSettle();
    expect(provider.ratings, isEmpty);
    expect(FxFrameMonitor.instance.activeEffects, 0);
  });

  for (final size in [const Size(320, 568), const Size(568, 320)]) {
    testWidgets(
      'reduced motion at 2x reveals and advances immediately on $size',
      (tester) async {
        final provider = await _openReview(tester, size: size, reduced: true);
        expect(_layers(), findsNothing);
        final again = find.text('flashcard.again');
        await tester.ensureVisible(again);
        await tester.pumpAndSettle();
        await tester.tap(again);
        await tester.pump();
        expect(provider.ratings, [ReviewQuality.hard]);
        expect(find.byType(FlashcardWidget).hitTestable(), findsOneWidget);
        expect(find.text('1/3'), findsOneWidget);
        expect(find.text('vocabulary.tapToReveal'), findsOneWidget);
        expect(FxFrameMonitor.instance.activeEffects, 0);
        expect(tester.takeException(), isNull);
      },
    );
  }

  testWidgets('shot', skip: Platform.environment['DECK_SHOT'] == null, (
    tester,
  ) async {
    debugDisableShadows = false;
    await _pump(tester, _session(total: 29, reviewed: 3));
    debugDisableShadows = true;
    final b = tester.renderObject<RenderRepaintBoundary>(
      find.byKey(const Key('shot')),
    );
    await tester.runAsync(() async {
      final img = await b.toImage(pixelRatio: 2);
      final data = await img.toByteData(format: ui.ImageByteFormat.png);
      File(
        Platform.environment['DECK_SHOT']!,
      ).writeAsBytesSync(data!.buffer.asUint8List());
    });
  });
}
