import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/level_up_dialog.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/xp_progress_bar.dart';

void main() {
  testWidgets('XP fill only animates a change after mount', (tester) async {
    Widget bar(int xp) => MaterialApp(
      home: Scaffold(
        body: XPProgressBar(
          totalXp: xp,
          numericLevel: 1,
          progressPercent: xp.toDouble(),
          xpForNextLevel: 100,
          currentXpInLevel: xp,
          compact: true,
        ),
      ),
    );
    await tester.pumpWidget(bar(10));
    expect(tester.hasRunningAnimations, isFalse);
    await tester.pumpWidget(bar(40));
    expect(tester.widget<FxProgress>(find.byType(FxProgress)).value, .4);
    expect(tester.hasRunningAnimations, isTrue);
    await tester.pumpAndSettle();
    await tester.pumpWidget(bar(40));
    expect(tester.hasRunningAnimations, isFalse);
    expect(find.text('40/100 XP'), findsOneWidget);
  });

  for (final reduced in [false, true]) {
    testWidgets('level reward on first frame and disposal, reduced=$reduced', (
      tester,
    ) async {
      await tester.pumpWidget(
        MaterialApp(
          home: MediaQuery(
            data: MediaQueryData(
              size: tester.view.physicalSize / tester.view.devicePixelRatio,
              disableAnimations: reduced,
            ),
            child: const LevelUpDialog(newLevel: 7, xpAwarded: 45),
          ),
        ),
      );
      expect(find.byType(FxCelebrationStage), findsOneWidget);
      expect(tester.widget<FxCount>(find.byType(FxCount)).value, 45);
      expect(find.text('7'), findsOneWidget);
      expect(tester.hasRunningAnimations, !reduced);
      await tester.pumpWidget(const SizedBox.shrink());
      expect(FxFrameMonitor.instance.activeEffects, 0);
      expect(tester.hasRunningAnimations, isFalse);
    });
  }
}
