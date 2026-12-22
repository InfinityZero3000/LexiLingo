import 'dart:ui' show FrameTiming;

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/features/learning/presentation/widgets/learning_motion.dart';
import 'package:lottie/lottie.dart';

// Separate isolate: simulating slow frames sets an eight-second cooldown.
void main() {
  testWidgets('lite mode shows the answer icon instead of nothing', (
    tester,
  ) async {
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
    await tester.pumpWidget(
      const MaterialApp(
        home: Center(child: InlineCue(LearningCue.correct, size: 64)),
      ),
    );
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.byIcon(Icons.check_circle_rounded), findsOneWidget);
    expect(find.byType(LottieBuilder), findsNothing);
    await tester.pumpAndSettle();
    expect(find.byIcon(Icons.check_circle_rounded), findsNothing);
  });

  testWidgets('reduced motion still shows no cue', (tester) async {
    await tester.pumpWidget(
      const MaterialApp(
        home: MediaQuery(
          data: MediaQueryData(disableAnimations: true),
          child: Center(child: InlineCue(LearningCue.correct, size: 64)),
        ),
      ),
    );
    expect(find.byType(CueArt), findsNothing);
  });
}
