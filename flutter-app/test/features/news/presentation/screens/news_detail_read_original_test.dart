import 'dart:convert';
import 'dart:io';

import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/news/domain/entities/news_entities.dart';
import 'package:lexilingo_app/features/news/presentation/providers/news_provider.dart';
import 'package:lexilingo_app/features/news/presentation/screens/news_detail_screen.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _Translations extends AssetLoader {
  const _Translations();

  @override
  Future<Map<String, dynamic>> load(String path, Locale locale) async =>
      jsonDecode(File('$path/en.json').readAsStringSync())
          as Map<String, dynamic>;
}

class _Provider extends ChangeNotifier implements NewsProvider {
  _Provider(this.full);

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);

  final String? full;

  @override
  Future<String?> loadFullContent(String articleUrl) async => full;
}

Future<void> _mount(WidgetTester tester, {required String? full}) async {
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
        builder: (context) => ChangeNotifierProvider<NewsProvider>.value(
          value: _Provider(full),
          child: MaterialApp(
            locale: context.locale,
            supportedLocales: context.supportedLocales,
            localizationsDelegates: context.localizationDelegates,
            home: const NewsDetailScreen(
              article: NewsArticle(
                id: 'article',
                title: 'Goal-line disaster',
                content: 'PROVO, Utah -- a short excerpt…',
                url: 'https://www.espn.com/story',
                sourceName: 'ESPN',
              ),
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

  testWidgets(
    'a blocked source offers the original instead of a cut-off text',
    (tester) async {
      await _mount(tester, full: null);
      expect(
        find.text('This article is shown as an excerpt only.'),
        findsOneWidget,
      );
      expect(find.text('Read the original on ESPN'), findsOneWidget);
      await tester.pumpWidget(const SizedBox());
    },
  );

  testWidgets('a full text hides the original link', (tester) async {
    await _mount(
      tester,
      full:
          'PROVO, Utah -- a short excerpt… and then the rest of the story, '
          'which is considerably longer than the feed excerpt was.',
    );
    expect(find.text('Read the original on ESPN'), findsNothing);
    await tester.pumpWidget(const SizedBox());
  });
}
