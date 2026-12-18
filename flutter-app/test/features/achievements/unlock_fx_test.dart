import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/features/achievements/domain/entities/unlocked_achievement.dart';
import 'package:lexilingo_app/features/achievements/presentation/widgets/achievement_unlock_overlay.dart';

void main() {
  for (final reduced in [false, true]) {
    testWidgets('unlock queue advances by tap and deadline, reduced=$reduced', (tester) async {
      tester.platformDispatcher.accessibilityFeaturesTestValue =
          FakeAccessibilityFeatures(disableAnimations: reduced);
      addTearDown(tester.platformDispatcher.clearAccessibilityFeaturesTestValue);
      await tester.pumpWidget(const MaterialApp(home: Scaffold()));
      var dismissed = 0;
      final done = AchievementUnlockOverlay.show(
        tester.element(find.byType(Scaffold)),
        achievements: [
          for (final id in ['reader', 'writer'])
            UnlockedAchievement(
              id: id,
              name: id,
              description: 'Finish a story',
              category: 'reading',
              rarity: 'common',
              xpReward: 15,
              gemsReward: 2,
            ),
        ],
        onDismiss: () => dismissed++,
      );
      await tester.pump();
      FxCelebrationStage stage() =>
          tester.widget<FxCelebrationStage>(find.byType(FxCelebrationStage));
      expect(stage().eventId, 'achv:reader');
      expect(stage().priority, FxMilestonePriority.achievement);
      expect(stage().intensity, FxIntensity.grand);
      expect(find.byType(FxCount), findsNWidgets(2));
      if (reduced) {
        expect(FxFrameMonitor.instance.activeEffects, 0);
      } else {
        await tester.pump(const Duration(seconds: 1));
      }
      expect(find.text('+15 XP'), findsOneWidget);
      await tester.tap(find.text('reader'));
      await tester.pump();
      expect(stage().eventId, 'achv:writer');
      await tester.pump(const Duration(milliseconds: 2900));
      expect(dismissed, 0);
      await tester.pumpAndSettle();
      await done;
      expect(dismissed, 1);
      expect(find.byType(AchievementUnlockOverlay), findsNothing);
      expect(FxFrameMonitor.instance.activeEffects, 0);
    });
  }
}
