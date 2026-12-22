import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/fx/motion_assets.dart';
import 'package:lexilingo_app/core/widgets/celebration_widget.dart';
import 'package:lexilingo_app/features/learning/presentation/widgets/learning_motion.dart';
import 'package:lottie/lottie.dart';

class _SlowBundle extends CachingAssetBundle {
  final bytes = Completer<ByteData>();
  @override
  Future<ByteData> load(String key) => bytes.future;
}

Widget _host(_SlowBundle bundle, Widget child) => DefaultAssetBundle(
  bundle: bundle,
  child: Directionality(textDirection: TextDirection.ltr, child: child),
);

void main() {
  testWidgets('first answer has feedback during fetch and after failure', (
    tester,
  ) async {
    final bundle = _SlowBundle();
    await tester.pumpWidget(
      _host(
        bundle,
        const CueArt(LearningCue.correct, AlwaysStoppedAnimation(.4), size: 60),
      ),
    );
    expect(find.byIcon(Icons.check_circle_rounded), findsOneWidget);
    bundle.bytes.completeError(StateError('offline'));
    await tester.pump();
    await tester.pump();
    expect(find.byIcon(Icons.check_circle_rounded), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('initial true starts burst and late failure cannot replay it', (
    tester,
  ) async {
    final bundle = _SlowBundle();
    var count = 0;
    Widget view() => _host(
      bundle,
      CelebrationOverlay(
        show: true,
        duration: const Duration(milliseconds: 1500),
        onComplete: () => count++,
        effectBuilder: (clock) => Lottie.asset(
          'animation/Confetti.json',
          controller: clock,
          repeat: false,
          frameBuilder: (_, child, loaded) =>
              loaded == null ? MotionPulse(clock, color: Colors.amber) : child,
          errorBuilder: (_, _, _) => MotionPulse(clock, color: Colors.amber),
        ),
        child: const SizedBox.expand(),
      ),
    );
    await tester.pumpWidget(view());
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.byType(MotionPulse), findsOneWidget);
    await tester.pumpWidget(view());
    await tester.pump(const Duration(milliseconds: 1250));
    expect(count, 1);
    expect(find.byType(MotionPulse), findsNothing);
    bundle.bytes.completeError(StateError('offline'));
    await tester.pump();
    await tester.pump();
    expect(count, 1);
    expect(tester.takeException(), isNull);
  });
}
