import 'dart:convert';

import 'package:easy_localization/easy_localization.dart' show EasyLocalization;
import 'package:flutter/foundation.dart' show debugPrintSynchronously;
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/widgets/quick_save_long_press.dart';
import 'package:lexilingo_app/features/books/data/repositories/book_repository.dart';
import 'package:lexilingo_app/features/books/domain/entities/book_entities.dart';
import 'package:lexilingo_app/features/books/presentation/layout/book_page_view.dart';
import 'package:lexilingo_app/features/books/presentation/layout/reader_typography.dart';
import 'package:lexilingo_app/features/books/presentation/providers/book_provider.dart';
import 'package:lexilingo_app/features/books/presentation/screens/book_reader_screen.dart';
import 'package:lexilingo_app/features/news/domain/entities/news_entities.dart';
import 'package:lexilingo_app/features/news/presentation/screens/news_detail_screen.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _Books extends BookRepository {
  @override
  Future<UserBook?> getProgress(String bookId) async => null;
  @override
  Future<List<Bookmark>> getBookmarks(String bookId) async => const [];
  @override
  Future<String?> getDownloadedPath(String bookId) async => null;
  @override
  Future<String> fetchBookText(Book book) async => 'reading ' * 1000;
}

void _report(Map<String, int> values) =>
    debugPrintSynchronously('runtime-metric ${jsonEncode(values)}');

void main() {
  EasyLocalization.logger.enableLevels = [];

  testWidgets('book slider previews leave the page tree in place', (
    tester,
  ) async {
    ReaderTypography.debugLoaded = false;
    addTearDown(() => ReaderTypography.debugLoaded = null);
    SharedPreferences.setMockInitialValues({});
    const book = Book(id: 'read', title: 'A long book');
    final provider = BookProvider(repository: _Books());
    addTearDown(provider.dispose);
    await provider.openBook(book);
    await tester.pumpWidget(
      ChangeNotifierProvider.value(
        value: provider,
        child: const MaterialApp(home: BookReaderScreen(book: book)),
      ),
    );
    await tester.pumpAndSettle();
    Slider slider() => tester.widget<Slider>(find.byType(Slider));
    final reader = find.byWidgetPredicate(
      (widget) =>
          widget is ListView &&
          widget.scrollDirection == Axis.vertical &&
          widget.controller != null,
    );
    expect(reader, findsOneWidget);
    ListView page() => tester.widget<ListView>(reader);
    var previous = page();
    final controller = previous.controller!;
    final initialOffset = controller.offset;
    final chunk = find
        .descendant(of: reader, matching: find.byType(BookPageView))
        .first;
    final initialChunk = tester.widget<BookPageView>(chunk);
    final max = slider().max;
    expect(max, greaterThan(1));
    var changes = 0;
    final watch = Stopwatch()..start();
    for (var i = 1; i <= 40; i++) {
      slider().onChanged!(max * i / 40);
      await tester.pump(const Duration(milliseconds: 16));
      final next = page();
      if (!identical(previous, next)) changes++;
      previous = next;
    }
    watch.stop();
    expect(slider().value, max);
    expect(provider.currentPage, 0);
    expect(controller.offset, initialOffset);
    expect(tester.widget<BookPageView>(chunk), same(initialChunk));
    _report({
      'readerPageRebuilds': changes,
      'readerPreviewUs': watch.elapsedMicroseconds,
    });
    await tester.pumpWidget(const SizedBox.shrink());
    expect(changes, 0);
  });

  testWidgets('news retains runs of plain text and reuses them at quiz unlock', (
    tester,
  ) async {
    const line =
        'Every article highlights practice, and keeps the sentence readable. ';
    final paragraph = (line * 5).trim();
    final article = NewsArticle(
      id: 'long',
      title: 'News',
      content: List.filled(40, paragraph).join('\n\n'),
      highlightedWords: const ['practice'],
    );
    final watch = Stopwatch()..start();
    await tester.pumpWidget(
      MaterialApp(home: NewsDetailScreen(article: article)),
    );
    await tester.pumpAndSettle();
    watch.stop();
    final bodies = find.byWidgetPredicate(
      (w) => w is QuickSaveLongPress && w.contextSentence == paragraph,
    );
    final paragraphs = tester.widgetList<QuickSaveLongPress>(bodies).toList();
    expect(paragraphs, hasLength(40));
    var spans = 0;
    var highlights = 0;
    for (final body in paragraphs) {
      final root = (body.child as RichText).text as TextSpan;
      spans += root.children!.length;
      highlights += root.children!.whereType<WidgetSpan>().length;
    }
    expect(highlights, 200);
    final scroll = tester
        .widget<CustomScrollView>(find.byType(CustomScrollView))
        .controller!;
    final unlock = Stopwatch()..start();
    scroll.jumpTo(scroll.position.maxScrollExtent);
    await tester.pumpAndSettle();
    unlock.stop();
    final replacement =
        identical(
          paragraphs.first,
          tester.widget<QuickSaveLongPress>(bodies.first),
        )
        ? 0
        : 1;
    _report({
      'articleSpans': spans,
      'articleMountUs': watch.elapsedMicroseconds,
      'quizUnlockUs': unlock.elapsedMicroseconds,
      'articleReplaced': replacement,
    });
    await tester.pumpWidget(const SizedBox.shrink());
    expect(spans, lessThanOrEqualTo(2 * highlights + paragraphs.length));
    expect(replacement, 0);
  });
}
