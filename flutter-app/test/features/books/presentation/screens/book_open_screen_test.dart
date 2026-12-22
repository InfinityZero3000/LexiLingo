import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/widgets/app_loader.dart';
import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/core/services/entitlement_service.dart';
import 'package:lexilingo_app/core/widgets/error_widget.dart';
import 'package:lexilingo_app/features/books/data/repositories/book_repository.dart';
import 'package:lexilingo_app/features/books/domain/entities/book_entities.dart';
import 'package:lexilingo_app/features/books/presentation/providers/book_provider.dart';
import 'package:lexilingo_app/features/books/presentation/screens/book_detail_screen.dart';
import 'package:lexilingo_app/features/books/presentation/screens/book_open_screen.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _Translations extends AssetLoader {
  const _Translations();

  @override
  Future<Map<String, dynamic>> load(String path, Locale locale) async =>
      jsonDecode(File('$path/en.json').readAsStringSync())
          as Map<String, dynamic>;
}

class _Entitlements implements EntitlementService {
  @override
  Future<bool?> fetchActive({String entitlementId = 'premium'}) async => true;

  @override
  Future<bool> fetchCached({String entitlementId = 'premium'}) async => true;

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _MetadataRepository extends BookRepository {
  final requests = <Completer<UserBook?>>[];

  @override
  Future<UserBook?> getProgress(String bookId) {
    final gate = Completer<UserBook?>();
    requests.add(gate);
    return gate.future;
  }

  @override
  Future<List<Bookmark>> getBookmarks(String bookId) async => const [];

  @override
  Future<String?> getDownloadedPath(String bookId) async => null;

  @override
  Future<List<Book>> getSavedBooks() async => const [];
}

const _book = Book(id: 'responsive', title: 'A responsive book');

Future<_MetadataRepository> _mount(WidgetTester tester) async {
  tester.view.physicalSize = const Size(390, 844);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  final repository = _MetadataRepository();
  final provider = BookProvider(repository: repository);
  addTearDown(provider.dispose);
  await tester.pumpWidget(
    EasyLocalization(
      supportedLocales: const [Locale('en')],
      startLocale: const Locale('en'),
      saveLocale: false,
      path: 'assets/i18n',
      assetLoader: const _Translations(),
      child: Builder(
        builder: (context) => ChangeNotifierProvider.value(
          value: provider,
          child: MaterialApp(
            locale: context.locale,
            supportedLocales: context.supportedLocales,
            localizationsDelegates: context.localizationDelegates,
            home: Builder(
              builder: (context) => Scaffold(
                body: Center(
                  child: ElevatedButton(
                    onPressed: () => Navigator.push(
                      context,
                      MaterialPageRoute<void>(
                        builder: (_) => const BookOpenScreen(book: _book),
                      ),
                    ),
                    child: const Text('Open book'),
                  ),
                ),
              ),
            ),
          ),
        ),
      ),
    ),
  );
  await tester.pumpAndSettle();
  await tester.tap(find.text('Open book'));
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 600));
  return repository;
}

void main() {
  setUpAll(() async {
    SharedPreferences.setMockInitialValues({});
    await EasyLocalization.ensureInitialized();
    EasyLocalization.logger.enableLevels = [];
  });

  setUp(() {
    SharedPreferences.setMockInitialValues({});
    sl.registerSingleton<EntitlementService>(_Entitlements());
  });

  tearDown(() => sl.unregister<EntitlementService>());

  testWidgets(
    'navigation shows loading and back immediately while metadata is pending',
    (tester) async {
      final repository = await _mount(tester);
      expect(repository.requests, hasLength(1));
      expect(repository.requests.single.isCompleted, isFalse);
      expect(find.byType(BookOpenScreen), findsOneWidget);
      expect(find.text(_book.title), findsOneWidget);
      expect(find.byType(AppLoader), findsOneWidget);
      expect(find.byTooltip('Back'), findsOneWidget);
      expect(find.byType(BookDetailScreen), findsNothing);
      expect(tester.takeException(), isNull);

      await tester.tap(find.byTooltip('Back'));
      await tester.pumpAndSettle();
      repository.requests.single.complete(null);
      await tester.pumpAndSettle();
      expect(find.text('Open book'), findsOneWidget);
      expect(find.byType(BookOpenScreen), findsNothing);
      expect(find.byType(BookDetailScreen), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'successful metadata restoration opens the detail in the same route',
    (tester) async {
      final repository = await _mount(tester);
      repository.requests.single.complete(
        const UserBook(bookId: 'responsive', currentPage: 3),
      );
      await tester.pumpAndSettle();

      expect(find.byType(BookDetailScreen), findsOneWidget);
      expect(find.byType(AppLoader), findsNothing);
      expect(tester.takeException(), isNull);
      await tester.tap(find.byTooltip('Back'));
      await tester.pumpAndSettle();
      expect(find.text('Open book'), findsOneWidget);
      expect(find.byType(BookOpenScreen), findsNothing);
    },
  );

  testWidgets(
    'metadata failure offers a retry and waits for its fresh result',
    (tester) async {
      final repository = await _mount(tester);
      repository.requests.single.completeError(
        Exception('storage unavailable'),
      );
      await tester.pumpAndSettle();
      expect(find.byType(ErrorDisplayWidget), findsOneWidget);
      expect(find.text('Could not load book.'), findsOneWidget);
      expect(find.byType(BookDetailScreen), findsNothing);

      await tester.tap(find.text('Try Again'));
      await tester.pump();
      expect(repository.requests, hasLength(2));
      expect(find.byType(AppLoader), findsOneWidget);
      repository.requests.last.complete(null);
      await tester.pumpAndSettle();
      expect(find.byType(BookDetailScreen), findsOneWidget);
      expect(find.byType(ErrorDisplayWidget), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );
}
