import 'dart:convert';
import 'dart:io';

import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/features/books/data/repositories/book_repository.dart';
import 'package:lexilingo_app/features/books/domain/entities/book_entities.dart';
import 'package:lexilingo_app/features/books/presentation/providers/book_provider.dart';
import 'package:lexilingo_app/features/books/presentation/screens/book_quiz_screen.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// Reads the shipped en.json so a missing key shows up here, not on a device.
class _DiskAssetLoader extends AssetLoader {
  const _DiskAssetLoader();

  @override
  Future<Map<String, dynamic>?> load(String path, Locale locale) async =>
      jsonDecode(File('$path/${locale.languageCode}.json').readAsStringSync())
          as Map<String, dynamic>;
}

class _FakeRepo extends BookRepository {
  _FakeRepo(this.quiz);

  final BookQuiz quiz;
  final answers = <String, int>{};
  bool replay = false;
  bool missingAward = false;
  int completions = 0;
  bool offline = false;

  @override
  Future<BookQuiz> getChapterQuiz({
    required String bookId,
    required int chapter,
    Book? book,
    String? chapterExcerpt,
  }) async => quiz;

  // The quiz ships without its key: option 0 is right, and only this
  // "server" knows it.
  @override
  Future<Map<String, dynamic>> answerQuizQuestion({
    required String quizKey,
    required String questionId,
    required int selectedIndex,
  }) async {
    answers[questionId] = selectedIndex;
    return {
      'question_id': questionId,
      'selected_index': selectedIndex,
      'correct': selectedIndex == 0,
      'correct_index': 0,
      'explanation': 'Because of reason ${questionId.substring(1)}.',
    };
  }

  @override
  Future<Map<String, dynamic>> completeQuiz({
    required String quizKey,
    String? cefrLevel,
  }) async {
    completions++;
    if (offline) throw Exception('offline');
    return {
      if (!missingAward)
        'xp_awarded':
            answers.values.where((i) => i == 0).length == quiz.questions.length
            ? 40
            : 0,
      'already_completed': replay,
    };
  }

  @override
  Future<String> fetchBookText(Book book) async => 'word ' * 4000;

  @override
  Future<UserBook?> getProgress(String bookId) async => null;

  @override
  Future<List<Bookmark>> getBookmarks(String bookId) async => const [];

  @override
  Future<String?> getDownloadedPath(String bookId) async => null;
}

BookQuiz _quiz(int n) => BookQuiz(
  bookId: 'b1',
  chapter: 1,
  xpReward: 40,
  quizKey: 'books:quiz:v2:b1:ch:1',
  questions: [
    for (var i = 0; i < n; i++)
      BookQuizQuestion(
        id: 'q$i',
        question: 'Question $i?',
        options: const ['Right', 'Wrong one', 'Wrong two'],
      ),
  ],
);

late BookProvider _provider;
late _FakeRepo _repo;

Future<void> _pump(
  WidgetTester tester,
  BookQuiz quiz, {
  ThemeData? theme,
  Size size = const Size(375, 812),
  double textScale = 1,
}) async {
  SharedPreferences.setMockInitialValues({});
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  _repo = _FakeRepo(quiz);
  _provider = BookProvider(repository: _repo);
  await _provider.openBook(const Book(id: 'b1', title: 'T', cefrLevel: 'B1'));

  await tester.pumpWidget(
    EasyLocalization(
      supportedLocales: const [Locale('en')],
      path: 'assets/i18n',
      fallbackLocale: const Locale('en'),
      startLocale: const Locale('en'),
      useOnlyLangCode: true,
      assetLoader: const _DiskAssetLoader(),
      child: Builder(
        builder: (context) => ChangeNotifierProvider.value(
          value: _provider,
          child: MaterialApp(
            theme: theme ?? AppTheme.lightTheme,
            locale: context.locale,
            supportedLocales: context.supportedLocales,
            localizationsDelegates: context.localizationDelegates,
            builder: (context, child) => MediaQuery(
              data: MediaQuery.of(
                context,
              ).copyWith(textScaler: TextScaler.linear(textScale)),
              child: child!,
            ),
            home: const BookQuizScreen(section: 1),
          ),
        ),
      ),
    ),
  );
  await tester.pumpAndSettle();
}

void main() {
  setUpAll(() async {
    GoogleFonts.config.allowRuntimeFetching = false;
    SharedPreferences.setMockInitialValues({});
    await EasyLocalization.ensureInitialized();
  });

  setUp(() {
    final original = FlutterError.onError;
    FlutterError.onError = (details) {
      if ('${details.exception}'.contains('GoogleFonts')) return;
      original?.call(details);
    };
    addTearDown(() => FlutterError.onError = original);
  });

  testWidgets('shows the first question, its options and where you are', (
    tester,
  ) async {
    await _pump(tester, _quiz(2));
    expect(find.text('Question 0?'), findsOneWidget);
    expect(find.text('Right'), findsOneWidget);
    expect(find.text('1/2'), findsOneWidget);
    expect(
      find.text('Next question'),
      findsNothing,
      reason: 'not answered yet',
    );
  });

  testWidgets('answering reveals the explanation and the next step', (
    tester,
  ) async {
    await _pump(tester, _quiz(2));
    await tester.tap(find.text('Right'));
    await tester.pumpAndSettle();
    expect(find.text('Because of reason 0.'), findsOneWidget);
    expect(find.text('Next question'), findsOneWidget);
  });

  testWidgets(
    'resizing preserves the server explanation and tapping twice advances only one question',
    (tester) async {
      await _pump(tester, _quiz(2), size: const Size(1366, 850));
      final question = find.text('Question 0?');
      final correct = find.text('Right');
      expect(
        tester.getTopLeft(correct).dx,
        greaterThan(tester.getTopRight(question).dx),
      );
      expect(find.text('Because of reason 0.'), findsNothing);
      await tester.tap(correct);
      await tester.pumpAndSettle();
      for (final size in [const Size(844, 390), const Size(390, 844)]) {
        tester.view.physicalSize = size;
        await tester.pumpAndSettle();
        expect(
          tester.getTopLeft(correct).dy,
          greaterThan(tester.getBottomLeft(question).dy),
        );
        expect(find.text('Because of reason 0.'), findsOneWidget);
        expect(_provider.gradedAnswer(0), 0);
        expect(tester.takeException(), isNull);
      }
      await tester.tap(find.text('Next question'));
      await tester.tap(find.text('Next question'));
      await tester.pumpAndSettle();
      expect(find.text('Question 1?'), findsOneWidget);
      expect(find.text('Because of reason 0.'), findsNothing);
      expect(_repo.completions, 0);
      expect(_provider.gradedAnswer(1), isNull);
      await tester.tap(find.text('Wrong two'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('See results'));
      await tester.pumpAndSettle();
      expect(_repo.completions, 1);
      expect(_provider.gradedAnswer(1), 2);
      expect(find.text('Because of reason 1.'), findsOneWidget);
      expect(find.text('1 / 2 correct'), findsOneWidget);
    },
  );

  for (final replay in [true, false]) {
    testWidgets(
      replay
          ? 'a replay never announces the previous XP award'
          : 'an absent XP receipt never falls back to the advertised reward',
      (tester) async {
        await _pump(tester, _quiz(1));
        _repo.replay = replay;
        _repo.missingAward = !replay;
        await tester.tap(find.text('Right'));
        await tester.pumpAndSettle();
        await tester.tap(find.text('See results'));
        await tester.pumpAndSettle();
        expect(_provider.quizXpAwarded, replay ? 0 : null);
        expect(find.text('1 / 1 correct'), findsOneWidget);
        expect(find.textContaining('40'), findsNothing);
        expect(find.byIcon(Icons.bolt_rounded), findsNothing);
      },
    );
  }

  testWidgets('the last question offers results instead of "next"', (
    tester,
  ) async {
    await _pump(tester, _quiz(1));
    await tester.tap(find.text('Right'));
    await tester.pumpAndSettle();
    expect(find.text('See results'), findsOneWidget);
    expect(find.text('Next question'), findsNothing);
  });

  testWidgets('retry only closes the section after the receipt arrives', (
    tester,
  ) async {
    await _pump(tester, _quiz(1));
    _repo.offline = true;
    await tester.tap(find.text('Right'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('See results'));
    await tester.pumpAndSettle();
    expect(_provider.completedQuizSections, isEmpty);
    expect(_provider.quizCompleted, isFalse);
    expect(_provider.quizXpAwarded, isNull);
    expect(find.text('Because of reason 0.'), findsOneWidget);
    _repo.offline = false;
    await tester.tap(find.text('Retry'));
    await tester.pumpAndSettle();
    expect(_provider.completedQuizSections, {1});
    expect(_provider.quizXpAwarded, 40);
    expect(_repo.completions, 2);
  });

  testWidgets('a perfect run ends on an excellent result with XP', (
    tester,
  ) async {
    await _pump(tester, _quiz(2));
    for (var i = 0; i < 2; i++) {
      await tester.tap(find.text('Right'));
      await tester.pumpAndSettle();
      await tester.tap(find.text(i == 0 ? 'Next question' : 'See results'));
      await tester.pumpAndSettle();
    }
    expect(_provider.quizXpAwarded, 40);
    expect(find.text('Excellent!'), findsOneWidget);
    expect(find.text('2 / 2 correct'), findsOneWidget);
    expect(find.text('Back to Book'), findsOneWidget);
    expect(find.textContaining('40'), findsOneWidget, reason: 'XP earned');
  });

  testWidgets('getting everything wrong says to keep reading, with no XP', (
    tester,
  ) async {
    await _pump(tester, _quiz(1));
    await tester.tap(find.text('Wrong one'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('See results'));
    await tester.pumpAndSettle();
    expect(_provider.quizXpAwarded, 0);
    expect(find.text('Keep reading!'), findsOneWidget);
    expect(find.text('0 / 1 correct'), findsOneWidget);
    expect(find.byIcon(Icons.bolt_rounded), findsNothing);
  });

  testWidgets('an empty quiz says it is not available', (tester) async {
    await _pump(tester, _quiz(0));
    expect(find.text('Quiz not available.'), findsOneWidget);
  });

  testWidgets(
    'the action button is readable on the theme accent in dark mode',
    (tester) async {
      final dark = AppTheme.darkTheme;
      await _pump(tester, _quiz(2), theme: dark);
      await tester.tap(find.text('Right'));
      await tester.pumpAndSettle();
      final button = tester.widget<FilledButton>(
        find.widgetWithText(FilledButton, 'Next question'),
      );
      final fg = button.style!.foregroundColor!.resolve({})!;
      final rendered = tester.widget<RichText>(
        find.descendant(
          of: find.text('Next question'),
          matching: find.byType(RichText),
        ),
      );
      expect(rendered.text.style?.color, fg);
      expect(
        fg,
        dark.colorScheme.onPrimary,
        reason: 'white on cyan is unreadable',
      );
    },
  );

  for (final (name, buildTheme) in <(String, ThemeData Function())>[
    ('light', () => AppTheme.lightTheme),
    ('dark', () => AppTheme.darkTheme),
  ]) {
    testWidgets('lays out at 320px and 2x text ($name)', (tester) async {
      await _pump(
        tester,
        _quiz(2),
        theme: buildTheme(),
        size: const Size(320, 640),
        textScale: 2,
      );
      await tester.tap(find.text('Right'));
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
    });
  }
}
