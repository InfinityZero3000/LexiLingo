import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/services/progress_refresh_coordinator.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';
import 'package:lexilingo_app/features/progress/presentation/widgets/progress_refresh_gate.dart';

Future<ProgressRefreshCoordinator> _pump(
  WidgetTester tester,
  Future<void> Function() reload,
) async {
  final coordinator = ProgressRefreshCoordinator();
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
  setUp(AppNotifier.resetForTest);

  testWidgets('a single failed reload is retried quietly and never shown', (
    tester,
  ) async {
    var calls = 0;
    await _pump(tester, () async {
      if (++calls == 1) throw StateError('blip');
    });
    await tester.pump(const Duration(seconds: 4));
    await tester.pump();

    expect(calls, 2);
    expect(find.byType(MaterialBanner), findsNothing);
    expect(find.byType(SnackBar), findsNothing);
  });

  testWidgets('a failure that persists shows a snackbar that goes away', (
    tester,
  ) async {
    await _pump(tester, () async => throw StateError('down'));
    await tester.pump(const Duration(seconds: 4));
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
    // Retries at +3s, +6s, +12s, +24s after each failure.
    for (var i = 0; i < 50; i++) {
      await tester.pump(const Duration(seconds: 1));
    }
    expect(calls, 5);
    down = false;
    await tester.pump(const Duration(seconds: 48));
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
      duration: const Duration(seconds: 10),
    );
    await tester.pump(const Duration(seconds: 4));
    await tester.pump();
    expect(find.text('Undo'), findsOneWidget);
    expect(coordinator.lastError, isNotNull);
  });
}
