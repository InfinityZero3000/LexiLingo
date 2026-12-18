import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';

Widget _quest(double progress, int xp, String? claimId, int? failure) {
  return Column(
    children: [
      FxProgress(
        eventId: 'quest:7:$progress',
        value: progress,
        builder: (_, value) => Text('${(value * 100).round()}%'),
      ),
      FxBurst(
        eventId: claimId,
        kind: FxKind.reward,
        tone: FxTone.warning,
        child: FxPop.checkmark(eventId: claimId),
      ),
      FxPulse(
        eventId: claimId,
        tone: FxTone.success,
        child: FxCount(
          eventId: claimId,
          value: xp,
          semanticLabel: '$xp XP',
          builder: (_, value) => Text('$value XP'),
        ),
      ),
      FxNudge(eventId: failure, child: const Text('Claim')),
    ],
  );
}

void main() {
  testWidgets('stable row receives a failure then a confirmed claim', (tester) async {
    Widget row(double progress, int xp, String? claimId, int? failure) =>
        MaterialApp(home: _quest(progress, xp, claimId, failure));
    await tester.pumpWidget(row(.5, 20, null, null));
    await tester.pumpWidget(row(.5, 20, null, 1));
    await tester.pumpAndSettle();
    await tester.pumpWidget(row(1, 40, 'quest:7:claim', null));
    await tester.pumpAndSettle();
    expect(find.text('40 XP'), findsOneWidget);
    expect(find.text('100%'), findsOneWidget);
  });

  testWidgets('newly opened milestone opts into first mount', (tester) async {
    await tester.pumpWidget(const MaterialApp(
      home: FxMilestoneScope(
        child: FxCelebrationStage(
          eventId: 'streak:30',
          animateInitial: true,
          intensity: FxIntensity.grand,
          priority: FxMilestonePriority.streak,
          hero: Icon(Icons.local_fire_department),
          body: Text('30 days'),
        ),
      ),
    ));
    expect(FxFrameMonitor.instance.activeEffects, 1);
    await tester.pumpAndSettle();
    expect(find.text('30 days'), findsOneWidget);
  });

  testWidgets('power-up owner supplies its own timeline', (tester) async {
    final clock = AnimationController(
      vsync: tester,
      duration: const Duration(milliseconds: 720),
    );
    final paint = Paint();
    final drawn = <int>{};
    await tester.pumpWidget(MaterialApp(
      home: Builder(builder: (context) {
        paint.color = context.status.success;
        return FxFlight(
          eventId: 'use:heart:1',
          animateInitial: true,
          timeline: clock,
          from: Offset.zero,
          to: const Offset(AppSpacing.xxl, AppSpacing.xxl),
          budget: const FxFlightBudget(tokens: 5, sparks: 12),
          renderer: (canvas, index, progress) {
            drawn.add(index);
            canvas.drawCircle(Offset.zero, AppSpacing.sm, paint);
          },
        );
      }),
    ));
    clock.forward();
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(drawn, {0, 1, 2, 3, 4});
    await tester.pumpAndSettle();
    clock.dispose();
  });

  testWidgets('flight between keyed widgets after layout', (tester) async {
    final controller = FxFlightController();
    final source = GlobalKey();
    final target = GlobalKey();
    var arrivals = 0;
    await tester.pumpWidget(MaterialApp(
      home: FxFlightStage(
        controller: controller,
        child: Row(
          children: [
            Icon(Icons.star, key: source),
            const Spacer(),
            Text('XP', key: target),
          ],
        ),
      ),
    ));
    final paint = Paint()..color = target.currentContext!.status.warning;
    controller.fly(
      eventId: 'purchase:42',
      from: source,
      to: target,
      renderer: (canvas, index, progress) =>
          canvas.drawCircle(Offset.zero, AppSpacing.xs, paint),
      onArrive: () => arrivals++,
    );
    await tester.pumpAndSettle();
    expect(arrivals, 1);
  });
}
