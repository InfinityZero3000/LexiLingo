import 'package:lexilingo_app/core/fx/motion_assets.dart';
import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lottie/lottie.dart';

enum RewardMoment { rank, badge, demotion }

/// A single, finite reveal. The backdrop follows the medal, even in a short
/// landscape viewport or when large text pushes the content into a scroller.
class RewardCelebration extends StatelessWidget {
  static String _path(RewardMoment moment) => moment == RewardMoment.rank
      ? 'animation/rank-rise.json'
      : 'animation/badge-unlock.json';

  static void warm(BuildContext context, RewardMoment moment) {
    if (moment != RewardMoment.demotion) {
      MotionAssets.warm(context, [_path(moment)]);
    }
  }

  const RewardCelebration({
    super.key,
    required this.moment,
    required this.eventId,
    required this.accent,
    required this.heading,
    required this.emblem,
    required this.details,
    required this.action,
    required this.onContinue,
  });

  final RewardMoment moment;
  final String eventId;
  final Color accent;
  final String heading, action;
  final Widget Function(double size) emblem;
  final Widget details;
  final VoidCallback onContinue;

  @override
  Widget build(BuildContext context) {
    final isBadge = moment == RewardMoment.badge;
    final muted = moment == RewardMoment.demotion;
    final highlight = Color.lerp(accent, Colors.white, .36)!;
    // A fixed night sky in both themes: the medal art is lit for a dark ground.
    const ink = Color(0xff0c1230);
    final sky = Color.lerp(ink, accent, muted ? .06 : .11)!;
    final theme = Theme.of(context).textTheme;
    return Material(
      color: ink,
      child: DecoratedBox(
        decoration: BoxDecoration(
          gradient: LinearGradient(
            begin: Alignment.topCenter,
            end: Alignment.bottomCenter,
            colors: [ink, sky, const Color(0xff080e25)],
            stops: const [0, .38, 1],
          ),
        ),
        child: CustomPaint(
          painter: muted ? null : const _SkyPainter(),
          child: SafeArea(
            child: LayoutBuilder(
              builder: (context, box) {
                final compact = box.maxHeight < 680;
                final side = math.min(
                  box.maxWidth * .43,
                  compact ? 132.0 : 186.0,
                );
                final gap = compact ? 14.0 : 24.0;
                return SingleChildScrollView(
                  child: ConstrainedBox(
                    constraints: BoxConstraints(minHeight: box.maxHeight),
                    child: Center(
                      child: Container(
                        constraints: const BoxConstraints(maxWidth: 460),
                        padding: EdgeInsets.symmetric(
                          horizontal: 24,
                          vertical: gap,
                        ),
                        child: Column(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            if (!muted) _Crest(color: highlight),
                            const SizedBox(height: 12),
                            Semantics(
                              header: true,
                              child: Text(
                                heading,
                                textAlign: TextAlign.center,
                                style: theme.headlineMedium?.copyWith(
                                  color: Colors.white,
                                  fontWeight: FontWeight.w900,
                                  fontSize: isBadge ? 26 : 36,
                                  height: 1.15,
                                ),
                              ),
                            ),
                            SizedBox(height: gap + side * .27),
                            FxCelebrationStage(
                              eventId: muted ? null : eventId,
                              animateInitial: !muted,
                              intensity: FxIntensity.grand,
                              priority: FxMilestonePriority.achievement,
                              heroBuilder: (clock, hero) => _MedalLight(
                                hero: hero,
                                side: side,
                                accent: accent,
                                moment: moment,
                                clock: clock,
                              ),
                              hero: ExcludeSemantics(child: emblem(side)),
                              body: Column(
                                mainAxisSize: MainAxisSize.min,
                                children: [
                                  SizedBox(height: gap + side * .24),
                                  details,
                                  SizedBox(height: gap * 1.55),
                                  Container(
                                    width: double.infinity,
                                    decoration: BoxDecoration(
                                      borderRadius: BorderRadius.circular(18),
                                      boxShadow: [
                                        BoxShadow(
                                          color: Color.lerp(accent, ink, .38)!,
                                          offset: const Offset(0, 5),
                                        ),
                                      ],
                                    ),
                                    child: FilledButton(
                                      style: FilledButton.styleFrom(
                                        foregroundColor: ink,
                                        backgroundColor: highlight,
                                        shape: RoundedRectangleBorder(
                                          borderRadius: BorderRadius.circular(
                                            18,
                                          ),
                                        ),
                                        minimumSize: const Size(48, 56),
                                        padding: const EdgeInsets.symmetric(
                                          horizontal: 16,
                                          vertical: 15,
                                        ),
                                        textStyle: theme.titleMedium?.copyWith(
                                          fontWeight: FontWeight.w800,
                                        ),
                                      ),
                                      onPressed: onContinue,
                                      child: Text(
                                        action,
                                        textAlign: TextAlign.center,
                                      ),
                                    ),
                                  ),
                                  const SizedBox(height: 6),
                                ],
                              ),
                            ),
                          ],
                        ),
                      ),
                    ),
                  ),
                );
              },
            ),
          ),
        ),
      ),
    );
  }
}

class _SkyPainter extends CustomPainter {
  const _SkyPainter();

  @override
  void paint(Canvas canvas, Size size) {
    final paint = Paint();
    final random = math.Random(45);
    for (var i = 0; i < 80; i++) {
      final x = random.nextDouble();
      final y = random.nextDouble();
      if (x > .1 && x < .9 && y > .11 && y < .89) continue;
      paint.color = Colors.white.withValues(
        alpha: .15 + random.nextDouble() * .36,
      );
      canvas.drawCircle(
        Offset(size.width * x, size.height * y),
        .45 + random.nextDouble(),
        paint,
      );
    }
  }

  @override
  bool shouldRepaint(_SkyPainter oldDelegate) => false;
}

class _Crest extends StatelessWidget {
  const _Crest({required this.color});
  final Color color;

  @override
  Widget build(BuildContext context) {
    return ExcludeSemantics(
      child: Row(
        mainAxisAlignment: MainAxisAlignment.center,
        children: [
          for (final size in [14.0, 24.0, 14.0])
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: 4),
              child: Icon(Icons.star_rounded, size: size, color: color),
            ),
        ],
      ),
    );
  }
}

class _MedalLight extends StatelessWidget {
  const _MedalLight({
    required this.side,
    required this.accent,
    required this.moment,
    required this.clock,
    required this.hero,
  });
  final double side;
  final Color accent;
  final RewardMoment moment;
  final Animation<double> clock;
  final Widget hero;

  @override
  Widget build(BuildContext context) {
    final extent = side * 3.2;
    final burst =
        moment != RewardMoment.demotion &&
        clock != kAlwaysCompleteAnimation &&
        !FxPolicy.isLite &&
        !FxPolicy.reduced(context);
    // Keep the image subtree mounted when the burst retires, so a network
    // badge never reloads or replays its shine at the end of the reveal.
    final enter = burst
        ? clock.drive(
            CurveTween(
              curve: const Interval(0, .21, curve: Curves.easeOutCubic),
            ),
          )
        : kAlwaysCompleteAnimation;
    return Stack(
      clipBehavior: Clip.none,
      alignment: Alignment.center,
      children: [
        Positioned.fill(
          child: ExcludeSemantics(
            child: IgnorePointer(
              child: OverflowBox(
                minWidth: extent,
                maxWidth: extent,
                minHeight: extent,
                maxHeight: extent,
                child: Stack(
                  fit: StackFit.expand,
                  children: [
                    RepaintBoundary(
                      child: CustomPaint(painter: _HaloPainter(accent, moment)),
                    ),
                    if (burst)
                      RepaintBoundary(
                        child: Lottie.asset(
                          RewardCelebration._path(moment),
                          controller: clock,
                          repeat: false,
                          fit: BoxFit.contain,
                          frameBuilder: (_, child, loaded) => loaded == null
                              ? MotionPulse(clock, color: accent)
                              : child,
                          errorBuilder: (_, _, _) =>
                              MotionPulse(clock, color: accent),
                        ),
                      ),
                  ],
                ),
              ),
            ),
          ),
        ),
        ScaleTransition(
          scale: Tween<double>(begin: .38, end: 1).animate(enter),
          child: moment == RewardMoment.rank
              ? SlideTransition(
                  position: Tween<Offset>(
                    begin: const Offset(0, .55),
                    end: Offset.zero,
                  ).animate(enter),
                  child: hero,
                )
              : RotationTransition(
                  turns: Tween<double>(begin: -.14, end: 0).animate(enter),
                  child: hero,
                ),
        ),
      ],
    );
  }
}

/// Still artwork is also the final frame and the reduced-motion treatment.
class _HaloPainter extends CustomPainter {
  const _HaloPainter(this.accent, this.moment);
  final Color accent;
  final RewardMoment moment;

  @override
  void paint(Canvas canvas, Size size) {
    final scale = size.shortestSide / 640;
    canvas.save();
    canvas.translate(size.width / 2, size.height / 2);
    canvas.scale(scale);
    const bounds = Rect.fromLTRB(-320, -320, 320, 320);
    final light = Color.lerp(accent, Colors.white, .55)!;
    final p = Paint()
      ..shader = RadialGradient(
        colors: [
          accent.withValues(alpha: .57),
          accent.withValues(alpha: .14),
          accent.withValues(alpha: 0),
        ],
        stops: const [0, .34, .92],
      ).createShader(bounds);
    canvas.drawCircle(Offset.zero, 320, p);
    if (moment == RewardMoment.demotion) {
      canvas.restore();
      return;
    }
    p.shader = RadialGradient(
      colors: [light.withValues(alpha: .16), light.withValues(alpha: 0)],
      stops: const [.28, .77],
    ).createShader(bounds);
    final ray = Path()
      ..moveTo(-4, -94)
      ..lineTo(-20, -310)
      ..lineTo(20, -310)
      ..lineTo(4, -94)
      ..close();
    for (var i = 0; i < 24; i++) {
      canvas.drawPath(ray, p);
      canvas.rotate(math.pi / 12);
    }
    p
      ..shader = null
      ..color = light.withValues(alpha: .11);
    canvas.drawCircle(Offset.zero, 114, p);
    p
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1.6
      ..color = light.withValues(alpha: .48);
    canvas.drawCircle(Offset.zero, 114, p);
    p
      ..strokeWidth = 3
      ..strokeCap = StrokeCap.round;
    for (var i = 0; i < 4; i++) {
      canvas.drawArc(
        const Rect.fromLTRB(-124, -124, 124, 124),
        .15,
        1.1,
        false,
        p,
      );
      canvas.rotate(math.pi / 2);
    }
    p.style = PaintingStyle.fill;
    for (final (x, y, r) in const [
      (-153.0, -58.0, 11.0),
      (152.0, 49.0, 12.0),
      (-122.0, 92.0, 7.0),
      (121.0, -102.0, 8.0),
      (182.0, -30.0, 5.0),
      (-193.0, 27.0, 5.0),
      (-87.0, -112.0, 4.0),
      (73.0, 120.0, 4.0),
    ]) {
      p.color = r > 8 ? Colors.white : light;
      canvas.drawPath(
        Path()
          ..moveTo(x, y - r * 1.3)
          ..lineTo(x + r * .27, y - r * .25)
          ..lineTo(x + r, y)
          ..lineTo(x + r * .27, y + r * .25)
          ..lineTo(x, y + r * 1.3)
          ..lineTo(x - r * .27, y + r * .25)
          ..lineTo(x - r, y)
          ..lineTo(x - r * .27, y - r * .25)
          ..close(),
        p,
      );
    }
    canvas.restore();
  }

  @override
  bool shouldRepaint(_HaloPainter old) =>
      old.accent != accent || old.moment != moment;
}
