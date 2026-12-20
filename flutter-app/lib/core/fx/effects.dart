part of 'fx.dart';

class FxPop extends StatelessWidget {
  const FxPop({
    super.key,
    required this.child,
    required this.eventId,
    this.strength = .16,
    this.animateInitial = false,
    this.timeline
  }) : _composed = false;
  const FxPop.checkmark({
    super.key,
    required this.eventId,
    this.strength = .22,
    this.animateInitial = false,
    this.timeline
  }) : child = null,
       _composed = false;
  const FxPop._stage({
    required this.eventId,
    required this.timeline,
    required this.child,
    required this.strength
  }) : animateInitial = true,
       _composed = true;
  final bool _composed;
  final Widget? child;
  final Object? eventId;
  final double strength;
  final bool animateInitial;
  final Animation<double>? timeline;

  @override
  Widget build(BuildContext context) => _Clock(
    monitor: !_composed,
    eventId: eventId,
    animateInitial: animateInitial,
    timeline: timeline,
    duration: const Duration(milliseconds: 240),
    builder: (context, clock, _) => ScaleTransition(
      scale: clock.drive(
        TweenSequence<double>(
          [
            TweenSequenceItem(
              tween: Tween(begin: 1.0, end: 1 + strength).chain(CurveTween(curve: Curves.easeOutCubic)),
              weight: 55
            ),
            TweenSequenceItem(
              tween: Tween(begin: 1 + strength, end: 1.0).chain(CurveTween(curve: Curves.easeInOut)),
              weight: 45
            ),
          ]
        )
      ),
      child: child ?? Icon(Icons.check_rounded, color: context.status.success)
    )
  );
}

class FxNudge extends StatelessWidget {
  const FxNudge({
    super.key,
    required this.child,
    required this.eventId,
    this.animateInitial = false,
    this.timeline
  });
  final Widget child;
  final Object? eventId;
  final bool animateInitial;
  final Animation<double>? timeline;

  @override
  Widget build(BuildContext context) => _Clock(
    eventId: eventId,
    animateInitial: animateInitial,
    timeline: timeline,
    duration: const Duration(milliseconds: 210),
    haptic: FxHaptic.wrongAnswer,
    builder: (_, clock, _) => ListenableBuilder(
      listenable: clock,
      child: child,
      builder: (_, child) {
        final t = clock.value;
        return Transform.translate(
          offset: Offset(AppSpacing.sm * math.sin(4 * math.pi * t) * (1 - t), 0),
          child: child
        );
      }
    )
  );
}

class FxPulse extends StatelessWidget {
  const FxPulse({
    super.key,
    required this.child,
    required this.eventId,
    this.tone = FxTone.primary,
    this.animateInitial = false,
    this.timeline
  });
  final Widget child;
  final Object? eventId;
  final FxTone tone;
  final bool animateInitial;
  final Animation<double>? timeline;

  @override
  Widget build(BuildContext context) => _Clock(
    eventId: eventId,
    animateInitial: animateInitial,
    timeline: timeline,
    duration: const Duration(milliseconds: 480),
    builder: (context, clock, _) => CustomPaint(painter: _Ring(clock, tone.resolve(context)), child: child)
  );
}

class _Ring extends CustomPainter {
  _Ring(this.clock, this.color) : super(repaint: clock);
  final Animation<double> clock;
  final Color color;
  final _paint = Paint()
    ..style = PaintingStyle.stroke
    ..strokeWidth = AppBorderWidth.regular;

  @override
  void paint(Canvas canvas, Size size) {
    final t = clock.value;
    if (t <= 0 || t >= 1) return;
    canvas.drawCircle(
      size.center(Offset.zero),
      size.shortestSide / 2 + AppSpacing.lg * Curves.easeOutCubic.transform(t),
      _paint..color = color
    );
  }

  @override
  bool shouldRepaint(_Ring old) =>
      clock != old.clock ||
      color != old.color;
}

class FxBurst extends StatelessWidget {
  const FxBurst({
    super.key,
    required this.child,
    required this.eventId,
    this.kind = FxKind.reward,
    this.tone = FxTone.warning,
    this.animateInitial = false,
    this.timeline,
    this.duration,
    this.artBuilder,
    this.priority = FxMilestonePriority.session
  }) : _composed = false, _behind = false;
  const FxBurst._stage({
    required this.child,
    required this.eventId,
    required this.priority,
    required this.timeline,
    required bool behind,
    this.artBuilder,
  }) : duration = null,
       _behind = behind,
       kind = FxKind.milestone,
       tone = FxTone.warning,
       animateInitial = true,
       _composed = true;
  final Widget child;
  final Duration? duration;
  final Widget Function(Animation<double>, Widget)? artBuilder;
  final Object? eventId;
  final FxKind kind;
  final FxTone tone;
  final bool animateInitial, _composed, _behind;
  final Animation<double>? timeline;
  final FxMilestonePriority priority;

  @override
  Widget build(BuildContext context) => _Clock(
    eventId: eventId,
    animateInitial: animateInitial,
    timeline: timeline,
    duration: (!FxPolicy.isLite ? duration : null) ?? Duration(
      milliseconds: switch (kind) {
        FxKind.micro => 420,
        FxKind.reward => 720,
        FxKind.milestone => 1100,
      }
    ),
    priority: kind == FxKind.milestone ? priority : null,
    monitor: !_composed,
    haptic: kind == FxKind.micro ? null : FxHaptic.reward,
    builder: (context, clock, lease) {
      final fan = clock == kAlwaysCompleteAnimation ? null : _Fan(
        clock,
        lease,
        _seed(eventId!),
        tone.resolve(context),
        kind,
        (FxPolicy.particleCap(kind) * FxPolicy.density(context)).round()
      );
      Widget foreground = child;
      if (fan != null && artBuilder != null && !FxPolicy.isLite) {
        final art = artBuilder!(clock, child);
        // The burst owns the milestone lease. Recheck it on the next frame
        // if another stage (e.g. a streak) supersedes this one during build.
        foreground = lease == null ? art : AnimatedBuilder(
          animation: clock,
          child: art,
          builder: (_, animated) => lease.isActive ? animated! : child,
        );
      }
      return CustomPaint(
        painter: _behind ? fan : null,
        foregroundPainter: _behind ? null : fan,
        child: foreground,
      );
    }
  );
}

class _Fan extends CustomPainter {
  _Fan(
    this.clock,
    this.lease,
    this.seed,
    this.color,
    this.kind,
    this.count
  ) : super(repaint: Listenable.merge([clock, lease]));
  final Animation<double> clock;
  final FxMilestoneLease? lease;
  final int seed, count;
  final FxKind kind;
  final Color color;
  final _paint = Paint()..strokeJoin = StrokeJoin.round;
  static final _star = Path()..addPolygon(
    List.generate(
      10,
      (i) => Offset.fromDirection((i / 5 - .5) * math.pi, i.isEven ? 1 : .56)
    ),
    true
  );
  late final _particles = _layout();
  List<(Offset, double)> _layout() {
    final random = math.Random(seed);
    return List.generate(
      count,
      (i) {
        final angle = math.pi * (-.5 + 1.16 * ((i + random.nextDouble()) / count - .5));
        return (
          Offset.fromDirection(angle, .68 + random.nextDouble() * .32),
          random.nextDouble() * math.pi
        );
      }
    );
  }

  @override
  void paint(Canvas canvas, Size size) {
    final t = clock.value;
    if (t <= 0 || t >= 1 || lease?.isActive == false) return;
    final reach = size.shortestSide / 2 + switch (kind) {
        FxKind.micro => AppSpacing.xl,
        FxKind.reward => AppSpacing.xxl * 2,
        FxKind.milestone => AppSpacing.xxl * 3,
      };
    final center = size.center(Offset.zero) + Offset(0, t * t * reach * .42);
    final distance = reach * Curves.easeOutCubic.transform(t);
    final radius = AppSpacing.sm * math.min(1.0, (1 - t) * 3);
    _paint.color = color;
    for (var i = 0; i < count; i++) {
      final (direction, spin) = _particles[i];
      final point = center + direction * distance;
      if (i.isOdd) {
        canvas.drawCircle(point, radius * .4, _paint);
      } else {
        canvas.save();
        canvas.translate(point.dx, point.dy);
        canvas.rotate(spin + t * math.pi);
        canvas.scale(radius);
        canvas.drawPath(_star, _paint);
        canvas.restore();
      }
    }
  }

  @override
  bool shouldRepaint(_Fan old) =>
      clock != old.clock ||
      lease != old.lease ||
      seed != old.seed ||
      color != old.color ||
      kind != old.kind ||
      count != old.count;
}
