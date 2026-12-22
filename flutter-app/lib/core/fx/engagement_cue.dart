import 'package:flutter/material.dart';
import 'package:lottie/lottie.dart';

import 'fx.dart';
import 'motion_assets.dart';

/// One-shot art driven by an existing burst or completion stage. The static
/// control owns semantics and is also the placeholder for a failed asset.
enum EngagementCue {
  saved('word-saved', 600, 20, 36),
  mastered('word-mastered', 700, 20, 36),
  deck('deck-complete', 1600, 96),
  daily('daily-goal-complete', 1600, 42),
  cleared('mistakes-cleared', 1200, 46);

  const EngagementCue(this.name, this.ms, this.size, [double? art])
    : artSize = art ?? size;
  final String name;
  final int ms;
  final double size;

  /// Art may paint past [size] so a 20 px icon slot still shows legible art
  /// without shifting the row it sits in.
  final double artSize;
  String get path => 'animation/$name.json';
  Duration get duration => Duration(milliseconds: ms);

  void warm(BuildContext context) => MotionAssets.warm(context, [path]);

  Widget art(Animation<double> clock, Widget fallback) => Builder(
    builder: (context) {
      if (FxPolicy.isLite ||
          FxPolicy.reduced(context) ||
          clock == kAlwaysCompleteAnimation) {
        return fallback;
      }
      return SizedBox.square(
        dimension: size,
        child: OverflowBox(
          minWidth: artSize,
          maxWidth: artSize,
          minHeight: artSize,
          maxHeight: artSize,
          child: SizedBox.square(
            dimension: artSize,
            child: IgnorePointer(
              child: RepaintBoundary(
                child: Lottie.asset(
                  path,
                  key: ValueKey(this),
                  controller: clock,
                  repeat: false,
                  frameBuilder: (_, child, loaded) => loaded == null
                      ? fallback
                      : ExcludeSemantics(child: child),
                  errorBuilder: (_, _, _) => fallback,
                ),
              ),
            ),
          ),
        ),
      );
    },
  );
}
