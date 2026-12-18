import 'dart:math' as math;
import 'dart:ui';

import 'package:lexilingo_app/core/fx/fx.dart';

/// Vector fallback for expiration, lite mode and items without bundled artwork.
void drawPowerUp(Canvas c, String type, Color ink, double beat) {
  final p = Paint()
    ..color = ink
    ..strokeCap = StrokeCap.round
    ..strokeJoin = StrokeJoin.round
    ..strokeWidth = 4
    ..style = PaintingStyle.stroke;
  void line(double x, double y, double u, double v) =>
      c.drawLine(Offset(x, y), Offset(u, v), p);
  void tile(double x, double y, double w, double h) => c.drawRRect(
    RRect.fromRectAndRadius(
      Rect.fromCenter(center: Offset(x, y), width: w, height: h),
      const Radius.circular(4),
    ),
    p,
  );
  c.save();
  switch (type) {
    case 'time_freeze':
      c.rotate(beat * math.pi / 3);
      for (var i = 0; i < 6; i++) {
        line(0, 0, 0, -19);
        line(-5, -13, 0, -9);
        line(5, -13, 0, -9);
        c.rotate(math.pi / 3);
      }
    case 'extra_time':
      c.drawCircle(Offset.zero, 16, p);
      line(-4, -21, 4, -21);
      c.rotate(beat * math.pi);
      line(-7, 0, 7, 0);
      line(0, -7, 0, 7);
    case 'skip_token':
      c.translate(4 * beat, 0);
      for (final x in const [-16.0, -2.0]) {
        line(x, -12, x + 10, 0);
        line(x + 10, 0, x, 12);
      }
      line(16, -12, 16, 12);
    case 'reveal_hint':
      c.rotate(-.5 * beat);
      c.drawCircle(const Offset(-4, -4), 12, p);
      line(5, 5, 16, 16);
      line(-8, -4, 0, -4);
      line(-4, -8, -4, 0);
    case 'translate_hint':
      c.scale(1, 1 - .28 * beat);
      c.drawPath(
        Path()
          ..moveTo(-18, -13)
          ..lineTo(18, -13)
          ..lineTo(18, 10)
          ..lineTo(0, 10)
          ..lineTo(-10, 18)
          ..lineTo(-10, 10)
          ..lineTo(-18, 10)
          ..close(),
        p,
      );
      line(-9, -5, 9, -5);
      line(-9, 2, 2, 2);
    case 'mistake_shield':
      c.scale(1 - .16 * beat, 1);
      c.drawPath(
        Path()
          ..moveTo(0, -19)
          ..lineTo(16, -12)
          ..quadraticBezierTo(17, 10, 0, 19)
          ..quadraticBezierTo(-17, 10, -16, -12)
          ..close(),
        p,
      );
      line(-7, 0, -2, 5);
      line(-2, 5, 7, -5);
    case 'extra_heart':
      c.scale(1 + .15 * beat);
      p.style = PaintingStyle.fill;
      c.drawPath(
        Path()
          ..moveTo(0, 18)
          ..cubicTo(-34, -5, -12, -25, 0, -12)
          ..cubicTo(12, -25, 34, -5, 0, 18)
          ..close(),
        p,
      );
    case 'lucky_clover':
      c.rotate(beat * math.pi / 2);
      line(0, 0, -6, 19);
      p.style = PaintingStyle.fill;
      for (var i = 0; i < 4; i++) {
        c.drawCircle(const Offset(8, -8), 7.5, p);
        c.rotate(math.pi / 2);
      }
    case 'score_multiplier':
      c.translate(0, -4 * beat);
      line(-18, 9, -5, -4);
      line(-5, -4, 2, 3);
      line(2, 3, 17, -12);
      line(6, -12, 17, -12);
      line(17, -12, 17, -1);
    case 'pair_swap':
      for (var i = 0; i < 2; i++) {
        tile(-11 + 2.5 * beat, -5 + 5 * beat, 12, 21);
        c.rotate(math.pi);
      }
    default:
      line(-10, 0, 10, 0);
      line(0, -10, 0, 10);
  }
  c.restore();
}

double _unit(double x) => x.clamp(0.0, 1.0);
double _out(double x) => 1 - (1 - x) * (1 - x) * (1 - x);

// The sprite and the painted trail follow one arc on a single clock.
Offset _point(Offset from, Offset to, double travel) {
  final arch = math.min(42.0, (to - from).distance * .18);
  return Offset.lerp(from, to, travel)! -
      Offset(0, 4 * travel * (1 - travel) * arch);
}

double _travel(double t) => _out(_unit(t / .39));
double _impact(double t) => _unit((t - .32) / .68);

/// All distances are logical pixels. Scale and rotation settle independently
/// from the impact particles so the new answer is readable right away.
({Offset center, double scale, double angle, double opacity}) powerUpPose(
  String type,
  Offset from,
  Offset to,
  double t,
) {
  final travel = _travel(t);
  final u = _impact(t);
  final pop = math.sin(math.pi * _unit(u * 2.6));
  final swing = math.sin(math.pi * u * 2) * (1 - u);
  final launch = math.sin(math.pi * travel);
  final beat = math.sin(math.pi * u * 2).abs() * (1 - u);
  final (angle, lift, scale) = switch (type) {
    'time_freeze' => (math.pi * travel * 2, 0.0, 1.0 + .15 * pop),
    'extra_time' => (.48 * swing, -8 * pop, 1.0 + .18 * pop),
    'skip_token' => (-.28 * launch, 0.0, 1.0 - .18 * swing),
    'reveal_hint' => (-.48 * launch + .35 * swing, 0.0, 1.0 + .22 * pop),
    'translate_hint' => (.36 * swing, -6 * pop, 1.0 - .2 * swing),
    'mistake_shield' => (.18 * launch, 5 * swing, 1.0 + .28 * pop),
    'extra_heart' => (-.16 * launch, -6 * beat, 1.0 + .38 * beat),
    'lucky_clover' => (math.pi * 2 * travel + .35 * swing, -5 * pop, 1.0),
    'score_multiplier' => (.22 * swing, -23 * _out(u), 1.0 + .25 * pop),
    'pair_swap' => (math.pi * 2 * travel, 0.0, 1.0 + .14 * pop),
    _ => (0.0, 0.0, 1.0),
  };
  final fade = type == 'reveal_hint'
      ? _unit(1 - u * 2.6)
      : _unit((1 - t) / .32);
  return (
    center: _point(from, to, travel) + Offset(0, lift),
    scale: (.54 + .46 * travel) * scale * (1 - .32 * u * u),
    angle: angle,
    opacity: _unit(t / .07) * fade,
  );
}

/// An impact leaves a distinct silhouette even when the dock is off-screen.
void _impactMark(Canvas c, String type, Color accent, double u) {
  final p = Paint()
    ..color = accent.withValues(alpha: .85 * math.sin(u * math.pi))
    ..style = PaintingStyle.stroke
    ..strokeWidth = 2.6
    ..strokeCap = StrokeCap.round
    ..strokeJoin = StrokeJoin.round;
  final radius = 27 + 15 * _out(u);
  c.save();
  switch (type) {
    case 'time_freeze':
    case 'extra_time':
      final ice = type == 'time_freeze';
      final count = ice ? 6 : 12;
      c.rotate(ice ? -.42 * u : math.pi * u);
      for (var i = 0; i < count; i++) {
        final tip = Offset(0, -radius);
        final tick = ice ? 13.0 : (i % 3 == 0 ? 9.0 : 4.0);
        c.drawLine(Offset(0, -radius + tick), tip, p);
        if (ice) {
          for (final sign in [-1, 1]) {
            c.drawLine(
              tip + const Offset(0, 9),
              tip + Offset(6.0 * sign, 3),
              p,
            );
          }
        }
        c.rotate(2 * math.pi / count);
      }
    case 'mistake_shield':
      c.drawPath(
        Path()..addPolygon([
          for (var i = 0; i < 6; i++)
            Offset.fromDirection(math.pi * (i / 3 - .5), radius),
        ], true),
        p,
      );
    case 'skip_token':
    case 'score_multiplier':
      if (type == 'score_multiplier') c.rotate(-math.pi / 2);
      for (var j = 0; j < 2; j++) {
        final x = radius + j * 9;
        c.drawPath(
          Path()
            ..moveTo(x - 6, -8)
            ..lineTo(x, 0)
            ..lineTo(x - 6, 8),
          p,
        );
      }
    case 'pair_swap':
    case 'translate_hint':
      c.rotate(
        type == 'pair_swap' ? math.pi * _out(u) : .15 * math.sin(math.pi * u),
      );
      for (var j = 0; j < 2; j++) {
        c.drawRRect(
          RRect.fromRectAndRadius(
            Rect.fromCenter(center: Offset(radius, -5), width: 13, height: 18),
            const Radius.circular(4),
          ),
          p,
        );
        c.rotate(math.pi);
      }
    case 'extra_heart':
    case 'lucky_clover':
      final heart = type == 'extra_heart';
      for (var i = 0; i < 4; i++) {
        c.save();
        final point = Offset.fromDirection(
          math.pi * (.25 + i * .5 + (heart ? 0 : .55 * u)),
          radius,
        );
        c.translate(point.dx, point.dy - (heart ? 14 * u : 0));
        c.scale(.26 * math.sin(math.pi * u));
        drawPowerUp(c, type, p.color, u);
        c.restore();
      }
  }
  c.restore();
}

/// t is elapsed fraction of a single flight. The endpoint is captured after
/// layout, so particles and medallion always share the very same centre.
void drawPowerUpFlight(
  Canvas c,
  String type,
  Color accent,
  Color ink,
  Offset origin,
  Offset target,
  double t, {
  bool ending = false,
  bool lite = false,
  int? sparks,
  bool hasSprite = false,
}) {
  if (t <= 0 || t >= 1) return;
  final travel = ending ? 1.0 : _travel(t);
  final u = ending ? t : _impact(t);
  final center = _point(origin, target, travel);
  final visibility = _unit(t / .07) * _unit((1 - t) / .29);
  final wave = _out(u);
  final pulse = math.sin(u * math.pi);
  final beat = type == 'extra_heart'
      ? math.sin(u * math.pi * 2).abs() * pulse
      : pulse;
  final radius = ending
      ? 24 * (1 - wave)
      : 16 + 10 * travel + 5 * math.sin(math.pi * _unit(u * 3)) - 12 * u * u;
  final paint = Paint()..strokeCap = StrokeCap.round;
  // Sample the same arc behind the token. The tail catches up on impact,
  // including when the target is below the tray on a narrow screen.
  if (!ending && !lite && t < .52 && (target - origin).distance > 48) {
    var last = center;
    for (var i = 1; i <= 8; i++) {
      final next = _point(origin, target, _travel(t - .016 * i));
      final weight = 1 - i / 9;
      paint
        ..color = accent.withValues(alpha: .58 * weight * visibility)
        ..strokeWidth = 11 * weight;
      c.drawLine(last, next, paint);
      last = next;
    }
  }
  c.save();
  c.translate(center.dx, center.dy);
  final focusing = type == 'reveal_hint' && !ending;
  if (u > 0) {
    // Independent fade keeps the expanding rings legible past the rim.
    paint.style = PaintingStyle.stroke;
    if (!ending && !lite && !focusing) _impactMark(c, type, accent, u);
    if (!focusing) {
      paint
        ..color = accent.withValues(alpha: .77 * (1 - u) * visibility)
        ..strokeWidth = 3.5 - 2 * u;
      c.drawCircle(Offset.zero, 32 + 44 * _out(u), paint);
    }
    final cap = FxPolicy.particleCap(FxKind.reward, lite: lite);
    final count = (sparks ?? cap).clamp(0, cap);
    for (var i = 0; i < count; i++) {
      final delay = (i * 7 % 11) * .018;
      final a = _unit((u - delay) / (1 - delay));
      if (a <= 0) continue;
      final d = 32 + (32 + i * 13 % 25) * _out(a);
      final angle = i * 2.39996 + (type == 'lucky_clover' ? a * 1.3 : a * .18);
      final radial = Offset.fromDirection(angle, d);
      final reach = switch (type) {
        'skip_token' => Offset(-d * 1.18, radial.dy * .52),
        'score_multiplier' => Offset(radial.dx * .7, -d * .93),
        'extra_heart' => Offset(radial.dx, radial.dy - 20 * a * a),
        'pair_swap' => Offset(
          (i.isEven ? 1 : -1) * (88 - 54 * a),
          radial.dy * .64,
        ),
        'reveal_hint' => Offset.fromDirection(
          math.pi * .25 + (i % 4) * math.pi / 2 + (i ~/ 4 - 1) * .24,
          31 + (12 + i % 3 * 6) * _out(a),
        ),
        'mistake_shield' when !ending => Offset.fromDirection(
          angle,
          84 - 50 * a,
        ),
        'extra_time' => Offset.fromDirection(i * math.pi / 7 + 2 * a, d),
        _ => radial,
      };
      final length = (2.5 + i % 4) * math.sin(math.pi * math.sqrt(a));
      paint
        ..color =
            (i % 4 == 0
                    ? Color.lerp(accent, const Color(0xffffffff), .48)!
                    : accent)
                .withValues(alpha: visibility * (1 - a * a))
        ..strokeWidth = 2.2
        ..style = PaintingStyle.fill;
      c.save();
      c.translate(reach.dx, reach.dy + (ending ? 18 * a * a : 0));
      c.rotate(switch (type) {
        'skip_token' => 0.0,
        'score_multiplier' => math.pi / 2,
        _ => angle,
      });
      if (type == 'skip_token' || type == 'score_multiplier' || ending) {
        c.drawLine(Offset(-length, 0), Offset(length * 1.6, 0), paint);
      } else if (type == 'time_freeze' || i % 3 == 0) {
        for (var j = 0; j < (type == 'time_freeze' ? 3 : 2); j++) {
          c.drawLine(Offset(-length, 0), Offset(length, 0), paint);
          c.rotate(type == 'time_freeze' ? math.pi / 3 : math.pi / 2);
        }
      } else if (type == 'pair_swap' || type == 'translate_hint') {
        c.rotate(3 * a);
        c.drawRect(
          Rect.fromCenter(
            center: Offset.zero,
            width: length * 1.5,
            height: length,
          ),
          paint,
        );
      } else {
        c.drawCircle(Offset.zero, length * .63, paint);
      }
      c.restore();
    }
  }
  // Let the letter show through as soon as the lens finds its target.
  if (focusing && u > 0) {
    final extent = 27 + 14 * (1 - wave);
    paint
      ..style = PaintingStyle.stroke
      ..strokeWidth = 3
      ..color = accent.withValues(alpha: visibility * _unit(u * 5));
    c.save();
    for (var corner = 0; corner < 4; corner++) {
      c.drawArc(
        Rect.fromLTWH(extent - 18, extent - 18, 18, 18),
        0,
        math.pi / 2,
        false,
        paint,
      );
      c.rotate(math.pi / 2);
    }
    c.restore();
  }
  final opacity = focusing ? visibility * _unit(1 - u * 2.6) : visibility;
  if (!hasSprite && radius > 1 && opacity > 0) {
    paint
      ..style = PaintingStyle.fill
      ..color = accent.withValues(alpha: opacity);
    if (!ending && !lite) {
      paint.shader = Gradient.linear(
        Offset(0, -radius),
        Offset(0, radius),
        [
          Color.lerp(
            accent,
            const Color(0xffffffff),
            .32,
          )!.withValues(alpha: opacity),
          accent.withValues(alpha: opacity),
          Color.lerp(
            accent,
            const Color(0xff000000),
            .22,
          )!.withValues(alpha: opacity),
        ],
        const [0, .48, 1],
      );
    }
    c.drawCircle(Offset.zero, radius, paint);
    paint.shader = null;
    paint
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1.6
      ..color = ink.withValues(alpha: .4 * opacity);
    c.drawCircle(Offset.zero, radius * .9, paint);
    c.scale(radius / 30);
    drawPowerUp(c, type, ink.withValues(alpha: opacity), beat);
  }
  c.restore();
}
