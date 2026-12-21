import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/streak_indicator.dart';
import 'package:lexilingo_app/features/progress/presentation/widgets/streak_milestone_overlay.dart';

void main() {
  testWidgets('only a mounted streak increase pops', (tester) async {
    Future<void> show(int? days) => tester.pumpWidget(
      MaterialApp(home: StreakIndicator(streakDays: days, compact: true)),
    );

    await show(null);
    await show(4);
    expect(FxFrameMonitor.instance.activeEffects, 0);
    await show(5);
    expect(FxFrameMonitor.instance.activeEffects, 1);
    await tester.pumpAndSettle();
    await show(5);
    await show(3);
    expect(FxFrameMonitor.instance.activeEffects, 0);
  });

  for (final days in [60, 100]) {
    testWidgets('day $days uses fire instead of another milestone’s badge', (
      tester,
    ) async {
      await tester.pumpWidget(
        MaterialApp(
          home: StreakMilestoneOverlay(streakDays: days, onDismiss: () {}),
        ),
      );
      expect(find.text('$days'), findsOneWidget);
      expect(find.byIcon(Icons.local_fire_department_rounded), findsOneWidget);
      expect(find.byType(Image), findsNothing);
      await tester.pumpWidget(const SizedBox.shrink());
    });
  }

  for (final reduced in [false, true]) {
    testWidgets('tap dismisses immediately, reduced=$reduced', (tester) async {
      var taps = 0;
      await tester.pumpWidget(MaterialApp(home: MediaQuery(
        data: MediaQueryData(disableAnimations: reduced),
        child: StreakMilestoneOverlay(streakDays: 12, onDismiss: () => taps++),
      )));
      await tester.tap(find.text('12'));
      expect(taps, 1);
      await tester.pumpAndSettle();
      expect(taps, 1);
    });

    testWidgets('streak dismissal fires once with reduced motion $reduced', (tester) async {
      tester.platformDispatcher.accessibilityFeaturesTestValue =
          FakeAccessibilityFeatures(disableAnimations: reduced);
      addTearDown(tester.platformDispatcher.clearAccessibilityFeaturesTestValue);
      var dismissed = 0;
      await tester.pumpWidget(const MaterialApp(home: Scaffold()));
      final done = StreakMilestoneOverlay.show(
        tester.element(find.byType(Scaffold)),
        streakDays: 12,
        onDismiss: () => dismissed++,
      );
      await tester.pump();
      final stage = tester.widget<FxCelebrationStage>(find.byType(FxCelebrationStage));
      expect(stage.eventId, 'streak:12');
      expect(stage.priority, FxMilestonePriority.streak);
      if (reduced) {
        expect(FxFrameMonitor.instance.activeEffects, 0);
        expect(find.text('12'), findsOneWidget);
      } else {
        await tester.pump(const Duration(milliseconds: 1450));
      }
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 2900));
      expect(dismissed, 0);
      await tester.pump(const Duration(milliseconds: 150));
      await tester.pumpAndSettle();
      await done;
      expect(dismissed, 1);
      expect(find.byType(StreakMilestoneOverlay), findsNothing);
      expect(FxFrameMonitor.instance.activeEffects, 0);
    });
  }
}
