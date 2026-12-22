import 'dart:ui' show FrameTiming;

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/fx/engagement_cue.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lottie/lottie.dart';

// Separate isolate: simulating slow frames sets an eight-second cooldown.
void main() {
  testWidgets('lite mode keeps the icon and skips JSON artwork', (
    tester,
  ) async {
    final slow = FrameTiming(
      vsyncStart: 0,
      buildStart: 0,
      buildFinish: 24000,
      rasterStart: 24000,
      rasterFinish: 25000,
      rasterFinishWallTime: 25000,
    );
    FxFrameMonitor.instance.record(
      List.filled(FxFrameMonitor.slowFrameLimit, slow),
      refreshRate: 60,
    );
    expect(FxPolicy.isLite, isTrue);
    await tester.pumpWidget(
      MaterialApp(
        home: FxBurst(
          artBuilder: EngagementCue.daily.art,
          eventId: 1,
          animateInitial: true,
          child: Icon(Icons.check),
        ),
      ),
    );
    expect(find.byType(LottieBuilder), findsNothing);
    expect(find.byIcon(Icons.check), findsOneWidget);
    await tester.pumpAndSettle();
    expect(FxFrameMonitor.instance.activeEffects, 0);
  });
}
