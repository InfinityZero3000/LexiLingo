import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/books/data/repositories/book_repository.dart';
import 'package:lexilingo_app/features/books/domain/entities/book_entities.dart';
import 'package:lexilingo_app/features/books/presentation/providers/book_provider.dart';

final _text = List.generate(1500, (i) => 'word$i').join(' ');

class _Repo extends BookRepository {
  _Repo({this.progress});

  final UserBook? progress;
  final saved = <UserBook>[];
  var marks = <Bookmark>[];

  @override
  Future<UserBook?> getProgress(String bookId) async => progress;

  @override
  Future<void> saveProgress(UserBook p) async => saved.add(p);

  @override
  Future<void> saveReadingSnapshot(Book book) async {}

  @override
  Future<List<Bookmark>> getBookmarks(String bookId) async => [...marks];

  @override
  Future<void> addBookmark(Bookmark bookmark) async =>
      marks = [...marks.where((b) => b.id != bookmark.id), bookmark];

  @override
  Future<void> removeBookmarks(String bookId, Set<String> ids) async =>
      marks = marks.where((b) => !ids.contains(b.id)).toList();

  @override
  Future<String?> getDownloadedPath(String bookId) async => null;

  @override
  Future<String> fetchBookText(Book book) async => _text;

  @override
  Future<void> awardXP({
    required int baseXp,
    required String sourceId,
    String sourceDetail = 'book_reading',
  }) async {}
}

const _book = Book(id: 'b1', title: 'T');

Future<(BookProvider, _Repo)> _open({UserBook? progress}) async {
  final repo = _Repo(progress: progress);
  final provider = BookProvider(repository: repo);
  await provider.openBook(_book);
  await provider.loadBookText(charsPerPage: 1000);
  return (provider, repo);
}

void main() {
  test('a page never starts in the middle of a word', () async {
    final (provider, _) = await _open();
    final text = provider.bookText!;

    expect(provider.totalPages, greaterThan(5));
    for (final start in provider.pageStarts.skip(1)) {
      expect(text[start - 1].trim(), isEmpty, reason: 'page at $start');
    }
    expect(provider.pages.length, provider.pageStarts.length);
  });

  test('goToPosition saves the exact place and moves the page', () async {
    final (provider, repo) = await _open();
    var notified = 0;
    provider.addListener(() => notified++);
    final inPage3 = provider.pageStarts[3] + 40;

    await provider.goToPosition(inPage3);

    expect(provider.currentPage, 3);
    expect(provider.currentOffset, inPage3);
    expect(repo.saved.last.textOffset, inPage3);
    expect(repo.saved.last.currentPage, 3);
    expect(notified, 1);

    await provider.goToPosition(inPage3 + 100);
    expect(notified, 1, reason: 'same page: saved, but nothing to rebuild');
    expect(repo.saved.last.textOffset, inPage3 + 100);
  });

  test('a screen reaching the last page completes the book', () async {
    final (provider, repo) = await _open();
    final last = provider.totalPages - 1;
    final start = provider.pageStarts[last - 1] + 10;

    await provider.goToPosition(start, reached: provider.bookText!.length - 1);

    expect(provider.currentPage, last);
    expect(
      provider.currentOffset,
      start,
      reason: 'resume where the screen begins',
    );
    expect(repo.saved.last.textOffset, start);
  });

  test(
    'scrolling credits visible pages without losing the resume anchor',
    () async {
      final (provider, repo) = await _open();
      final anchor = provider.pageStarts[2] + 50;
      final reached = provider.pageStarts[3] + 50;
      await provider.goToPosition(
        anchor,
        reached: reached,
        resumeAtOffset: true,
      );

      expect(provider.currentPage, 2);
      expect(provider.currentOffset, anchor);
      expect(provider.furthestPage, 3);
      expect(repo.saved.last.furthestPage, 3);
      final (reopened, _) = await _open(progress: repo.saved.last);
      expect(reopened.currentOffset, anchor);
      expect(reopened.furthestPage, 3);
    },
  );

  test(
    'bookmark on a scrolling chunk saves the visible source offset',
    () async {
      final (provider, repo) = await _open();
      final start = provider.pageStarts[2];
      final end = start + 300;
      final anchor = start + 100;
      await provider.toggleBookmarkAt(start, end, offset: anchor);
      expect(repo.marks.single.offset, anchor);
      expect(provider.isBookmarkedBetween(start, end), isTrue);
      await provider.toggleBookmarkAt(start, end, offset: start + 120);
      expect(repo.marks, isEmpty);
    },
  );

  test('the saved place comes back when it still lies in its page', () async {
    final probe = (await _open()).$1;
    final offset = probe.pageStarts[4] + 55;

    final (provider, _) = await _open(
      progress: UserBook(bookId: 'b1', currentPage: 4, textOffset: offset),
    );

    expect(provider.currentPage, 4);
    expect(provider.currentOffset, offset);
  });

  test(
    'a saved place outside its page is dropped for the page start',
    () async {
      final probe = (await _open()).$1;
      final elsewhere = probe.pageStarts[1] + 5;

      final (provider, _) = await _open(
        progress: UserBook(bookId: 'b1', currentPage: 4, textOffset: elsewhere),
      );

      expect(provider.currentPage, 4);
      expect(provider.currentOffset, provider.pageStarts[4]);
    },
  );

  test(
    'progress from before offsets existed still opens on its page',
    () async {
      final (provider, _) = await _open(
        progress: const UserBook(bookId: 'b1', currentPage: 2),
      );

      expect(provider.currentPage, 2);
      expect(provider.currentOffset, provider.pageStarts[2]);
    },
  );

  test('a bookmark marks one stretch of text and toggles off again', () async {
    final (provider, repo) = await _open();
    final start = provider.pageStarts[2];
    final end = start + 300;

    await provider.toggleBookmarkAt(start, end);
    expect(provider.isBookmarkedBetween(start, end), isTrue);
    expect(provider.isBookmarkedBetween(end, end + 300), isFalse);
    expect(repo.marks.single.offset, start);

    await provider.toggleBookmarkAt(start, end);
    expect(provider.bookmarks, isEmpty);
  });

  test(
    'a bookmark saved without an offset sits at the start of its page',
    () async {
      final (provider, repo) = await _open();
      repo.marks = [
        Bookmark(id: 'old', bookId: 'b1', page: 3, createdAt: DateTime(2026)),
      ];
      await provider.openBook(_book);
      await provider.loadBookText(charsPerPage: 1000);

      expect(
        provider.bookmarkOffset(provider.bookmarks.single),
        provider.pageStarts[3],
      );
    },
  );
}
