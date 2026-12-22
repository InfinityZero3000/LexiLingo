import 'dart:ui' show FrameTiming;

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/item_activation.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/power_up_activation.dart';
import 'package:lottie/lottie.dart';

// Isolate the global monitor's real-time lite window from other test suites.
void main() {
  testWidgets('slow mobile frames keep Skip Token full-screen and skippable', (
    tester,
  ) async {
    final fx = PowerUpEffects();
    await tester.pumpWidget(MaterialApp(home: fx.wrap(const Scaffold())));
    final slow = FrameTiming(
      vsyncStart: 0,
      buildStart: 0,
      buildFinish: 30000,
      rasterStart: 30000,
      rasterFinish: 31000,
      rasterFinishWallTime: 31000,
    );
    FxFrameMonitor.instance.record(
      List.filled(FxFrameMonitor.slowFrameLimit, slow),
      refreshRate: 60,
    );
    expect(FxPolicy.isLite, isTrue);
    fx.activate('skip_token', const {});
    await tester.pump();
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 750));
    final burst = find.byType(ItemActivation);
    expect(tester.widget<ItemActivation>(burst).type, 'skip_token');
    expect(tester.getSize(burst), tester.getSize(find.byType(Scaffold)));
    expect(find.byType(LottieBuilder), findsNothing);
    expect(
      find.descendant(of: burst, matching: find.byType(CustomPaint)),
      findsWidgets,
    );
    expect(fx.pausesCountdown, isTrue);
    await tester.tapAt(tester.getCenter(burst));
    await tester.pump();
    expect(burst, findsNothing);
    expect(fx.pausesCountdown, isFalse);
    expect(FxFrameMonitor.instance.activeEffects, 0);
    expect(tester.takeException(), isNull);
  });
}
