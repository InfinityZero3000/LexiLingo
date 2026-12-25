import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/books/data/repositories/book_repository.dart';
import 'package:lexilingo_app/features/books/domain/entities/book_entities.dart';
import 'package:lexilingo_app/features/books/presentation/providers/book_provider.dart';

final _text = List.generate(1500, (i) => 'word$i').join(' ');

class _Repo extends BookRepository {
  _Repo(this.answers);

  /// What the server says to each milestone claim, in order.
  final List<bool> answers;
  final claims = <String>[];

  @override
  Future<UserBook?> getProgress(String bookId) async => null;

  @override
  Future<void> saveProgress(UserBook p) async {}

  @override
  Future<void> saveReadingSnapshot(Book book) async {}

  @override
  Future<List<Bookmark>> getBookmarks(String bookId) async => [];

  @override
  Future<String?> getDownloadedPath(String bookId) async => null;

  @override
  Future<String> fetchBookText(Book book) async => _text;

  @override
  Future<bool> awardMilestone({
    required int baseXp,
    required String sourceId,
    required String sourceDetail,
  }) async {
    claims.add(sourceId);
    return answers.isEmpty ? true : answers.removeAt(0);
  }
}

const _book = Book(id: 'gutenberg-11', title: 'T');

void main() {
  test(
    'a milestone the server is not ready to pay is not re-sent on every page',
    () async {
      final repo = _Repo([false]);
      final provider = BookProvider(repository: repo);
      await provider.openBook(_book);
      await provider.loadBookText(charsPerPage: 1000);
      final half = provider.totalPages ~/ 2 + 1;

      await provider.goToPage(half);
      await pumpEventQueue();
      await provider.goToPage(half + 1);
      await pumpEventQueue();

      expect(repo.claims, ['book_milestone_gutenberg-11_50pct']);
    },
  );

  test('a paid milestone is claimed once', () async {
    final repo = _Repo([true]);
    final provider = BookProvider(repository: repo);
    await provider.openBook(_book);
    await provider.loadBookText(charsPerPage: 1000);
    final half = provider.totalPages ~/ 2 + 1;

    await provider.goToPage(half);
    await pumpEventQueue();
    await provider.goToPage(half + 1);
    await pumpEventQueue();

    expect(repo.claims, ['book_milestone_gutenberg-11_50pct']);
  });

  test('on the last page 100% is claimed only once 50% is paid', () async {
    final repo = _Repo([true, true]);
    final provider = BookProvider(repository: repo);
    await provider.openBook(_book);
    await provider.loadBookText(charsPerPage: 1000);

    await provider.goToPage(provider.totalPages - 1);
    await pumpEventQueue();

    expect(repo.claims, [
      'book_milestone_gutenberg-11_50pct',
      'book_milestone_gutenberg-11_100pct',
    ]);
  });

  test('100% is not claimed while 50% is not paid', () async {
    final repo = _Repo([false]);
    final provider = BookProvider(repository: repo);
    await provider.openBook(_book);
    await provider.loadBookText(charsPerPage: 1000);

    await provider.goToPage(provider.totalPages - 1);
    await pumpEventQueue();

    expect(repo.claims, ['book_milestone_gutenberg-11_50pct']);
  });
}
