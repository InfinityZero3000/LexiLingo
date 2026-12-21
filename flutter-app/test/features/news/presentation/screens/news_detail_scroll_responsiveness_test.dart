import 'dart:convert';
import 'dart:io';

import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/widgets/quick_save_long_press.dart';
import 'package:lexilingo_app/features/news/domain/entities/news_entities.dart';
import 'package:lexilingo_app/features/news/presentation/screens/news_detail_screen.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _Translations extends AssetLoader {
  const _Translations();

  @override
  Future<Map<String, dynamic>> load(String path, Locale locale) async =>
      jsonDecode(File('$path/en.json').readAsStringSync())
          as Map<String, dynamic>;
}

Future<void> _mount(
  WidgetTester tester, {
  required String content,
  List<String> highlights = const [],
}) async {
  tester.view.physicalSize = const Size(390, 844);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(
    EasyLocalization(
      supportedLocales: const [Locale('en')],
      startLocale: const Locale('en'),
      saveLocale: false,
      path: 'assets/i18n',
      assetLoader: const _Translations(),
      child: Builder(
        builder: (context) => MaterialApp(
          locale: context.locale,
          supportedLocales: context.supportedLocales,
          localizationsDelegates: context.localizationDelegates,
          home: NewsDetailScreen(
            article: NewsArticle(
              id: 'article',
              title: 'Reading without scroll rebuilds',
              content: content,
              highlightedWords: highlights,
            ),
          ),
        ),
      ),
    ),
  );
  await tester.pumpAndSettle();
}

void main() {
  setUpAll(() async {
    SharedPreferences.setMockInitialValues({});
    await EasyLocalization.ensureInitialized();
    EasyLocalization.logger.enableLevels = [];
  });

  testWidgets('scroll updates progress without reconstructing article spans', (
    tester,
  ) async {
    const paragraph =
        'Reading paragraph with enough words to follow the article comfortably.';
    await _mount(tester, content: List.filled(30, paragraph).join('\n\n'));
    final article = find.byWidgetPredicate(
      (widget) => widget is RichText && widget.text.toPlainText() == paragraph,
    );
    expect(article, findsWidgets);
    final firstParagraph = tester.widget<RichText>(article.first);
    final scroll = tester
        .widget<CustomScrollView>(find.byType(CustomScrollView))
        .controller!;
    final before = tester
        .widget<LinearProgressIndicator>(find.byType(LinearProgressIndicator))
        .value!;

    scroll.jumpTo(100);
    await tester.pump();

    final after = tester
        .widget<LinearProgressIndicator>(find.byType(LinearProgressIndicator))
        .value!;
    expect(after, greaterThan(before));
    expect(tester.widget<RichText>(article.first), same(firstParagraph));
    expect(find.text('Take Comprehension Quiz'), findsNothing);
    expect(tester.takeException(), isNull);

    scroll.jumpTo(scroll.position.maxScrollExtent);
    await tester.pumpAndSettle();
    expect(
      tester
          .widget<LinearProgressIndicator>(find.byType(LinearProgressIndicator))
          .value,
      1,
    );
    expect(find.text('Take Comprehension Quiz'), findsOneWidget);
    scroll.jumpTo(0);
    await tester.pumpAndSettle();
    expect(find.text('Take Comprehension Quiz'), findsOneWidget);
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('highlighted words keep punctuation, spacing and save context', (
    tester,
  ) async {
    await _mount(
      tester,
      content: 'News,  rain &amp; shine&nbsp;NEWS!\n\nAnother paragraph.',
      highlights: const ['news'],
    );
    final paragraph = find.byWidgetPredicate(
      (widget) =>
          widget is QuickSaveLongPress &&
          widget.contextSentence == 'News,  rain & shine NEWS!',
    );
    final save = tester.widget<QuickSaveLongPress>(paragraph);
    expect(save.sourceType, 'news');
    expect(save.sourceReference, 'article');
    // Each inline widget occupies one placeholder in the rendered paragraph.
    expect(
      (save.child as RichText).text.toPlainText(),
      '\uFFFC  rain & shine \uFFFC',
    );
    for (final word in ['News,', 'NEWS!']) {
      expect(
        find.descendant(of: paragraph, matching: find.text(word)),
        findsOneWidget,
      );
    }
    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('an article that fits still unlocks its quiz without scrolling', (
    tester,
  ) async {
    const plain = 'A short  complete article. ';
    await _mount(tester, content: plain);
    expect(find.text(plain, findRichText: true), findsOneWidget);
    expect(
      tester
          .widget<LinearProgressIndicator>(find.byType(LinearProgressIndicator))
          .value,
      1,
    );
    expect(find.text('Take Comprehension Quiz'), findsOneWidget);
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox());
  });
}
