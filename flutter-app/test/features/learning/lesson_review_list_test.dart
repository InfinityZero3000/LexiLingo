import 'dart:convert';
import 'dart:io';

import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/features/learning/domain/entities/lesson_review_item.dart';
import 'package:lexilingo_app/features/learning/presentation/widgets/lesson_review_list.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _EnglishAssets extends AssetLoader {
  const _EnglishAssets();

  @override
  Future<Map<String, dynamic>> load(String path, Locale locale) async =>
      jsonDecode(File('assets/i18n/en.json').readAsStringSync())
          as Map<String, dynamic>;
}

const _items = [
  LessonReviewItem(
    index: 0,
    question: 'First question',
    userAnswer: 'right',
    status: LessonReviewStatus.correct,
  ),
  LessonReviewItem(
    index: 1,
    question: 'Second question with enough words to wrap onto several lines',
    userAnswer: 'incorrect',
    correctAnswer: 'a longer answer that wraps',
    explanation: 'Read the passage again.',
    status: LessonReviewStatus.wrong,
  ),
  LessonReviewItem(
    index: 2,
    question: 'Third question',
    userAnswer: '',
    status: LessonReviewStatus.skipped,
  ),
];

void main() {
  setUpAll(() async {
    SharedPreferences.setMockInitialValues({});
    await EasyLocalization.ensureInitialized();
  });

  Future<void> showReview(
    WidgetTester tester,
    List<LessonReviewItem> items,
  ) async {
    await tester.binding.setSurfaceSize(const Size(360, 800));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    await tester.pumpWidget(
      EasyLocalization(
        supportedLocales: const [Locale('en')],
        startLocale: const Locale('en'),
        path: 'unused',
        saveLocale: false,
        assetLoader: const _EnglishAssets(),
        child: Builder(
          builder: (context) => MaterialApp(
            locale: context.locale,
            supportedLocales: context.supportedLocales,
            localizationsDelegates: context.localizationDelegates,
            home: Scaffold(
              body: MediaQuery(
                data: MediaQuery.of(context).copyWith(
                  textScaler: const TextScaler.linear(1.6),
                ),
                child: SingleChildScrollView(
                  padding: const EdgeInsets.all(AppSpacing.xl),
                  child: LessonReviewList(items: items),
                ),
              ),
            ),
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
  }

  Future<void> select(WidgetTester tester, String label) async {
    final chip = find.text(label);
    await tester.ensureVisible(chip);
    await tester.pumpAndSettle();
    await tester.tap(chip);
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
  }

  testWidgets('filters answers at 360px and 1.6x without revealing skips', (
    tester,
  ) async {
    await showReview(tester, _items);
    expect(find.text('First question'), findsOneWidget);
    await select(tester, 'Wrong (1)');
    expect(find.text('First question'), findsNothing);
    expect(find.text('Third question'), findsNothing);
    expect(find.text('Your answer: incorrect'), findsOneWidget);
    expect(
      find.text('Correct answer: a longer answer that wraps'),
      findsOneWidget,
    );
    expect(find.text('Read the passage again.'), findsOneWidget);

    await select(tester, 'Skipped (1)');
    expect(find.text('Third question'), findsOneWidget);
    expect(find.text('Skipped'), findsOneWidget);
    expect(find.textContaining('Correct answer'), findsNothing);
    expect(find.textContaining('Your answer'), findsNothing);

    await select(tester, 'All (3)');
    expect(find.text('First question'), findsOneWidget);
    expect(find.text(_items[1].question), findsOneWidget);
    await tester.drag(find.byType(ListView), const Offset(0, -350));
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
    expect(find.text('Third question'), findsOneWidget);
  });

  testWidgets('a filter with no matches shows the empty state', (tester) async {
    await showReview(tester, [_items.last]);
    await select(tester, 'Wrong (0)');
    expect(find.text('No questions match this filter.'), findsOneWidget);
  });
}
