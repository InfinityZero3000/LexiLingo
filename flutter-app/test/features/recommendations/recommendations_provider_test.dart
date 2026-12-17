import 'dart:async';

import 'package:dartz/dartz.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/features/recommendations/domain/entities/recommendation_item.dart';
import 'package:lexilingo_app/features/recommendations/domain/repositories/recommendations_repository.dart';
import 'package:lexilingo_app/features/recommendations/presentation/providers/recommendations_provider.dart';

RecommendationItem _item(String id) =>
    RecommendationItem(id: id, kind: RecommendationKind.course, title: id);

class _Repo implements RecommendationsRepository {
  final calls = <Completer<Either<Failure, Recommendations>>>[];
  final limits = <int>[];

  @override
  Future<Either<Failure, Recommendations>> getHome({required int limit}) {
    limits.add(limit);
    final call = Completer<Either<Failure, Recommendations>>();
    calls.add(call);
    return call.future;
  }
}

Either<Failure, Recommendations> _ok(List<String> ids) =>
    Right(Recommendations(items: ids.map(_item).toList()));

void main() {
  late _Repo repo;
  late RecommendationsProvider provider;

  setUp(() {
    repo = _Repo();
    provider = RecommendationsProvider(repository: repo);
  });

  test('loads the items, capped at what the page shows', () async {
    final load = provider.load();
    expect(provider.isLoading, isTrue);

    repo.calls.single.complete(_ok(['a', 'b', 'c', 'd', 'e']));
    await load;

    expect(repo.limits, [RecommendationsProvider.fetchLimit]);
    expect(provider.isLoading, isFalse);
    expect(provider.error, isNull);
    expect(provider.items.map((i) => i.id), ['a', 'b', 'c']);
  });

  test('a failure is reported and a retry recovers', () async {
    final failed = provider.load();
    repo.calls.single.complete(const Left(NetworkFailure('offline')));
    await failed;

    expect(provider.error, isNotNull);
    expect(provider.items, isEmpty);

    final retry = provider.load();
    expect(provider.error, isNull);
    repo.calls.last.complete(_ok(['a']));
    await retry;

    expect(provider.items.map((i) => i.id), ['a']);
  });

  test('a failed reload keeps the items already shown', () async {
    final first = provider.load();
    repo.calls.single.complete(_ok(['a']));
    await first;

    final second = provider.load();
    repo.calls.last.complete(const Left(NetworkFailure('offline')));
    await second;

    expect(provider.items.map((i) => i.id), ['a']);
    expect(provider.error, isNotNull);
  });

  test('overlapping loads share one request', () async {
    final first = provider.load();
    final second = provider.load();

    expect(repo.calls, hasLength(1));
    repo.calls.single.complete(_ok(['a']));
    await Future.wait([first, second]);
    expect(provider.items.map((i) => i.id), ['a']);
  });

  test('a recent load is not repeated inside maxAge', () async {
    final first = provider.load();
    repo.calls.single.complete(_ok(['a']));
    await first;

    await provider.load(maxAge: const Duration(minutes: 1));
    expect(repo.calls, hasLength(1));

    final forced = provider.load();
    expect(repo.calls, hasLength(2));
    repo.calls.last.complete(_ok(['b']));
    await forced;
    expect(provider.items.map((i) => i.id), ['b']);
  });

  test('a response that lands after reset() is dropped', () async {
    final stale = provider.load();
    provider.reset();
    expect(provider.isLoading, isFalse);

    repo.calls.single.complete(_ok(['previous-account']));
    await stale;

    expect(provider.items, isEmpty);
    expect(provider.isLoading, isFalse);
  });

  test(
    'a load after reset() is not folded into the abandoned request',
    () async {
      final stale = provider.load();
      provider.reset();
      final fresh = provider.load();

      expect(repo.calls, hasLength(2));
      repo.calls.first.complete(_ok(['previous-account']));
      repo.calls.last.complete(_ok(['next-account']));
      await Future.wait([stale, fresh]);

      expect(provider.items.map((i) => i.id), ['next-account']);
    },
  );

  test('reset() clears items and freshness', () async {
    final first = provider.load();
    repo.calls.single.complete(_ok(['a']));
    await first;

    provider.reset();
    expect(provider.items, isEmpty);

    final again = provider.load(maxAge: const Duration(minutes: 1));
    expect(repo.calls, hasLength(2));
    repo.calls.last.complete(_ok(['b']));
    await again;
  });
}
