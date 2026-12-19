import 'package:flutter/widgets.dart';
import 'package:lexilingo_app/core/fx/fx.dart';

/// One timeline for all indicators representing the same fraction.
class LearningProgressMotion extends StatelessWidget {
  const LearningProgressMotion({
    super.key,
    required this.scopeId,
    required this.value,
    required this.builder,
  });

  // Never announce completion from rounding a partial percentage.
  static String percentLabel(double percent) => !percent.isFinite
      ? '0'
      : percent >= 100
      ? '100'
      : percent.round().clamp(0, 99).toString();

  final Object scopeId;
  final double value;
  final Widget Function(BuildContext, double) builder;

  @override
  Widget build(BuildContext context) {
    final fraction = value.isFinite ? value.clamp(0.0, 1.0) : 0.0;
    return FxProgress(
      key: ValueKey(scopeId),
      eventId: fraction,
      value: fraction,
      builder: builder,
    );
  }
}
