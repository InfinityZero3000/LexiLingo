import 'package:flutter/widgets.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:lexilingo_app/core/di/service_locator.dart' as di;
import 'package:lexilingo_app/core/services/local_cache_service.dart';
import 'package:lexilingo_app/features/books/data/repositories/book_repository.dart';
import 'package:lexilingo_app/features/books/domain/entities/book_entities.dart';
import 'package:lexilingo_app/main.dart';
import 'package:lexilingo_app/features/books/presentation/providers/book_provider.dart';

class _Repository extends BookRepository {
  _Repository(http.Client client, DateTime Function() now)
    : super(client: client, now: now);
  @override
  Future<String?> getDownloadedPath(String bookId) async => null;
  @override
  Future<UserBook?> getProgress(String bookId) async => null;
  @override
  Future<List<Bookmark>> getBookmarks(String bookId) async => [];
}

void main() {
  const book = Book(
    id: 'a',
    title: 'Book',
    downloadUrl: 'https://example.org/a.txt',
  );

  testWidgets('system memory pressure releases API and book text RAM caches', (
    tester,
  ) async {
    var requests = 0;
    final repo = _Repository(
      MockClient((_) async => http.Response('Version ${++requests}', 200)),
      DateTime.now,
    );
    di.sl.registerSingleton<BookRepository>(repo);
    addTearDown(() => di.sl.unregister<BookRepository>());
    final cache = LocalCacheService.instance;
    cache.clearMemory();
    addTearDown(cache.clearMemory);
    cache.debugPutMemory('news:public', {'title': 'Public'});
    final reader = BookProvider(repository: repo);
    addTearDown(reader.dispose);
    await reader.openBook(book);
    await reader.loadBookText();
    expect(reader.pages, ['Version 1']);
    final observer =
        const LexiLingoApp().createState() as WidgetsBindingObserver;
    tester.binding.addObserver(observer);
    addTearDown(() => tester.binding.removeObserver(observer));
    tester.binding.handleMemoryPressure();
    expect(cache.debugMemoryKeys, isEmpty);
    expect(reader.pages, ['Version 1']);
    expect(reader.bookText, 'Version 1');
    expect(await repo.fetchBookText(book), 'Version 2');
  });

  testWidgets(
    'resuming the app prunes old book text while preserving a fresh volume',
    (tester) async {
      var now = DateTime.utc(2026, 11, 29);
      final requests = <String>[];
      final repo = _Repository(
        MockClient((request) async {
          requests.add(request.url.path);
          return http.Response('Book ${request.url.path}', 200);
        }),
        () => now,
      );
      di.sl.registerSingleton<BookRepository>(repo);
      addTearDown(() => di.sl.unregister<BookRepository>());
      await repo.fetchBookText(book);
      now = now.add(const Duration(minutes: 20));
      const fresh = Book(
        id: 'b',
        title: 'Fresh',
        downloadUrl: 'https://example.org/b.txt',
      );
      await repo.fetchBookText(fresh);
      now = now.add(const Duration(minutes: 10));
      final observer =
          const LexiLingoApp().createState() as WidgetsBindingObserver;
      observer.didChangeAppLifecycleState(AppLifecycleState.resumed);
      await repo.fetchBookText(fresh);
      await repo.fetchBookText(book);
      expect(requests, ['/a.txt', '/b.txt', '/a.txt']);
    },
  );
}
