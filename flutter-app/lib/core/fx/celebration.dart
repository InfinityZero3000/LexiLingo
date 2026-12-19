part of 'fx.dart';

enum FxIntensity { standard, grand }

class FxCelebrationStage extends StatelessWidget {
  const FxCelebrationStage({
    super.key,
    required this.hero,
    required this.body,
    required this.eventId,
    this.intensity = FxIntensity.standard,
    this.priority = FxMilestonePriority.session,
    this.animateInitial = false,
    this.timeline,
    this.heroBuilder,
    this.onComplete,
  });
  final Widget hero, body;

  /// Compose custom artwork with the stage's existing timeline and hero.
  final Widget Function(Animation<double> clock, Widget hero)? heroBuilder;
  final Object? eventId;
  final FxIntensity intensity;
  final FxMilestonePriority priority;
  final bool animateInitial;
  final Animation<double>? timeline;
  final VoidCallback? onComplete;

  @override
  Widget build(BuildContext context) => _Clock(
    eventId: eventId,
    animateInitial: animateInitial,
    timeline: timeline,
    duration: Duration(
      milliseconds: intensity == FxIntensity.grand ? 1450 : 1100,
    ),
    haptic: FxHaptic.reward,
    onComplete: onComplete,
    builder: (_, clock, _) {
      final active = clock == kAlwaysCompleteAnimation ? null : eventId;
      Animation<double> slice(double start, double end) =>
          clock.drive(CurveTween(curve: Interval(start, end)));
      final rise = slice(.22, .60);
      final foreground = FxBurst._stage(
        // Keep the center of an illustrated reward clear during takeoff.
        behind: heroBuilder != null,
        eventId: active,
        priority: priority,
        timeline: slice(.12, .95),
        child: FxPop._stage(
          eventId: active,
          timeline: slice(0, .32),
          strength: intensity == FxIntensity.grand ? .28 : .18,
          child: hero,
        ),
      );
      return Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          heroBuilder?.call(clock, foreground) ?? foreground,
          ListenableBuilder(
            listenable: rise,
            child: body,
            builder: (_, child) => Transform.translate(
              offset: Offset(
                0,
                AppSpacing.lg * (1 - Curves.easeOutCubic.transform(rise.value)),
              ),
              child: child,
            ),
          ),
        ],
      );
    },
  );
}
