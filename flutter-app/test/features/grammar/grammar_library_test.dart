import 'dart:convert';
import 'dart:io';

import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/features/grammar/data/grammar_remote_datasource.dart';
import 'package:lexilingo_app/features/grammar/presentation/pages/grammar_library_page.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _DiskAssetLoader extends AssetLoader {
  const _DiskAssetLoader();

  @override
  Future<Map<String, dynamic>?> load(String path, Locale locale) async =>
      jsonDecode(File('$path/${locale.languageCode}.json').readAsStringSync())
          as Map<String, dynamic>;
}

Map<String, dynamic> _lesson(String id, String title, String level) => {
  'id': id,
  'title': title,
  'level': level,
  'topic': null,
  'summary': 'About $title',
};

class _Api extends Fake implements ApiClient {
  final paths = <Uri>[];
  bool failRead = false;

  @override
  Future<Map<String, dynamic>> get(
    String path, {
    Map<String, String>? headers,
    Duration? timeout,
  }) async {
    final uri = Uri.parse(path);
    paths.add(uri);
    if (uri.path == '/grammar') {
      final level = uri.queryParameters['level'];
      final items = [
        _lesson('a', 'Present simple', 'A1'),
        _lesson('b', 'Conditionals', 'B1'),
      ].where((l) => level == null || l['level'] == level).toList();
      return {
        'data': {
          'items': uri.queryParameters['q'] == 'zzz' ? [] : items,
          'total': items.length,
          'levels': ['A1', 'B1'],
        },
      };
    }
    if (failRead) throw Exception('No network connection');
    return {
      'data': {
        ..._lesson('b', 'Conditionals', 'B1'),
        'summary_vi': 'Câu *điều kiện*.',
        'content':
            'First part.\n\nSecond part.\n\nSay *an hour*.\n\n**Form**\n- *I am*\n- *you are*',
        'examples': ['If it rains, we stay in.', 'I would go.'],
      },
    };
  }
}

void main() {
  setUpAll(() async {
    SharedPreferences.setMockInitialValues({});
    await EasyLocalization.ensureInitialized();
  });

  Future<_Api> pump(WidgetTester tester, {String locale = 'en'}) async {
    final api = _Api();
    await tester.pumpWidget(
      EasyLocalization(
        supportedLocales: const [Locale('en'), Locale('vi')],
        path: 'assets/i18n',
        fallbackLocale: const Locale('en'),
        startLocale: Locale(locale),
        assetLoader: const _DiskAssetLoader(),
        child: Builder(
          builder: (context) => MaterialApp(
            locale: context.locale,
            supportedLocales: context.supportedLocales,
            localizationsDelegates: context.localizationDelegates,
            home: GrammarLibraryPage(source: GrammarRemoteDataSource(api)),
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();
    return api;
  }

  testWidgets('lists lessons, filters by level and searches on the server', (
    tester,
  ) async {
    final api = await pump(tester);
    expect(find.text('Present simple'), findsOneWidget);
    expect(find.text('Conditionals'), findsOneWidget);

    await tester.tap(find.widgetWithText(ChoiceChip, 'B1'));
    await tester.pumpAndSettle();
    expect(find.text('Present simple'), findsNothing);
    expect(find.text('Conditionals'), findsOneWidget);

    await tester.enterText(find.byType(TextField), 'zzz');
    await tester.pump(const Duration(milliseconds: 500));
    await tester.pumpAndSettle();
    expect(api.paths.last.queryParameters, containsPair('q', 'zzz'));
    expect(api.paths.last.queryParameters, containsPair('level', 'B1'));
    expect(find.text('No lessons here yet'), findsOneWidget);
  });

  testWidgets('opens a lesson with its explanation and examples', (
    tester,
  ) async {
    await pump(tester);
    await tester.tap(find.text('Conditionals'));
    await tester.pumpAndSettle();
    expect(find.text('First part.'), findsOneWidget);
    expect(find.text('Second part.'), findsOneWidget);
    expect(find.text('Say an hour.'), findsOneWidget, reason: 'no asterisks');
    expect(find.text('I am'), findsOneWidget);
    expect(find.text('you are'), findsOneWidget);
    expect(find.text('If it rains, we stay in.'), findsOneWidget);
    expect(find.text('Câu điều kiện.'), findsNothing);
  });

  testWidgets('shows the Vietnamese summary when the app is in Vietnamese', (
    tester,
  ) async {
    await pump(tester, locale: 'vi');
    await tester.tap(find.text('Conditionals'));
    await tester.pumpAndSettle();
    expect(find.text('Câu điều kiện.'), findsOneWidget);
    expect(find.text('First part.'), findsOneWidget);
  });

  testWidgets('a lesson that will not load offers a retry', (tester) async {
    final api = await pump(tester)
      ..failRead = true;
    await tester.tap(find.text('Conditionals'));
    await tester.pumpAndSettle();
    api.failRead = false;
    await tester.tap(
      find.textContaining(RegExp('retry|try again', caseSensitive: false)).last,
    );
    await tester.pumpAndSettle();
    expect(find.text('First part.'), findsOneWidget);
  });
}
