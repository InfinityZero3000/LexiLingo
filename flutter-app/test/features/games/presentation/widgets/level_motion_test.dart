import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/level_up_dialog.dart';

void main() {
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
