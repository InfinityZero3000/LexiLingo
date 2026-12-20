import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/services/progress_refresh_coordinator.dart';

void main() {
  late ProgressRefreshCoordinator coordinator;

  setUp(() => coordinator = ProgressRefreshCoordinator());
  tearDown(() => coordinator.dispose());

  test(
    'passive refresh reuses successful data and loads again only when stale',
    () async {
      var now = DateTime.utc(2026, 12, 4);
      coordinator.dispose();
      coordinator = ProgressRefreshCoordinator(now: () => now);
      var loads = 0;
      coordinator.attach(() async => loads++);
      coordinator.setSession('learner');
      await Future<void>.delayed(Duration.zero);
      final revision = coordinator.revision;
      for (var i = 0; i < 10; i++) {
        await coordinator.refreshIfStale();
      }
      expect(loads, 1);
      expect(coordinator.revision, revision);
      now = now.add(const Duration(minutes: 2));
      await coordinator.refreshIfStale();
      expect(loads, 2);
      expect(coordinator.revision, revision + 1);
      await coordinator.refresh();
      expect(
        loads,
        3,
      ); // An explicit pull-to-refresh bypasses the passive window.
    },
  );

  test('passive refresh joins an in-flight run without dirtying it', () async {
    final pending = Completer<void>();
    var loads = 0;
    coordinator.attach(() async {
      loads++;
      await pending.future;
    });
    coordinator.setSession('learner');
    await Future<void>.delayed(Duration.zero);
    final revision = coordinator.revision;
    final passive = coordinator.refreshIfStale();
    expect(coordinator.revision, revision);
    pending.complete();
    await passive;
    expect(loads, 1);
    expect(coordinator.needsRefresh, isFalse);
  });

  test(
    'passive focus does not bypass a failure; retry keeps the same revision',
    () async {
      var loads = 0;
      coordinator.attach(() async {
        if (++loads == 1) throw StateError('offline');
      });
      coordinator.setSession('learner');
      await Future<void>.delayed(Duration.zero);
      final revision = coordinator.revision;
      await coordinator.refreshIfStale();
      expect(loads, 1);
      expect(coordinator.needsRefresh, isTrue);
      await coordinator.retryPending();
      expect(loads, 2);
      expect(coordinator.revision, revision);
      expect(coordinator.needsRefresh, isFalse);
      await coordinator.retryPending();
      expect(loads, 2);
    },
  );

  test(
    'account switch cannot reuse another learner successful freshness',
    () async {
      var loads = 0;
      coordinator.attach(() async => loads++);
      coordinator.setSession('first');
      await Future<void>.delayed(Duration.zero);
      coordinator.setSession('second');
      await coordinator.refreshIfStale();
      expect(loads, 2);
      coordinator.setSession(null);
      await coordinator.refreshIfStale();
      await coordinator.retryPending();
      expect(loads, 2);
    },
  );

  test('a mutation before a page attaches remains pending', () async {
    coordinator.setSession('learner');
    coordinator.mutationCommitted(sessionEpoch: coordinator.sessionEpoch);
    expect(coordinator.needsRefresh, isTrue);
    var loads = 0;
    coordinator.attach(() async => loads++);
    await Future<void>.delayed(Duration.zero);
    expect(loads, 1);
    expect(coordinator.needsRefresh, isFalse);
  });

  test('simultaneous mutations share a reload', () async {
    coordinator.setSession('learner');
    var loads = 0;
    coordinator.attach(() async => loads++);
    await Future<void>.delayed(Duration.zero);
    final epoch = coordinator.sessionEpoch;

    coordinator.mutationCommitted(sessionEpoch: epoch);
    coordinator.mutationCommitted(sessionEpoch: epoch);
    coordinator.mutationCommitted(sessionEpoch: epoch);
    await Future<void>.delayed(Duration.zero);

    expect(loads, 2);
    expect(coordinator.needsRefresh, isFalse);
  });

  test('a mutation during an old read forces another reload', () async {
    coordinator.setSession('learner');
    final firstRead = Completer<void>();
    var loads = 0;
    coordinator.attach(() async {
      loads++;
      if (loads == 1) await firstRead.future;
    });
    await Future<void>.delayed(Duration.zero);
    expect(loads, 1);
    coordinator.mutationCommitted(sessionEpoch: coordinator.sessionEpoch);
    firstRead.complete();
    await Future<void>.delayed(Duration.zero);

    expect(loads, 2);
    expect(coordinator.needsRefresh, isFalse);
    expect(coordinator.isRefreshing, isFalse);
  });

  test(
    'a failed refresh stays dirty and an explicit refresh retries',
    () async {
      coordinator.setSession('learner');
      var loads = 0;
      coordinator.attach(() async {
        loads++;
        if (loads == 1) throw StateError('offline');
      });
      await Future<void>.delayed(Duration.zero);
      expect(coordinator.needsRefresh, isTrue);
      expect(coordinator.lastError, isA<StateError>());

      await coordinator.refresh();

      expect(loads, 2);
      expect(coordinator.needsRefresh, isFalse);
      expect(coordinator.lastError, isNull);
    },
  );

  test(
    'late responses from another account cannot dirty the new account',
    () async {
      coordinator.setSession('first');
      final oldEpoch = coordinator.sessionEpoch;
      final oldRead = Completer<void>();
      var loads = 0;
      coordinator.attach(() async {
        loads++;
        if (loads == 1) await oldRead.future;
      });
      await Future<void>.delayed(Duration.zero);
      coordinator.setSession('second');
      await coordinator.refresh();
      final newRevision = coordinator.revision;

      coordinator.mutationCommitted(sessionEpoch: oldEpoch);
      oldRead.completeError(StateError('old account failed'));
      await Future<void>.delayed(Duration.zero);

      expect(coordinator.revision, newRevision);
      expect(coordinator.needsRefresh, isFalse);
      expect(coordinator.lastError, isNull);
      expect(loads, 2);
    },
  );

  test('signed out mutations and refreshes issue no request', () async {
    var loads = 0;
    coordinator.attach(() async => loads++);
    coordinator.mutationCommitted(sessionEpoch: coordinator.sessionEpoch);
    await coordinator.refresh();
    expect(loads, 0);
    expect(coordinator.needsRefresh, isFalse);
  });

  test(
    'signing in after the refresh gate attaches loads the new account',
    () async {
      var loads = 0;
      coordinator.attach(() async => loads++);
      expect(loads, 0);

      coordinator.setSession('learner');
      await Future<void>.delayed(Duration.zero);

      expect(loads, 1);
      expect(coordinator.needsRefresh, isFalse);
    },
  );

  group('review refresh scope', () {
    late List<String> calls;

    Future<void> start(WidgetTester tester, {bool failReviews = false}) async {
      coordinator.dispose();
      coordinator = ProgressRefreshCoordinator(now: tester.binding.clock.now);
      calls = [];
      coordinator.attach(
        () async => calls.add('full'),
        reloadReviews: () async {
          calls.add('reviews');
          if (failReviews) throw StateError('offline');
        },
      );
      coordinator.setSession('first');
      await tester.pump();
      expect(calls, ['full']);
      calls.clear();
    }

    void review() => coordinator.mutationCommitted(
      sessionEpoch: coordinator.sessionEpoch,
      review: true,
    );

    testWidgets('ratings share one pass without renewing full freshness', (
      tester,
    ) async {
      await start(tester);
      await tester.pump(const Duration(seconds: 119));
      review();
      await tester.pump(const Duration(milliseconds: 900));
      review();
      expect(calls, isEmpty);
      expect(coordinator.hasPendingReview, isTrue);
      await tester.pump(const Duration(milliseconds: 100));
      expect(calls, ['reviews']);
      expect(coordinator.hasPendingReview, isFalse);
      await coordinator.refreshIfStale();
      expect(calls, ['reviews', 'full']);
    });

    testWidgets('an explicit refresh consumes pending ratings immediately', (
      tester,
    ) async {
      await start(tester);
      review();
      await coordinator.refresh();
      expect(calls, ['full']);
      await tester.pump(const Duration(seconds: 2));
      expect(calls, ['full']);
      expect(coordinator.hasPendingReview, isFalse);
    });

    testWidgets('ratings on either side of another mutation keep full scope', (
      tester,
    ) async {
      await start(tester);
      review();
      coordinator.mutationCommitted(sessionEpoch: coordinator.sessionEpoch);
      review();
      await tester.pump();
      expect(calls, ['full']);
      await tester.pump(const Duration(seconds: 2));
      expect(calls, ['full']);
      expect(coordinator.needsRefresh, isFalse);
    });

    testWidgets('retry after a failed review pass restores full scope', (
      tester,
    ) async {
      await start(tester, failReviews: true);
      review();
      await tester.pump(const Duration(seconds: 1));
      expect(calls, ['reviews']);
      expect(coordinator.lastError, isA<StateError>());
      final revision = coordinator.revision;
      await coordinator.retryPending();
      expect(calls, ['reviews', 'full']);
      expect(coordinator.revision, revision);
      expect(coordinator.needsRefresh, isFalse);
      expect(coordinator.hasPendingReview, isFalse);
    });

    testWidgets('account switch cancels the old timer and starts a full pass', (
      tester,
    ) async {
      await start(tester);
      final oldEpoch = coordinator.sessionEpoch;
      review();
      coordinator.setSession('second');
      expect(coordinator.hasPendingReview, isFalse);
      review();
      await tester.pump();
      expect(calls, ['full']);
      coordinator.mutationCommitted(sessionEpoch: oldEpoch, review: true);
      await tester.pump(const Duration(seconds: 2));
      expect(calls, ['full']);
      expect(coordinator.needsRefresh, isFalse);
    });
  });

  group('refresh budget', () {
    testWidgets(
      'a 37-card review session cannot rerun the pass for every card',
      (tester) async {
        coordinator.dispose();
        coordinator = ProgressRefreshCoordinator(
          now: tester.binding.clock.now,
          burstWindow: const Duration(milliseconds: 300),
        )..setSession('learner');
        var loads = 0;
        coordinator.attach(() async {
          loads++;
          await Future<void>.delayed(const Duration(milliseconds: 5));
        });
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 20));
        final epoch = coordinator.sessionEpoch;
        loads = 0;

        for (var card = 0; card < 37; card++) {
          coordinator.mutationCommitted(sessionEpoch: epoch);
          await tester.pump(const Duration(milliseconds: 4));
        }

        expect(
          loads,
          lessThanOrEqualTo(3),
          reason: 'one pass per card is ~1000 requests',
        );
        expect(coordinator.needsRefresh, isTrue);

        await tester.pump(const Duration(milliseconds: 450));
        expect(
          coordinator.needsRefresh,
          isFalse,
          reason: 'the merged pass still runs',
        );
        expect(loads, lessThanOrEqualTo(4));
      },
    );

    test('an explicit refresh is never throttled', () async {
      coordinator = ProgressRefreshCoordinator(
        burstWindow: const Duration(seconds: 30),
      )..setSession('learner');
      var loads = 0;
      coordinator.attach(() async => loads++);
      await Future<void>.delayed(Duration.zero);
      for (var i = 0; i < 6; i++) {
        await coordinator.refresh();
      }
      expect(loads, 7);
    });

    test(
      'a new session starts with a fresh budget and no stale timer',
      () async {
        coordinator = ProgressRefreshCoordinator(
          burstWindow: const Duration(milliseconds: 200),
        )..setSession('a');
        var loads = 0;
        coordinator.attach(() async => loads++);
        await Future<void>.delayed(Duration.zero);
        final epoch = coordinator.sessionEpoch;
        for (var i = 0; i < 8; i++) {
          coordinator.mutationCommitted(sessionEpoch: epoch);
          await Future<void>.delayed(Duration.zero);
        }
        coordinator.setSession('b');
        loads = 0;
        await Future<void>.delayed(const Duration(milliseconds: 250));
        expect(loads, lessThanOrEqualTo(1));
      },
    );
  });
}
