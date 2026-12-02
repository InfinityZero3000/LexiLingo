import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/services/progress_refresh_coordinator.dart';

void main() {
  late ProgressRefreshCoordinator coordinator;

  setUp(() => coordinator = ProgressRefreshCoordinator());
  tearDown(() => coordinator.dispose());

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

  test('signing in after the refresh gate attaches loads the new account', () async {
    var loads = 0;
    coordinator.attach(() async => loads++);
    expect(loads, 0);

    coordinator.setSession('learner');
    await Future<void>.delayed(Duration.zero);

    expect(loads, 1);
    expect(coordinator.needsRefresh, isFalse);
  });
}
