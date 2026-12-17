import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/books/data/repositories/book_repository.dart';
import 'package:lexilingo_app/features/books/domain/entities/book_entities.dart';
import 'package:lexilingo_app/features/books/presentation/providers/book_provider.dart';

class _Repo extends BookRepository {
  _Repo(this.text);
  final Future<String> Function(Book) text;
  int fetches = 0;
  @override
  Future<String> downloadBook(Book book) async =>
      throw Exception('download failed');
  @override
  Future<String> fetchBookText(Book book) {
    fetches++;
    return text(book);
  }

  @override
  Future<UserBook?> getProgress(String bookId) async => null;
  @override
  Future<List<Bookmark>> getBookmarks(String bookId) async => [];
  @override
  Future<String?> getDownloadedPath(String bookId) async => null;
}

const _book = Book(id: 'a', title: 'Æsop');

void main() {
  test(
    'Gutenberg markers removed while title, capitalization and prose survive',
    () async {
      const line =
          'NASA and Æsop travelled together across the beautiful countryside';
      final repo = _Repo(
        (_) async =>
            '\uFEFFHeader\r\n*** START OF THIS PROJECT GUTENBERG EBOOK SAMPLE ***\r\n\r\nÆSOP’S FABLES\r\n\r\n$line\r\nwith UNESCO.\r\n\r\nA short verse\r\nAnd another line\r\n\r\n*** END OF THE PROJECT GUTENBERG EBOOK SAMPLE ***\r\nLicense',
      );
      final provider = BookProvider(repository: repo);
      await provider.openBook(_book);
      await provider.loadBookText();
      expect(
        provider.bookText,
        'ÆSOP’S FABLES\n\n$line with UNESCO.\n\nA short verse\nAnd another line',
      );
      await provider.loadBookText();
      expect(repo.fetches, 1);
    },
  );

  test(
    'long chapter entries keep line breaks and saved text offsets',
    () async {
      const first =
          'CHAPTER I. Down the Rabbit-Hole and a rather lengthy description';
      const second =
          'CHAPTER II. The Pool of Tears and another long chapter description';
      const text = '$first\n$second\nCHAPTER III. A Caucus-Race';
      final provider = BookProvider(repository: _Repo((_) async => text));
      await provider.openBook(_book);
      await provider.loadBookText();
      expect(provider.bookText, text);
      expect(provider.bookText!.length, text.replaceAll('\n', ' ').length);
      expect(
        provider.bookText!.indexOf('CHAPTER III'),
        text.indexOf('CHAPTER III'),
      );
    },
  );

  test('short indented contents preserve offsets in following prose', () async {
    const text =
        'CONTENTS\n\n  CHAPTER I. A beginning\n    CHAPTER II. An ending\n\nFollowing paragraph.';
    const normalized =
        'CONTENTS\n\nCHAPTER I. A beginning\n    CHAPTER II. An ending\n\nFollowing paragraph.';
    final provider = BookProvider(repository: _Repo((_) async => text));
    await provider.openBook(_book);
    await provider.loadBookText();
    // Same trim-per-paragraph behavior as before the formatting fix.
    expect(provider.bookText, normalized);
    expect(provider.bookText!.length, normalized.length);
    expect(
      provider.bookText!.indexOf('Following paragraph.'),
      normalized.indexOf('Following paragraph.'),
    );
  });

  test('reusing loaded text keeps the separate download error', () async {
    final repo = _Repo((_) async => 'Already loaded book');
    final provider = BookProvider(repository: repo);
    await provider.openBook(_book);
    await provider.loadBookText();
    await provider.downloadBook();
    expect(provider.error, isNotNull);
    await provider.loadBookText();
    expect(provider.textError, isNull);
    expect(provider.error, isNotNull);
    expect(provider.bookText, 'Already loaded book');
    expect(repo.fetches, 1);
  });

  test(
    'pagination preserves each complete word and its reading order',
    () async {
      final words = List.generate(250, (i) => 'word$i');
      final provider = BookProvider(
        repository: _Repo((_) async => words.join(' ')),
      );
      await provider.openBook(_book);
      await provider.loadBookText(charsPerPage: 53);
      expect(provider.totalPages, greaterThan(2));
      expect(provider.pages.join(' ').split(RegExp(r'\s+')), words);
    },
  );

  test(
    'late completion for a previous book cannot replace the open book',
    () async {
      final first = Completer<String>();
      final provider = BookProvider(
        repository: _Repo(
          (book) =>
              book.id == 'a' ? first.future : Future.value('The second book.'),
        ),
      );
      await provider.openBook(_book);
      final oldLoad = provider.loadBookText();
      await provider.openBook(const Book(id: 'b', title: 'Second'));
      await provider.loadBookText();
      first.complete('Old book content');
      await oldLoad;
      expect(provider.currentBook!.id, 'b');
      expect(provider.bookText, 'The second book.');
      expect(provider.error, isNull);
      expect(provider.isLoading, isFalse);
    },
  );

  test(
    'late failure for a previous book cannot poison the current reader',
    () async {
      final first = Completer<String>();
      final provider = BookProvider(
        repository: _Repo(
          (book) => book.id == 'a' ? first.future : Future.value('Second book'),
        ),
      );
      await provider.openBook(_book);
      final oldLoad = provider.loadBookText();
      await provider.openBook(const Book(id: 'b', title: 'Second'));
      await provider.loadBookText();
      first.completeError(Exception('first book failed'));
      await oldLoad;
      expect(provider.bookText, 'Second book');
      expect(provider.error, isNull);
    },
  );

  test(
    'a late load cannot overwrite a reopened instance of the same book',
    () async {
      final first = Completer<String>();
      var fetches = 0;
      final provider = BookProvider(
        repository: _Repo((_) {
          fetches++;
          return fetches == 1 ? first.future : Future.value('Reopened text');
        }),
      );
      addTearDown(provider.dispose);
      await provider.openBook(_book);
      final oldLoad = provider.loadBookText();
      await provider.openBook(_book);
      await provider.loadBookText();
      first.complete('Previous reader instance');
      await oldLoad;
      expect(provider.bookText, 'Reopened text');
      expect(provider.textError, isNull);
      expect(provider.isLoadingText, isFalse);
    },
  );

  test('account reset discards an outstanding reader response', () async {
    final response = Completer<String>();
    final provider = BookProvider(repository: _Repo((_) => response.future));
    addTearDown(provider.dispose);
    await provider.openBook(_book);
    final request = provider.loadBookText();
    expect(provider.isLoadingText, isTrue);
    provider.reset();
    response.complete('Previous account reader text');
    await request;
    expect(provider.currentBook, isNull);
    expect(provider.bookText, isNull);
    expect(provider.pages, isEmpty);
    expect(provider.textError, isNull);
    expect(provider.isLoadingText, isFalse);
  });
}
