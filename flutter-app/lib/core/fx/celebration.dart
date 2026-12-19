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
    this.duration,
    this.heroBuilder,
    this.artBuilder,
    this.onComplete,
  });
  final Widget hero, body;
  final Duration? duration;

  /// Wraps the burst and hero, so artwork can sit behind and around them.
  final Widget Function(Animation<double> clock, Widget foreground)?
  heroBuilder;

  /// Replaces the hero inside the pop while the burst is live.
  final Widget Function(Animation<double> clock, Widget hero)? artBuilder;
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
    duration:
        duration ??
        Duration(milliseconds: intensity == FxIntensity.grand ? 1450 : 1100),
    haptic: FxHaptic.reward,
    onComplete: onComplete,
    builder: (_, clock, lease) {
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
          child: active == null || artBuilder == null
              ? hero
              : lease == null
              ? artBuilder!(clock, hero)
              : ListenableBuilder(
                  listenable: lease,
                  builder: (_, _) =>
                      lease.isActive ? artBuilder!(clock, hero) : hero,
                ),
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
