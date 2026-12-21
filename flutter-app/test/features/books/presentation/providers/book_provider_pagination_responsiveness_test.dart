import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/books/data/repositories/book_repository.dart';
import 'package:lexilingo_app/features/books/domain/entities/book_entities.dart';
import 'package:lexilingo_app/features/books/presentation/providers/book_provider.dart';

class _TextRepository extends BookRepository {
  _TextRepository(this.texts, {this.catalog});
  final Map<String, String> texts;
  final Completer<List<Book>>? catalog;

  @override
  Future<List<Book>> getRecommendedBooks({String? cefrLevel}) =>
      catalog?.future ?? Future.value(const []);

  @override
  Future<String> fetchBookText(Book book) async => texts[book.id]!;

  @override
  Future<UserBook?> getProgress(String bookId) async => null;

  @override
  Future<List<Bookmark>> getBookmarks(String bookId) async => const [];

  @override
  Future<String?> getDownloadedPath(String bookId) async => null;
}

const _book = Book(id: 'long', title: 'Long book');

Future<BookProvider> _open(Map<String, String> texts) async {
  final provider = BookProvider(repository: _TextRepository(texts));
  addTearDown(provider.dispose);
  await provider.openBook(_book);
  return provider;
}

void main() {
  test('paragraph snapping preserves the accepted window boundaries', () async {
    // A delimiter whose first newline is exactly 200 characters beyond the
    // target end remains part of the same page.
    final prefix = 'a' * 1200;
    final provider = await _open({'long': '$prefix\n\n${'b' * 1000}'});
    await provider.loadBookText(charsPerPage: 1000);

    expect(provider.pages, [prefix, 'b' * 1000]);
    expect(provider.error, isNull);
  });

  test(
    'a delimiter outside the snapping window does not extend the page',
    () async {
      final provider = await _open({'long': '${'a' * 1201}\n\n${'b' * 1000}'});
      await provider.loadBookText(charsPerPage: 1000);

      expect(provider.pages.first, 'a' * 1000);
      expect(
        provider.pages.join().replaceAll('\n', ''),
        '${'a' * 1201}${'b' * 1000}',
      );
    },
  );

  test(
    'a long paragraphless book yields to queued interactions before finishing',
    () async {
      final text = 'a' * 256000;
      final provider = await _open({'long': text});
      var completed = false;
      final load = provider
          .loadBookText(charsPerPage: 1000)
          .then((_) => completed = true);
      var completedAtInteraction = true;
      final interaction = Future<void>.delayed(Duration.zero, () {
        completedAtInteraction = completed;
      });
      await interaction;
      await load;

      expect(completedAtInteraction, isFalse);
      expect(provider.pages, hasLength(256));
      expect(provider.pages.join(), text);
      expect(provider.bookText, text);
      expect(provider.isLoading, isFalse);
      expect(provider.error, isNull);
    },
  );

  test(
    'page slices preserve whitespace boundaries, offsets and quiz text',
    () async {
      // Four-character cuts: the second page is whitespace only and the
      // final page has one non-ASCII character after leading spaces.
      final provider = await _open({'long': 'One \t   two   你'});
      await provider.loadBookText(charsPerPage: 4);

      expect(provider.pageStarts, [0, 8, 8, 14]);
      expect(provider.pages, ['One', '', 'two', '你']);
      expect(provider.pageIndexAt(8), 2);
      expect(provider.pageIndexAt(14), 3);
      expect(QuizSections.excerpt(provider.pages.sublist(1, 4)), 'two\n\n你');
      expect(() => provider.pageStarts[0] = 1, throwsUnsupportedError);
      expect(() => provider.pages[0] = 'changed', throwsUnsupportedError);
    },
  );

  test(
    'a previously obtained page list keeps its own text after a switch',
    () async {
      const other = Book(id: 'other', title: 'Other book');
      final provider = await _open({'long': 'one two six', 'other': 'x'});
      await provider.loadBookText(charsPerPage: 4);
      final original = provider.pages;

      await provider.openBook(other);
      await provider.loadBookText();
      expect(provider.pages, ['x']);
      expect(provider.pageStarts, [0]);
      expect(original, ['one', 'two', 'six']);

      provider.reset();
      expect(provider.pages, isEmpty);
      expect(provider.pageStarts, isEmpty);
      expect(provider.bookText, isNull);
    },
  );

  test('empty content remains a single readable empty page', () async {
    final provider = await _open({'long': ''});
    await provider.loadBookText();
    expect(provider.pages, ['']);
    expect(provider.error, isNull);
  });

  for (final size in [0, -1]) {
    test('invalid page size $size reports an error without hanging', () async {
      final provider = await _open({'long': 'Some content'});
      await provider.loadBookText(charsPerPage: size);
      expect(provider.error, isNotNull);
      expect(provider.isLoading, isFalse);
      expect(provider.pages, isEmpty);
      expect(provider.bookText, isNull);
    });
  }

  test(
    'switching books during pagination cannot publish stale pages',
    () async {
      const other = Book(id: 'other', title: 'Other book');
      final provider = await _open({
        'long': 'a' * 256000,
        'other': 'New book text.',
      });
      final oldLoad = provider.loadBookText(charsPerPage: 1000);
      final switchBook = Future<void>.delayed(Duration.zero, () async {
        await provider.openBook(other);
        await provider.loadBookText();
      });

      await Future.wait([oldLoad, switchBook]);
      expect(provider.currentBook?.id, 'other');
      expect(provider.bookText, 'New book text.');
      expect(provider.pages, ['New book text.']);
      expect(provider.currentPage, 0);
    },
  );

  test('opening another book clears abandoned text loading', () async {
    const other = Book(id: 'other', title: 'Other book');
    final provider = await _open({'long': 'a' * 256000});
    final oldLoad = provider.loadBookText(charsPerPage: 1000);
    final switchBook = Future<void>.delayed(
      Duration.zero,
      () => provider.openBook(other),
    );

    await Future.wait([oldLoad, switchBook]);
    expect(provider.currentBook?.id, 'other');
    expect(provider.bookText, isNull);
    expect(provider.pages, isEmpty);
    expect(provider.isLoading, isFalse);
    expect(provider.error, isNull);
  });

  test(
    'catalog loading is independent from completed reader text loading',
    () async {
      final catalog = Completer<List<Book>>();
      final provider = BookProvider(
        repository: _TextRepository({'long': 'Book text.'}, catalog: catalog),
      );
      addTearDown(provider.dispose);
      final catalogLoad = provider.loadRecommendedBooks();
      await provider.openBook(_book);
      await provider.loadBookText();

      expect(provider.isLoading, isTrue);
      expect(provider.isLoadingText, isFalse);
      expect(provider.pages, ['Book text.']);
      catalog.complete(const []);
      await catalogLoad;
      expect(provider.isLoading, isFalse);
    },
  );
}
