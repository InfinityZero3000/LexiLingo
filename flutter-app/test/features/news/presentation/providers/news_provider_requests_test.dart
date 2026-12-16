import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/news/data/repositories/news_repository.dart';
import 'package:lexilingo_app/features/news/domain/entities/news_entities.dart';
import 'package:lexilingo_app/features/news/presentation/providers/news_provider.dart';

class _Repository extends NewsRepository {
  final requests =
      <({String? query, int page, Completer<List<NewsArticle>> result})>[];

  @override
  Future<List<NewsArticle>> getArticles({
    String category = 'general',
    String? level,
    int page = 1,
    String? query,
  }) {
    final result = Completer<List<NewsArticle>>();
    requests.add((query: query, page: page, result: result));
    return result.future;
  }

  void resolve(int index, String id) =>
      requests[index].result.complete([NewsArticle(id: id, title: id)]);
}

void main() {
  late _Repository repo;
  late NewsProvider provider;

  setUp(() {
    repo = _Repository();
    provider = NewsProvider(repository: repo);
    addTearDown(provider.dispose);
  });

  test('the latest category wins even when it finishes first', () async {
    final first = provider.selectCategory('science');
    final second = provider.selectCategory('business');
    repo.resolve(1, 'business');
    await second;
    repo.resolve(0, 'science');
    await first;
    expect(provider.articles.single.id, provider.selectedCategory);
    expect(provider.isLoading, isFalse);
  });

  test('an old error cannot change the new search or loading flag', () async {
    final first = provider.selectLevel('B2');
    final second = provider.searchArticles('music');
    repo.requests.first.result.completeError(Exception('late'));
    await first;
    expect(provider.error, isNull);
    expect(provider.isLoading, isTrue);
    repo.resolve(1, 'music');
    await second;
    expect(provider.articles.single.id, 'music');
  });

  test(
    'pagination keeps the query, retries failed pages and ignores stale data',
    () async {
      final search = provider.searchArticles('music');
      repo.resolve(0, 'song');
      await search;
      final page = provider.loadMore();
      await provider.loadMore();
      expect(repo.requests.length, 2);
      repo.requests[1].result.completeError(Exception('offline'));
      await page;
      final retry = provider.loadMore();
      expect(repo.requests.map((r) => r.page), [1, 2, 2]);
      expect(repo.requests.last.query, 'music');
      final refresh = provider.selectCategory('sports');
      repo.resolve(3, 'tennis');
      await refresh;
      repo.resolve(2, 'band');
      await retry;
      expect(provider.articles.single.id, 'tennis');
      expect(provider.error, isNull);
    },
  );

  test('reset cancels pending searches', () async {
    final first = provider.searchArticles('music');
    provider.reset();
    repo.resolve(0, 'song');
    await first;
    expect(provider.articles, isEmpty);
    expect(provider.isLoading, isFalse);
  });
}
