import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/services/progress_refresh_coordinator.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';
import 'package:lexilingo_app/features/progress/presentation/widgets/progress_refresh_gate.dart';

Future<ProgressRefreshCoordinator> _pump(
  WidgetTester tester,
  Future<void> Function() reload,
) async {
  final coordinator = ProgressRefreshCoordinator(now: tester.binding.clock.now);
  addTearDown(coordinator.dispose);
  await tester.pumpWidget(
    MaterialApp(
      scaffoldMessengerKey: AppNotifier.scaffoldMessengerKey,
      home: Scaffold(
        body: ProgressRefreshGate(
          coordinator: coordinator,
          child: const Text('content'),
        ),
      ),
    ),
  );
  coordinator.attach(reload);
  coordinator.setSession('u1');
  await tester.pump();
  return coordinator;
}

void main() {
  testWidgets('rapid browser focus changes reuse a recent successful refresh', (
    tester,
  ) async {
    var calls = 0;
    final coordinator = await _pump(tester, () async => calls++);
    final revision = coordinator.revision;
    for (var i = 0; i < 10; i++) {
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await tester.pump();
    }
    expect(calls, 1);
    expect(coordinator.revision, revision);
    await tester.pump(const Duration(minutes: 2));
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await tester.pump();
    expect(calls, 2);
  });

  testWidgets(
    'focus changes during a refresh do not invalidate it or queue another pass',
    (tester) async {
      final pending = Completer<void>();
      var calls = 0;
      final coordinator = await _pump(tester, () async {
        calls++;
        await pending.future;
      });
      final revision = coordinator.revision;
      for (var i = 0; i < 10; i++) {
        tester.binding.handleAppLifecycleStateChanged(
          AppLifecycleState.inactive,
        );
        tester.binding.handleAppLifecycleStateChanged(
          AppLifecycleState.resumed,
        );
        await tester.pump();
      }
      expect(calls, 1);
      expect(coordinator.revision, revision);
      pending.complete();
      await tester.pump();
      expect(calls, 1);
      expect(coordinator.needsRefresh, isFalse);
    },
  );

  testWidgets(
    'hidden pages do not retry and refocusing preserves retry backoff',
    (tester) async {
      var calls = 0;
      final coordinator = await _pump(tester, () async {
        calls++;
        throw StateError('offline');
      });
      final revision = coordinator.revision;
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
      await tester.pump(const Duration(minutes: 10));
      expect(calls, 1);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await tester.pump(const Duration(seconds: 59));
      expect(calls, 1);
      await tester.pump(const Duration(seconds: 1));
      await tester.pump();
      expect(calls, 2);
      expect(coordinator.revision, revision);
    },
  );

  testWidgets('a real mutation still refreshes immediately while hidden', (
    tester,
  ) async {
    var calls = 0;
    final coordinator = await _pump(tester, () async => calls++);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
    coordinator.mutationCommitted(sessionEpoch: coordinator.sessionEpoch);
    await tester.pump();
    expect(calls, 2);
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await tester.pump();
    expect(calls, 2);
  });

  testWidgets('signing out cancels a pending failed-session retry', (
    tester,
  ) async {
    var calls = 0;
    final coordinator = await _pump(tester, () async {
      calls++;
      throw StateError('offline');
    });
    coordinator.setSession(null);
    await tester.pump(const Duration(minutes: 10));
    expect(calls, 1);
    expect(coordinator.hasSession, isFalse);
  });

  setUp(AppNotifier.resetForTest);

  testWidgets('a single failed reload is retried quietly and never shown', (
    tester,
  ) async {
    var calls = 0;
    await _pump(tester, () async {
      if (++calls == 1) throw StateError('blip');
    });
    await tester.pump(const Duration(seconds: 61));
    await tester.pump();

    expect(calls, 2);
    expect(find.byType(MaterialBanner), findsNothing);
    expect(find.byType(SnackBar), findsNothing);
  });

  testWidgets('a failure that persists shows a snackbar that goes away', (
    tester,
  ) async {
    await _pump(tester, () async => throw StateError('down'));
    await tester.pump(const Duration(seconds: 61));
    await tester.pump();
    await tester.pump();

    expect(find.byType(SnackBar), findsOneWidget);
    expect(find.byType(MaterialBanner), findsNothing);

    for (var i = 0; i < 6; i++) {
      await tester.pump(const Duration(seconds: 1));
    }
    expect(find.byType(SnackBar), findsNothing);
  });

  testWidgets('a long outage keeps retrying with growing gaps until it heals', (
    tester,
  ) async {
    var calls = 0;
    var down = true;
    await _pump(tester, () async {
      calls++;
      if (down) throw StateError('down');
    });
    // Full refresh passes back off by 60/120/240/300 seconds.
    for (final seconds in [60, 120, 240, 300]) {
      await tester.pump(Duration(seconds: seconds));
      await tester.pump();
    }
    expect(calls, 5);
    down = false;
    await tester.pump(const Duration(seconds: 300));
    await tester.pump();
    expect(calls, 6);
    await tester.pump(const Duration(minutes: 10));
    expect(calls, 6);
  });

  testWidgets('the notice queues behind another screen\'s snackbar', (
    tester,
  ) async {
    final coordinator = await _pump(
      tester,
      () async => throw StateError('down'),
    );
    AppNotifier.info(
      'Saved',
      actionLabel: 'Undo',
      onAction: () {},
      duration: const Duration(minutes: 2),
    );
    await tester.pump(const Duration(seconds: 61));
    await tester.pump();
    expect(find.text('Undo'), findsOneWidget);
    expect(coordinator.lastError, isNotNull);
  });
}
