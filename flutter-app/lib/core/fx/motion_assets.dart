import 'dart:async';

import 'package:flutter/material.dart';
import 'package:lottie/lottie.dart';

import 'fx.dart';

abstract final class MotionAssets {
  // AssetLottie shares completed and in-flight loads with Lottie.asset.
  static void warm(BuildContext context, Iterable<String> paths) {
    final queue = paths.toSet().iterator;
    Future<void> worker() async {
      while (context.mounted &&
          !FxPolicy.isLite &&
          !FxPolicy.reduced(context) &&
          queue.moveNext()) {
        try {
          await AssetLottie(queue.current).load(context: context);
        } catch (_) {
          // Rendering has a native fallback and can retry on demand.
        }
      }
    }

    unawaited(worker());
    unawaited(worker());
  }
}

/// No separate ticker or deadline while waiting for decorative JSON.
class MotionPulse extends StatelessWidget {
  const MotionPulse(
    this.clock, {
    super.key,
    required this.color,
    this.icon = Icons.auto_awesome_rounded,
  });
  final Animation<double> clock;
  final Color color;
  final IconData icon;

  @override
  Widget build(BuildContext context) => AnimatedBuilder(
    animation: clock,
    builder: (_, child) {
      final t = clock.value;
      if (t <= 0 || t >= 1) return const SizedBox.shrink();
      return Opacity(
        opacity: (4 * (1 - t)).clamp(0.0, 1.0),
        child: Transform.scale(scale: .25 + .65 * t, child: child),
      );
    },
    child: FittedBox(child: Icon(icon, color: color)),
  );
}
