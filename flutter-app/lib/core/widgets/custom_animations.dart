import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';

import '../fx/fx.dart';
import '../theme/app_tokens.dart';

abstract class _OneShot<T extends StatefulWidget> extends State<T>
    with TickerProviderStateMixin {
  AnimationController? _clock;
  bool _started = false;
  bool _finished = false;
  Duration get duration;
  bool get enabled => true;
  VoidCallback? get onComplete => null;
  Animation<double> get progress => _clock ?? kAlwaysCompleteAnimation;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _sync();
  }

  @override
  void didUpdateWidget(T oldWidget) {
    super.didUpdateWidget(oldWidget);
    _sync();
  }

  void _sync() {
    final reduced = FxPolicy.reduced(context);
    final visible = TickerMode.of(context);
    if (!enabled) {
      _clock?.dispose();
      _clock = null;
      _started = _finished = false;
    } else if (reduced || duration <= Duration.zero) {
      _clock?.dispose();
      _clock = null;
      _started = true;
      _finish();
    } else if (!_started && visible) {
      _started = true;
      _clock = AnimationController(vsync: this, duration: duration);
      _clock!.forward().then((_) => _finish());
    }
  }

  void _finish() {
    if (_finished || !mounted) return;
    _finished = true;
    if (onComplete != null) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) onComplete?.call();
      });
      WidgetsBinding.instance.ensureVisualUpdate();
    }
  }

  @override
  void dispose() {
    _clock?.dispose();
    super.dispose();
  }
}

/// Animated pulse effect around a widget
class PulseAnimation extends StatefulWidget {
  final Widget child;
  final Color color;
  final double maxRadius;
  final Duration duration;
  final bool enabled;

  const PulseAnimation({
    super.key,
    required this.child,
    this.color = AppColors.primary,
    this.maxRadius = AppSpacing.xxl - AppBorderWidth.regular,
    this.duration = const Duration(milliseconds: 1500),
    this.enabled = true,
  });

  @override
  State<PulseAnimation> createState() => _PulseAnimationState();
}

class _PulseAnimationState extends _OneShot<PulseAnimation> {
  @override
  Duration get duration => widget.duration;

  @override
  bool get enabled => widget.enabled;

  @override
  Widget build(BuildContext context) => CustomPaint(
    painter: _PulsePainter(
      progress: progress,
      color: widget.color,
      maxRadius: widget.maxRadius,
    ),
    child: widget.child,
  );
}

class _PulsePainter extends CustomPainter {
  final Animation<double> progress;
  final Color color;
  final double maxRadius;

  _PulsePainter({
    required this.progress,
    required this.color,
    required this.maxRadius,
  }) : super(repaint: progress);

  @override
  void paint(Canvas canvas, Size size) {
    final progress = this.progress.value;
    if (progress >= 1) return;
    final center = Offset(size.width / 2, size.height / 2);
    final baseRadius = math.min(size.width, size.height) / 2;

    // Draw multiple expanding rings
    final paint = Paint();
    for (int i = 0; i < 3; i++) {
      final ringProgress = (progress + i * 0.33) % 1.0;
      final radius = baseRadius + (maxRadius * ringProgress);
      final opacity = (1.0 - ringProgress) * 0.5;

      paint
        ..color = color.withValues(alpha: opacity)
        ..style = PaintingStyle.stroke
        ..strokeWidth = AppBorderWidth.regular * (1.0 - ringProgress);

      canvas.drawCircle(center, radius, paint);
    }
  }

  @override
  bool shouldRepaint(_PulsePainter oldDelegate) =>
      oldDelegate.progress != progress ||
      oldDelegate.color != color ||
      oldDelegate.maxRadius != maxRadius;
}

// ============================================================================
// SHIMMER EFFECT - For loading states
// ============================================================================

/// Lightweight shimmer effect without external packages
class ShimmerEffect extends StatefulWidget {
  final Widget child;
  final Color baseColor;
  final Color highlightColor;
  final Duration duration;

  const ShimmerEffect({
    super.key,
    required this.child,
    this.baseColor = AppColors.grey300,
    this.highlightColor = AppColors.grey100,
    this.duration = const Duration(milliseconds: 1500),
  });

  @override
  State<ShimmerEffect> createState() => _ShimmerEffectState();
}

class _ShimmerEffectState extends _OneShot<ShimmerEffect> {
  @override
  Duration get duration => widget.duration;

  @override
  Widget build(BuildContext context) => CustomPaint(
    foregroundPainter: _ShimmerPainter(
      progress,
      widget.baseColor,
      widget.highlightColor,
    ),
    child: widget.child,
  );
}

class _ShimmerPainter extends CustomPainter {
  final Animation<double> clock;
  final Color base, highlight;
  _ShimmerPainter(this.clock, this.base, this.highlight) : super(repaint: clock);

  @override
  void paint(Canvas canvas, Size size) {
    if (clock.value >= 1 || size.isEmpty) return;
    final center = clock.value * 1.6 - .3;
    final bounds = Offset.zero & size;
    final gradient = LinearGradient(
      begin: Alignment.topLeft,
      end: Alignment.bottomRight,
      colors: [
        base.withValues(alpha: 0),
        highlight.withValues(alpha: .45),
        base.withValues(alpha: 0),
      ],
      stops: [
        (center - .3).clamp(0.0, 1.0),
        center.clamp(0.0, 1.0),
        (center + .3).clamp(0.0, 1.0),
      ],
    );
    canvas.drawRect(bounds, Paint()..shader = gradient.createShader(bounds));
  }

  @override
  bool shouldRepaint(_ShimmerPainter oldDelegate) =>
      clock != oldDelegate.clock ||
      base != oldDelegate.base ||
      highlight != oldDelegate.highlight;
}

// ============================================================================
// WAVE ANIMATION - For backgrounds, decorations
// ============================================================================

/// Animated wave background
class WaveAnimation extends StatefulWidget {
  final Color color;
  final double height;
  final int waveCount;
  final Duration duration;

  const WaveAnimation({
    super.key,
    this.color = AppColors.primary,
    this.height = AppSpacing.xxl * 3 + AppSpacing.xs,
    this.waveCount = 3,
    this.duration = const Duration(seconds: 3),
  });

  @override
  State<WaveAnimation> createState() => _WaveAnimationState();
}

class _WaveAnimationState extends _OneShot<WaveAnimation> {
  @override
  Duration get duration => widget.duration;

  @override
  Widget build(BuildContext context) => CustomPaint(
    painter: _WavePainter(
      progress: progress,
      color: widget.color,
      waveCount: widget.waveCount,
    ),
    size: Size(double.infinity, widget.height),
  );
}

class _WavePainter extends CustomPainter {
  final Animation<double> progress;
  final Color color;
  final int waveCount;

  _WavePainter({
    required this.progress,
    required this.color,
    required this.waveCount,
  }) : super(repaint: progress);

  @override
  void paint(Canvas canvas, Size size) {
    final progress = this.progress.value;
    final paint = Paint();
    for (int i = 0; i < waveCount; i++) {
      final opacity = 0.3 - (i * 0.08);
      final amplitude = size.height * (0.3 - i * 0.05);
      final phaseShift = progress * 2 * math.pi + (i * math.pi / 3);

      paint
        ..color = color.withValues(alpha: opacity.clamp(0.1, 0.3))
        ..style = PaintingStyle.fill;

      final path = Path();
      path.moveTo(0, size.height);

      for (double x = 0; x <= size.width; x++) {
        final y =
            size.height * 0.5 +
            amplitude * math.sin((x / size.width * 2 * math.pi) + phaseShift);
        path.lineTo(x, y);
      }

      path.lineTo(size.width, size.height);
      path.close();

      canvas.drawPath(path, paint);
    }
  }

  @override
  bool shouldRepaint(_WavePainter oldDelegate) =>
      oldDelegate.progress != progress ||
      oldDelegate.color != color ||
      oldDelegate.waveCount != waveCount;
}

// ============================================================================
// FLOATING PARTICLES - For decorative backgrounds
// ============================================================================

/// Floating particles animation
class FloatingParticles extends StatefulWidget {
  final int particleCount;
  final Color color;
  final double maxSize;

  const FloatingParticles({
    super.key,
    this.particleCount = 20,
    this.color = AppColors.surfaceLight,
    this.maxSize = AppSpacing.sm,
  });

  @override
  State<FloatingParticles> createState() => _FloatingParticlesState();
}

class _FloatingParticlesState extends _OneShot<FloatingParticles> {
  @override
  Duration get duration => const Duration(seconds: 10);

  double? _maxSize;
  List<_Particle> _particles = const [];

  @override
  Widget build(BuildContext context) {
    final cap = FxPolicy.particleCap(
      FxKind.milestone,
      reduced: FxPolicy.reduced(context),
    );
    final count = widget.particleCount.clamp(0, cap);
    if (count != _particles.length || widget.maxSize != _maxSize) {
      _maxSize = widget.maxSize;
      final random = math.Random(0);
      _particles = List.generate(
        count,
        (_) => _Particle.random(random, widget.maxSize),
      );
    }
    return CustomPaint(
      painter: count == 0
          ? null
          : _ParticlesPainter(
              particles: _particles,
              progress: progress,
              color: widget.color,
            ),
      size: Size.infinite,
    );
  }
}

class _Particle {
  final double x;
  final double y;
  final double size;
  final double speed;
  final double opacity;

  _Particle({
    required this.x,
    required this.y,
    required this.size,
    required this.speed,
    required this.opacity,
  });

  factory _Particle.random(math.Random random, double maxSize) {
    return _Particle(
      x: random.nextDouble(),
      y: random.nextDouble(),
      size: random.nextDouble() * maxSize + AppBorderWidth.regular,
      speed: random.nextDouble() * 0.5 + 0.2,
      opacity: random.nextDouble() * 0.5 + 0.2,
    );
  }
}

class _ParticlesPainter extends CustomPainter {
  final List<_Particle> particles;
  final Animation<double> progress;
  final Color color;

  _ParticlesPainter({
    required this.particles,
    required this.progress,
    required this.color,
  }) : super(repaint: progress);

  @override
  void paint(Canvas canvas, Size size) {
    final progress = this.progress.value;
    final paint = Paint();
    for (final particle in particles) {
      final x = particle.x * size.width;
      final y = ((particle.y + progress * particle.speed) % 1.0) * size.height;

      paint
        ..color = color.withValues(alpha: particle.opacity)
        ..style = PaintingStyle.fill;

      canvas.drawCircle(Offset(x, y), particle.size, paint);
    }
  }

  @override
  bool shouldRepaint(_ParticlesPainter oldDelegate) =>
      oldDelegate.progress != progress ||
      oldDelegate.color != color ||
      oldDelegate.particles != particles;
}

// ============================================================================
// PROGRESS RING - For circular progress indicators
// ============================================================================

/// Animated circular progress indicator
class AnimatedProgressRing extends StatefulWidget {
  final double progress;
  final double size;
  final double strokeWidth;
  final Color progressColor;
  final Color backgroundColor;
  final Widget? child;
  final Duration duration;

  const AnimatedProgressRing({
    super.key,
    required this.progress,
    this.size = AppSpacing.xxl * 3 + AppSpacing.xs,
    this.strokeWidth = AppSpacing.sm,
    this.progressColor = AppColors.primary,
    this.backgroundColor = AppColors.grey300,
    this.child,
    this.duration = const Duration(milliseconds: 800),
  });

  @override
  State<AnimatedProgressRing> createState() => _AnimatedProgressRingState();
}

class _AnimatedProgressRingState extends State<AnimatedProgressRing>
    with TickerProviderStateMixin {
  AnimationController? _clock;
  Animation<double>? _value;
  double? _target;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _sync();
  }

  @override
  void didUpdateWidget(AnimatedProgressRing oldWidget) {
    super.didUpdateWidget(oldWidget);
    _sync();
  }

  void _sync() {
    final target = widget.progress.clamp(0.0, 1.0);
    if (FxPolicy.reduced(context) || widget.duration <= Duration.zero) {
      _clock?.dispose();
      _clock = null;
      _value = AlwaysStoppedAnimation(target);
    } else if (_target != target) {
      final clock = _clock ??= AnimationController(vsync: this);
      _value = Tween<double>(begin: _value?.value ?? 0, end: target)
        .chain(CurveTween(curve: Curves.easeOutCubic)).animate(clock);
      clock
        ..duration = widget.duration
        ..forward(from: 0);
    }
    _target = target;
  }

  @override
  void dispose() {
    _clock?.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => CustomPaint(
    painter: _ProgressRingPainter(
      progress: _value!,
      strokeWidth: widget.strokeWidth,
      progressColor: widget.progressColor,
      backgroundColor: widget.backgroundColor,
    ),
    child: SizedBox.square(
      dimension: widget.size,
      child: Center(child: widget.child),
    ),
  );
}

class _ProgressRingPainter extends CustomPainter {
  final Animation<double> progress;
  final double strokeWidth;
  final Color progressColor;
  final Color backgroundColor;

  _ProgressRingPainter({
    required this.progress,
    required this.strokeWidth,
    required this.progressColor,
    required this.backgroundColor,
  }) : super(repaint: progress);

  @override
  void paint(Canvas canvas, Size size) {
    final progress = this.progress.value;
    final center = Offset(size.width / 2, size.height / 2);
    final radius = (math.min(size.width, size.height) - strokeWidth) / 2;

    // Background circle
    final bgPaint = Paint()
      ..color = backgroundColor.withValues(alpha: 0.2)
      ..style = PaintingStyle.stroke
      ..strokeWidth = strokeWidth
      ..strokeCap = StrokeCap.round;

    canvas.drawCircle(center, radius, bgPaint);

    // Progress arc
    final progressPaint = Paint()
      ..color = progressColor
      ..style = PaintingStyle.stroke
      ..strokeWidth = strokeWidth
      ..strokeCap = StrokeCap.round;

    final sweepAngle = 2 * math.pi * progress;
    canvas.drawArc(
      Rect.fromCircle(center: center, radius: radius),
      -math.pi / 2,
      sweepAngle,
      false,
      progressPaint,
    );
  }

  @override
  bool shouldRepaint(_ProgressRingPainter oldDelegate) =>
      oldDelegate.progress != progress ||
      oldDelegate.strokeWidth != strokeWidth ||
      oldDelegate.progressColor != progressColor ||
      oldDelegate.backgroundColor != backgroundColor;
}

// ============================================================================
// RIPPLE EFFECT - For touch feedback
// ============================================================================

/// Ripple effect on tap
class RippleEffect extends StatefulWidget {
  final Widget child;
  final Color rippleColor;
  final VoidCallback? onTap;

  const RippleEffect({
    super.key,
    required this.child,
    this.rippleColor = AppColors.surfaceLight,
    this.onTap,
  });

  @override
  State<RippleEffect> createState() => _RippleEffectState();
}

class _RippleEffectState extends State<RippleEffect>
    with TickerProviderStateMixin {
  AnimationController? _clock;
  Offset? _tapPosition;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (FxPolicy.reduced(context)) {
      _clock?.dispose();
      _clock = null;
    }
  }

  @override
  void dispose() {
    _clock?.dispose();
    super.dispose();
  }

  void _handleTap(TapDownDetails details) {
    if (!FxPolicy.reduced(context) && TickerMode.of(context)) {
      setState(() {
        _tapPosition = details.localPosition;
        _clock ??= AnimationController(
          vsync: this,
          duration: const Duration(milliseconds: 400),
        );
        _clock!.forward(from: 0);
      });
    }
    widget.onTap?.call();
  }

  @override
  Widget build(BuildContext context) => GestureDetector(
    onTapDown: _handleTap,
    child: CustomPaint(
      painter: _clock == null ? null : _RipplePainter(
        progress: _clock!,
        center: _tapPosition!,
        color: widget.rippleColor,
      ),
      child: widget.child,
    ),
  );
}

class _RipplePainter extends CustomPainter {
  final Animation<double> progress;
  final Offset center;
  final Color color;

  _RipplePainter({
    required this.progress,
    required this.center,
    required this.color,
  }) : super(repaint: progress);

  @override
  void paint(Canvas canvas, Size size) {
    final progress = this.progress.value;
    final maxRadius = math.sqrt(
      size.width * size.width + size.height * size.height,
    );
    final radius = maxRadius * progress;
    final opacity = (1.0 - progress) * 0.3;

    final paint = Paint()
      ..color = color.withValues(alpha: opacity)
      ..style = PaintingStyle.fill;

    canvas.drawCircle(center, radius, paint);
  }

  @override
  bool shouldRepaint(_RipplePainter oldDelegate) =>
      oldDelegate.progress != progress ||
      oldDelegate.color != color ||
      oldDelegate.center != center;
}

// ============================================================================
// BREATHING GLOW - For highlighting important elements
// ============================================================================

/// Breathing glow effect
class BreathingGlow extends StatefulWidget {
  final Widget child;
  final Color glowColor;
  final double maxBlur;
  final Duration duration;

  const BreathingGlow({
    super.key,
    required this.child,
    this.glowColor = AppColors.primary,
    this.maxBlur = AppSpacing.lg + AppSpacing.xs,
    this.duration = const Duration(milliseconds: 2000),
  });

  @override
  State<BreathingGlow> createState() => _BreathingGlowState();
}

class _BreathingGlowState extends _OneShot<BreathingGlow> {
  @override
  Duration get duration => widget.duration;

  @override
  Widget build(BuildContext context) => AnimatedBuilder(
    animation: progress,
    builder: (_, child) {
      final strength = Curves.easeInOut.transform(
        1 - (progress.value * 2 - 1).abs(),
      );
      final blur = widget.maxBlur * strength;
      return Container(
        decoration: BoxDecoration(
          boxShadow: [
            BoxShadow(
              color: widget.glowColor.withValues(alpha: .6 * strength),
              blurRadius: blur,
              spreadRadius: blur / 4,
            ),
          ],
        ),
        child: child,
      );
    },
    child: widget.child,
  );
}

// ============================================================================
// GRADIENT BORDER - For cards and containers
// ============================================================================

/// Animated gradient border
class AnimatedGradientBorder extends StatefulWidget {
  final Widget child;
  final double borderWidth;
  final double borderRadius;
  final List<Color> colors;
  final Duration duration;

  const AnimatedGradientBorder({
    super.key,
    required this.child,
    this.borderWidth = AppBorderWidth.regular,
    this.borderRadius = AppRadius.md,
    this.colors = const [
      AppColors.primary,
      AppColors.purple,
      AppColors.purpleLight,
      AppColors.primary,
    ],
    this.duration = const Duration(seconds: 3),
  });

  @override
  State<AnimatedGradientBorder> createState() => _AnimatedGradientBorderState();
}

class _AnimatedGradientBorderState extends _OneShot<AnimatedGradientBorder> {
  @override
  Duration get duration => widget.duration;

  @override
  Widget build(BuildContext context) => CustomPaint(
    painter: _GradientBorderPainter(
      progress: progress,
      borderWidth: widget.borderWidth,
      borderRadius: widget.borderRadius,
      colors: widget.colors,
    ),
    child: Padding(
      padding: EdgeInsets.all(widget.borderWidth),
      child: widget.child,
    ),
  );
}

class _GradientBorderPainter extends CustomPainter {
  final Animation<double> progress;
  final double borderWidth;
  final double borderRadius;
  final List<Color> colors;

  _GradientBorderPainter({
    required this.progress,
    required this.borderWidth,
    required this.borderRadius,
    required this.colors,
  }) : super(repaint: progress);

  @override
  void paint(Canvas canvas, Size size) {
    final progress = this.progress.value;
    final rect = Rect.fromLTWH(
      borderWidth / 2,
      borderWidth / 2,
      size.width - borderWidth,
      size.height - borderWidth,
    );

    final rrect = RRect.fromRectAndRadius(rect, Radius.circular(borderRadius));

    final gradient = SweepGradient(
      transform: GradientRotation(progress * 2 * math.pi),
      colors: colors,
    );

    final paint = Paint()
      ..shader = gradient.createShader(rect)
      ..style = PaintingStyle.stroke
      ..strokeWidth = borderWidth;

    canvas.drawRRect(rrect, paint);
  }

  @override
  bool shouldRepaint(_GradientBorderPainter oldDelegate) =>
      oldDelegate.progress != progress ||
      oldDelegate.borderWidth != borderWidth ||
      oldDelegate.borderRadius != borderRadius ||
      oldDelegate.colors != colors;
}

// ============================================================================
// SUCCESS CHECKMARK - For completion feedback
// ============================================================================

/// Animated success checkmark
class AnimatedCheckmark extends StatefulWidget {
  final double size;
  final Color color;
  final Duration duration;
  final VoidCallback? onComplete;

  const AnimatedCheckmark({
    super.key,
    this.size = AppSpacing.xxl * 2 + AppSpacing.lg,
    this.color = AppColors.greenSuccessBright,
    this.duration = const Duration(milliseconds: 800),
    this.onComplete,
  });

  @override
  State<AnimatedCheckmark> createState() => _AnimatedCheckmarkState();
}

class _AnimatedCheckmarkState extends _OneShot<AnimatedCheckmark> {
  @override
  Duration get duration => widget.duration;

  @override
  VoidCallback? get onComplete => widget.onComplete;

  @override
  Widget build(BuildContext context) => CustomPaint(
    painter: _CheckmarkPainter(progress: progress, color: widget.color),
    size: Size.square(widget.size),
  );
}

class _CheckmarkPainter extends CustomPainter {
  final Animation<double> progress;
  final Color color;

  _CheckmarkPainter({required this.progress, required this.color})
      : super(repaint: progress);

  @override
  void paint(Canvas canvas, Size size) {
    final progress = this.progress.value;
    final center = Offset(size.width / 2, size.height / 2);
    final radius = size.width / 2 - AppSpacing.xs;

    // Circle background
    final circleProgress = (progress * 2).clamp(0.0, 1.0);
    final circlePaint = Paint()
      ..color = color.withValues(alpha: 0.2)
      ..style = PaintingStyle.fill;
    canvas.drawCircle(center, radius * circleProgress, circlePaint);

    // Circle border
    final borderPaint = Paint()
      ..color = color
      ..style = PaintingStyle.stroke
      ..strokeWidth = AppBorderWidth.regular + AppBorderWidth.hairline
      ..strokeCap = StrokeCap.round;

    canvas.drawArc(
      Rect.fromCircle(center: center, radius: radius),
      -math.pi / 2,
      2 * math.pi * circleProgress,
      false,
      borderPaint,
    );

    // Checkmark
    if (progress > 0.5) {
      final checkProgress = ((progress - 0.5) * 2).clamp(0.0, 1.0);
      final checkPaint = Paint()
        ..color = color
        ..style = PaintingStyle.stroke
        ..strokeWidth = AppBorderWidth.regular * 2
        ..strokeCap = StrokeCap.round
        ..strokeJoin = StrokeJoin.round;

      final path = Path();
      final startX = size.width * 0.28;
      final startY = size.height * 0.52;
      final midX = size.width * 0.45;
      final midY = size.height * 0.68;
      final endX = size.width * 0.75;
      final endY = size.height * 0.35;

      path.moveTo(startX, startY);

      if (checkProgress <= 0.5) {
        final p = checkProgress * 2;
        path.lineTo(startX + (midX - startX) * p, startY + (midY - startY) * p);
      } else {
        path.lineTo(midX, midY);
        final p = (checkProgress - 0.5) * 2;
        path.lineTo(midX + (endX - midX) * p, midY + (endY - midY) * p);
      }

      canvas.drawPath(path, checkPaint);
    }
  }

  @override
  bool shouldRepaint(_CheckmarkPainter oldDelegate) =>
      oldDelegate.progress != progress || oldDelegate.color != color;
}
