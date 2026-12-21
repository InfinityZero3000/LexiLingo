import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/features/books/data/repositories/book_repository.dart';
import 'package:lexilingo_app/features/books/domain/entities/book_entities.dart';
import 'package:lexilingo_app/features/books/presentation/layout/reader_typography.dart';
import 'package:lexilingo_app/features/books/presentation/providers/book_provider.dart';
import 'package:lexilingo_app/features/books/presentation/screens/book_quiz_screen.dart';
import 'package:lexilingo_app/features/books/presentation/screens/book_reader_screen.dart';
import 'package:lexilingo_app/features/books/presentation/widgets/reader_controls.dart';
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
  _FakeRepo({this.fail = false, this.catalog, this.text, this.progress});

  final String? text;
  final UserBook? progress;

  final bool fail;
  final Completer<List<Book>>? catalog;
  int fetches = 0;
  final savedProgress = <UserBook>[];

  @override
  Future<List<Book>> getRecommendedBooks({String? cefrLevel}) =>
      catalog?.future ?? Future.value(const []);

  @override
  Future<String> fetchBookText(Book book) async {
    fetches++;
    if (fail) throw Exception('network down');
    // ~7 pages at 2000 characters each.
    return text ?? List.filled(2500, 'reading').join(' ');
  }

  @override
  Future<UserBook?> getProgress(String bookId) async => progress;

  @override
  Future<String?> getDownloadedPath(String bookId) async => null;

  @override
  Future<void> saveProgress(UserBook progress) async =>
      savedProgress.add(progress);

  @override
  Future<void> saveReadingSnapshot(Book book) async {}

  @override
  Future<void> awardXP({
    required int baseXp,
    required String sourceId,
    String sourceDetail = 'book_reading',
  }) async {}
}

const _book = Book(id: 'b1', title: 'Moby Dick', author: 'Melville');

late BookProvider _provider;
late _FakeRepo _repo;

Future<void> _pump(
  WidgetTester tester, {
  bool fail = false,
  Completer<List<Book>>? catalog,
  ThemeData? theme,
  Size size = const Size(375, 812),
  double textScale = 1,
  String? text,
  UserBook? progress,
}) async {
  SharedPreferences.setMockInitialValues({});
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  _repo = _FakeRepo(
    fail: fail,
    catalog: catalog,
    text: text,
    progress: progress,
  );
  _provider = BookProvider(repository: _repo);
  await _provider.openBook(_book);
  if (catalog != null) unawaited(_provider.loadRecommendedBooks());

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
            home: const BookReaderScreen(book: _book),
          ),
        ),
      ),
    ),
  );
  await tester.pumpAndSettle();
}

final _footer = find.descendant(
  of: find.byType(AnimatedPositioned),
  matching: find.textContaining(RegExp(r'^Page \d+ / \d+$')),
);

/// The footer counts screens, not the fixed-size pages progress is kept in.
({int current, int total}) _screens(WidgetTester tester) {
  final m = RegExp(
    r'Page (\d+) / (\d+)',
  ).firstMatch(tester.widget<Text>(_footer).data!)!;
  return (current: int.parse(m.group(1)!), total: int.parse(m.group(2)!));
}

Finder get _scrollReader => find.byWidgetPredicate(
  (widget) =>
      widget is ListView &&
      widget.controller != null &&
      widget.scrollDirection == Axis.vertical,
);

ScrollController _controller(WidgetTester tester) =>
    tester.widget<ListView>(_scrollReader).controller!;

Future<void> _goToScreen(WidgetTester tester, int screen) async {
  final slider = tester.widget<Slider>(find.byType(Slider));
  slider.onChangeEnd!((screen - 1).toDouble());
  await tester.pumpAndSettle();
}

Future<void> _toLastScreen(WidgetTester tester) =>
    _goToScreen(tester, _screens(tester).total);

void main() {
  setUpAll(() async {
    ReaderTypography.debugLoaded = false;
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

  testWidgets('loads the text into pages and shows where you are', (
    tester,
  ) async {
    await _pump(tester);
    expect(find.text('Moby Dick'), findsWidgets);
    expect(_provider.totalPages, greaterThan(3));
    expect(_screens(tester).current, 1);
    expect(_screens(tester).total, greaterThan(_provider.totalPages));
  });

  testWidgets('uses continuous vertical scrolling and no page arrows', (
    tester,
  ) async {
    await _pump(tester);
    expect(_scrollReader, findsOneWidget);
    expect(find.byType(PageView), findsNothing);
    expect(find.byIcon(Icons.navigate_next_rounded), findsNothing);
    expect(find.byIcon(Icons.navigate_before_rounded), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('a bigger screen needs fewer pages than a smaller one', (
    tester,
  ) async {
    await _pump(tester, size: const Size(320, 568));
    final small = _screens(tester).total;
    await tester.pumpWidget(const SizedBox());
    await _pump(tester, size: const Size(768, 1024));
    expect(_screens(tester).total, lessThan(small));
  });

  testWidgets(
    'ready text stays readable while the library catalog is pending',
    (tester) async {
      final catalog = Completer<List<Book>>();
      await _pump(tester, catalog: catalog);

      expect(catalog.isCompleted, isFalse);
      expect(_provider.isLoading, isTrue);
      expect(_provider.isLoadingText, isFalse);
      expect(_screens(tester).current, 1);
      expect(find.text('bookReader.loadingBook'.tr()), findsNothing);
      expect(_scrollReader, findsOneWidget);
      expect(tester.takeException(), isNull);

      catalog.completeError(Exception('catalog offline'));
      await tester.pumpAndSettle();
      expect(_provider.isLoading, isFalse);
      expect(_provider.error, isNotNull);
      expect(_provider.textError, isNull);
      expect(_screens(tester).current, 1);
      expect(_scrollReader, findsOneWidget);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('dragging vertically moves continuously and saves the place', (
    tester,
  ) async {
    await _pump(tester);
    final controller = _controller(tester);
    expect(controller.offset, 0);
    await tester.drag(_scrollReader, const Offset(0, -260));
    await tester.pumpAndSettle();
    expect(controller.offset, greaterThan(0));
    expect(_provider.currentOffset, greaterThan(0));
    expect(_repo.savedProgress, hasLength(1));
    await tester.drag(_scrollReader, const Offset(0, 800));
    await tester.pumpAndSettle();
    expect(controller.offset, closeTo(0, 1));
    expect(_screens(tester).current, 1);
  });

  testWidgets('a horizontal swipe does not turn pages', (tester) async {
    await _pump(tester);
    await tester.drag(_scrollReader, const Offset(-250, 0));
    await tester.pumpAndSettle();
    expect(_controller(tester).offset, 0);
    expect(_repo.savedProgress, isEmpty);
  });

  testWidgets('renders Gutenberg italics without exposing delimiters', (
    tester,
  ) async {
    await _pump(
      tester,
      text:
          'He read _Holland’s Plutarch’s Morals_ in the library. '
          'An identifier like file_name is literal.',
    );
    final rich = find.byWidgetPredicate(
      (widget) =>
          widget is RichText && widget.text.toPlainText().contains('Holland’s'),
    );
    expect(rich, findsOneWidget);
    final span = tester.widget<RichText>(rich).text as TextSpan;
    expect(span.toPlainText(), isNot(contains('_Holland')));
    expect(span.toPlainText(), contains('file_name'));
    expect(
      span.children!.whereType<TextSpan>().any(
        (run) =>
            run.text == 'Holland’s Plutarch’s Morals' &&
            run.style?.fontStyle == FontStyle.italic,
      ),
      isTrue,
    );
  });

  testWidgets('progress is saved when scrolling reaches the end', (
    tester,
  ) async {
    await _pump(tester);
    expect(_repo.savedProgress, isEmpty);

    await _toLastScreen(tester);
    expect(_provider.furthestPage, _provider.totalPages - 1);
    expect(_repo.savedProgress.last.furthestPage, _provider.totalPages - 1);
  });

  testWidgets('reaching the end of a section offers its quiz, dismissibly', (
    tester,
  ) async {
    await _pump(tester);
    expect(find.text('Section 1 quiz is ready'), findsNothing);

    await _toLastScreen(tester);
    expect(find.text('Section 1 quiz is ready'), findsOneWidget);

    await tester.tap(find.byTooltip('Close'));
    await tester.pumpAndSettle();
    expect(find.text('Section 1 quiz is ready'), findsNothing);
  });

  testWidgets('the quiz offer starts that section\'s quiz', (tester) async {
    await _pump(tester);
    await _toLastScreen(tester);
    await tester.tap(find.text('Start quiz'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 400));
    expect(
      tester.widget<BookQuizScreen>(find.byType(BookQuizScreen)).section,
      1,
    );
  });

  testWidgets('tapping the page hides and shows the bars', (tester) async {
    await _pump(tester);
    double topOf() => tester
        .widget<AnimatedPositioned>(find.byType(AnimatedPositioned).first)
        .top!;
    expect(topOf(), 0);

    await tester.tapAt(const Offset(187, 400));
    await tester.pumpAndSettle();
    expect(topOf(), lessThan(0));

    await tester.tapAt(const Offset(187, 400));
    await tester.pumpAndSettle();
    expect(topOf(), 0);
  });

  testWidgets('the settings sheet changes the reading theme', (tester) async {
    await _pump(tester);
    expect(_provider.readerSettings.theme, isNot(ReaderTheme.dark));

    await tester.tap(find.byTooltip('Reader settings'));
    await tester.pumpAndSettle();
    expect(find.byType(ReaderControls), findsOneWidget);

    await tester.tap(find.text('Dark'));
    await tester.pumpAndSettle();
    expect(_provider.readerSettings.theme, ReaderTheme.dark);
  });

  testWidgets('a page can be bookmarked and the button reflects it', (
    tester,
  ) async {
    await _pump(tester);
    await tester.tap(find.byTooltip('Add bookmark'));
    await tester.pumpAndSettle();
    expect(find.byTooltip('Remove bookmark'), findsOneWidget);
    expect(_provider.bookmarks, hasLength(1));
  });

  testWidgets('progress keeps the exact source anchor after seeking', (
    tester,
  ) async {
    await _pump(tester);
    await _goToScreen(tester, _screens(tester).current + 1);

    final saved = _repo.savedProgress.last;
    expect(saved.textOffset, isNotNull);
    expect(saved.textOffset, greaterThan(0));
    expect(_provider.currentOffset, saved.textOffset);
  });

  testWidgets('a book reopens on the screen where it was left', (tester) async {
    await _pump(tester);
    for (var i = 0; i < 5; i++) {
      await _goToScreen(tester, _screens(tester).current + 1);
    }
    final left = _repo.savedProgress.last;
    expect(_screens(tester).current, 6);

    await tester.pumpWidget(const SizedBox());
    await _pump(tester, progress: left);
    expect(_screens(tester).current, 6);
  });

  testWidgets('tapping either edge only toggles the bars', (tester) async {
    await _pump(tester);
    double topOf() => tester
        .widget<AnimatedPositioned>(find.byType(AnimatedPositioned).first)
        .top!;
    await tester.tapAt(const Offset(350, 400));
    await tester.pumpAndSettle();
    expect(_screens(tester).current, 1);
    expect(topOf(), lessThan(0));

    await tester.tapAt(const Offset(30, 400));
    await tester.pumpAndSettle();
    expect(_screens(tester).current, 1);
    expect(topOf(), 0);
  });

  testWidgets('reopening after a partial scroll restores the position', (
    tester,
  ) async {
    await _pump(tester);
    await tester.drag(_scrollReader, const Offset(0, -240));
    await tester.pumpAndSettle();
    final pixels = _controller(tester).offset;
    final saved = _repo.savedProgress.last;
    expect(pixels, greaterThan(0));

    await tester.pumpWidget(const SizedBox());
    await _pump(tester, progress: saved);
    expect(_controller(tester).offset, closeTo(pixels, 2));
    expect(_repo.savedProgress, isEmpty);
  });

  testWidgets('dragging the slider jumps to that page and says what is there', (
    tester,
  ) async {
    await _pump(tester);
    final total = _screens(tester).total;
    final slider = find.byType(Slider);
    expect(slider, findsOneWidget);

    final gesture = await tester.startGesture(tester.getCenter(slider));
    await gesture.moveBy(const Offset(400, 0));
    await tester.pump();
    expect(_screens(tester).current, total);
    expect(_provider.currentPage, 0);
    expect(_repo.savedProgress, isEmpty);

    await gesture.up();
    await tester.pumpAndSettle();
    expect(_screens(tester).current, total);
    expect(_provider.furthestPage, _provider.totalPages - 1);
  });

  testWidgets('the footer says how long is left', (tester) async {
    await _pump(tester);
    expect(find.textContaining('min left'), findsOneWidget);

    await _toLastScreen(tester);
    expect(find.text('Under 1 min left'), findsOneWidget);
  });

  testWidgets('a bookmark belongs to one page, not to the whole stretch', (
    tester,
  ) async {
    await _pump(tester);
    await tester.tap(find.byTooltip('Add bookmark'));
    await tester.pumpAndSettle();
    expect(find.byTooltip('Remove bookmark'), findsOneWidget);

    await _goToScreen(tester, _screens(tester).current + 1);
    expect(find.byTooltip('Add bookmark'), findsOneWidget);

    await _goToScreen(tester, _screens(tester).current - 1);
    expect(find.byTooltip('Remove bookmark'), findsOneWidget);
  });

  testWidgets('the bookmark list shows the words and can delete one', (
    tester,
  ) async {
    await _pump(
      tester,
      text: 'Chapter I\n\n${List.filled(900, 'Call me Ishmael.').join(' ')}',
    );
    await tester.tap(find.byTooltip('Add bookmark'));
    await tester.pumpAndSettle();

    await tester.tap(find.byTooltip('All bookmarks'));
    await tester.pumpAndSettle();
    expect(find.text('Page 1'), findsOneWidget);
    expect(find.textContaining('Chapter I'), findsWidgets);

    await tester.tap(find.byIcon(Icons.delete_outline_rounded));
    await tester.pumpAndSettle();
    expect(_provider.bookmarks, isEmpty);
    expect(find.textContaining('No bookmarks yet'), findsOneWidget);
  });

  testWidgets('a bookmark from before offsets existed still opens its page', (
    tester,
  ) async {
    await _pump(tester);
    final legacy = Bookmark(
      id: 'b1_page_4',
      bookId: 'b1',
      page: 4,
      createdAt: DateTime(2026),
    );
    await _repo.addBookmark(legacy);
    await _provider.openBook(_book);
    await _provider.loadBookText();
    await tester.pumpAndSettle();

    expect(_provider.bookmarkOffset(_provider.bookmarks.single), isPositive);
  });

  testWidgets('the reading guide jumps to a chapter and back to a bookmark', (
    tester,
  ) async {
    await _pump(
      tester,
      size: const Size(1366, 850),
      text:
          'Chapter I\n\n${List.filled(1500, 'sea').join(' ')}\n\n'
          'Chapter II\n\n${List.filled(500, 'whale').join(' ')}',
    );
    await tester.tap(find.byTooltip('Add bookmark'));
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(ListTile, 'Chapter II'));
    await tester.pumpAndSettle();
    expect(_screens(tester).current, greaterThan(1));
    expect(find.byTooltip('Add bookmark'), findsOneWidget);

    await tester.tap(find.widgetWithIcon(ListTile, Icons.bookmark_rounded));
    await tester.pumpAndSettle();
    expect(_screens(tester).current, 1);
    expect(find.byTooltip('Remove bookmark'), findsOneWidget);
  });

  testWidgets(
    'repeated reflow preserves the exact phone page without recording new turns',
    (tester) async {
      await _pump(tester);
      for (var i = 0; i < 3; i++) {
        await _goToScreen(tester, _screens(tester).current + 1);
      }
      final original = _screens(tester);
      final saved = _repo.savedProgress.length;
      for (final size in [
        const Size(1366, 850),
        const Size(844, 390),
        const Size(1050, 760),
        const Size(375, 812),
      ]) {
        tester.view.physicalSize = size;
        await tester.pumpAndSettle();
        expect(
          find.byType(LinearProgressIndicator),
          size.width >= 960 ? findsOneWidget : findsNothing,
        );
        expect(tester.takeException(), isNull);
      }
      expect(_screens(tester), original);
      expect(_repo.savedProgress, hasLength(saved));
    },
  );

  testWidgets('chapter titles remain in the continuous text', (tester) async {
    final chapter2 = List.filled(300, 'whale').join(' ');
    await _pump(
      tester,
      size: const Size(1366, 850),
      text:
          'Chapter I\n\n${List.filled(300, 'sea').join(' ')}\n\n'
          'Chapter II\n\n$chapter2',
    );
    await tester.tap(find.widgetWithText(ListTile, 'Chapter II'));
    await tester.pumpAndSettle();
    expect(
      find.byWidgetPredicate(
        (widget) =>
            widget is RichText && widget.text.toPlainText() == 'Chapter II',
      ),
      findsWidgets,
    );
  });

  testWidgets('with no bookmarks the panel says how to add one', (
    tester,
  ) async {
    await _pump(tester);
    await tester.tap(find.byTooltip('All bookmarks'));
    await tester.pumpAndSettle();
    expect(find.textContaining('No bookmarks yet'), findsOneWidget);
  });

  testWidgets('a failed load explains itself and retries', (tester) async {
    await _pump(tester, fail: true);
    expect(find.textContaining('Could not load book.'), findsOneWidget);
    final before = _repo.fetches;
    await tester.tap(find.text('Retry'));
    await tester.pumpAndSettle();
    expect(_repo.fetches, before + 1);
  });

  for (final (name, buildTheme) in <(String, ThemeData Function())>[
    ('light', () => AppTheme.lightTheme),
    ('dark', () => AppTheme.darkTheme),
  ]) {
    testWidgets('lays out at 320px and 2x text ($name)', (tester) async {
      await _pump(
        tester,
        theme: buildTheme(),
        size: const Size(320, 640),
        textScale: 2,
      );
      expect(tester.takeException(), isNull);
    });
  }
}
