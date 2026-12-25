import 'dart:convert';
import 'dart:io';

import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/widgets/app_loader.dart';
import 'package:lexilingo_app/features/learning/domain/entities/productive_feedback.dart';
import 'package:lexilingo_app/features/learning/presentation/widgets/productive_feedback_card.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _EnglishAssets extends AssetLoader {
  const _EnglishAssets();

  @override
  Future<Map<String, dynamic>> load(String path, Locale locale) async =>
      jsonDecode(File('assets/i18n/en.json').readAsStringSync())
          as Map<String, dynamic>;
}

const _criteria = [
  FeedbackCriterion(
    criterion: 'task_fulfilment',
    band: FeedbackBand.strong,
    quote: 'because it helps me relax',
  ),
  FeedbackCriterion(
    criterion: 'coherence',
    band: FeedbackBand.partly,
    quote: 'after work because',
  ),
  FeedbackCriterion(
    criterion: 'grammar',
    band: FeedbackBand.focus,
    quote: 'I like cycling',
  ),
  FeedbackCriterion(
    criterion: 'vocabulary',
    band: FeedbackBand.focus,
    quote: 'cycling after work',
  ),
];

ProductiveFeedbackItem _item(
  FeedbackStatus status, {
  FeedbackKind kind = FeedbackKind.writing,
  String id = 'w1',
  List<FeedbackCriterion> criteria = const [],
  String? heard,
  FeedbackBand? band,
}) => ProductiveFeedbackItem(
  questionId: id,
  kind: kind,
  status: status,
  criteria: criteria,
  heard: heard,
  band: band,
);

void main() {
  setUpAll(() async {
    SharedPreferences.setMockInitialValues({});
    await EasyLocalization.ensureInitialized();
  });

  Future<void> show(
    WidgetTester tester,
    List<ProductiveFeedbackItem> items, {
    bool settle = true,
  }) async {
    await tester.binding.setSurfaceSize(const Size(360, 900));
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
              body: SingleChildScrollView(
                padding: const EdgeInsets.all(16),
                child: ProductiveFeedbackNotes(items: items),
              ),
            ),
          ),
        ),
      ),
    );
    if (settle) {
      await tester.pumpAndSettle();
    } else {
      await tester.pump(const Duration(milliseconds: 100));
    }
    expect(tester.takeException(), isNull);
  }

  void expectNoScore(WidgetTester tester) {
    expect(
      find.textContaining(RegExp(r'%|\d+\s*/\s*\d+|\bpass')),
      findsNothing,
    );
  }

  testWidgets('a graded answer shows each criterion with its quote and tip', (
    tester,
  ) async {
    await show(tester, [_item(FeedbackStatus.ready, criteria: _criteria)]);
    expect(find.text("Lexi's notes on your writing"), findsOneWidget);
    expect(
      find.text(
        'AI feedback, may be imperfect. It does not change your score or level.',
      ),
      findsOneWidget,
    );
    for (final name in ['Task', 'Flow of ideas', 'Grammar', 'Vocabulary']) {
      expect(find.text(name), findsOneWidget);
    }
    expect(find.text('Strong'), findsOneWidget);
    expect(find.text('Getting there'), findsOneWidget);
    expect(find.text('Work on this'), findsNWidgets(2));
    expect(find.text('because it helps me relax'), findsOneWidget);
    expect(find.text('I like cycling'), findsOneWidget);
    expect(
      find.text(
        'Add a linking word such as because, but or then to join your ideas.',
      ),
      findsOneWidget,
    );
    expectNoScore(tester);
  });

  testWidgets('a read-aloud note shows what Lexi heard and a band', (
    tester,
  ) async {
    await show(tester, [
      _item(
        FeedbackStatus.ready,
        kind: FeedbackKind.readAloud,
        id: 'r1',
        heard: 'i have twenty one apples',
        band: FeedbackBand.partly,
      ),
    ]);
    expect(find.text("Lexi's notes on your reading aloud"), findsOneWidget);
    expect(find.text('Lexi heard: "i have twenty one apples"'), findsOneWidget);
    expect(find.text('Getting there'), findsOneWidget);
    expectNoScore(tester);
  });

  testWidgets('pending, own-words and unavailable have their own wording', (
    tester,
  ) async {
    await show(tester, [_item(FeedbackStatus.pending)], settle: false);
    expect(find.text('Lexi is reading your answer…'), findsOneWidget);
    expect(find.byType(AppLoader), findsOneWidget);

    await show(tester, [_item(FeedbackStatus.ownWords)]);
    expect(
      find.text('Write it in your own words to get notes'),
      findsOneWidget,
    );

    await show(tester, [_item(FeedbackStatus.unavailable)]);
    expect(find.text("Notes aren't available for this answer"), findsOneWidget);
    expect(find.byType(AppLoader), findsNothing);
  });

  testWidgets('several answers sit in one card with a divider', (tester) async {
    await show(tester, [
      _item(FeedbackStatus.ready, criteria: _criteria),
      _item(FeedbackStatus.ownWords, id: 'w2'),
    ]);
    expect(find.text("Lexi's notes on your writing"), findsOneWidget);
    expect(find.byType(Divider), findsOneWidget);
  });

  testWidgets('nothing at all renders no card', (tester) async {
    await show(tester, const []);
    expect(find.byType(Card), findsNothing);
  });

  test('an unreadable entry is dropped and no score field is parsed', () {
    expect(ProductiveFeedbackItem.tryParse('x'), isNull);
    expect(
      ProductiveFeedbackItem.tryParse({
        'question_id': 'q',
        'kind': 'essay',
        'status': 'ready',
      }),
      isNull,
    );
    final item = ProductiveFeedbackItem.tryParse({
      'question_id': 'q',
      'kind': 'writing',
      'status': 'ready',
      'score': 91,
      'criteria': [
        {'criterion': 'grammar', 'band': 'strong', 'quote': 'I like it'},
        {'criterion': 'grammar', 'band': 'excellent', 'quote': 'x'},
      ],
    })!;
    expect(item.criteria.single.band, FeedbackBand.strong);
    expect(item.status, FeedbackStatus.ready);
  });

  test('every locale carries the same feedback keys with a text slot', () {
    Set<String> flat(Object? node, String prefix) => node is Map
        ? {for (final e in node.entries) ...flat(e.value, '$prefix.${e.key}')}
        : {prefix};
    Map<String, dynamic> load(String code) =>
        (jsonDecode(File('assets/i18n/$code.json').readAsStringSync())
                as Map<String, dynamic>)['lesson']['feedback']
            as Map<String, dynamic>;
    final english = flat(load('en'), 'feedback');
    expect(english.length, 29);
    for (final code in ['vi', 'es', 'fr', 'ja', 'ko', 'zh']) {
      final data = load(code);
      expect(flat(data, 'feedback'), english, reason: code);
      expect(data['heard'], contains('{text}'), reason: code);
      expect(data['disclaimer'], isNot(load('en')['disclaimer']), reason: code);
    }
  });
}
