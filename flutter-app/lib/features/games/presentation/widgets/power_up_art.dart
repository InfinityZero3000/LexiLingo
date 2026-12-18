import 'dart:math' as math;
import 'dart:ui';

import 'package:lexilingo_app/core/fx/fx.dart';

/// All glyphs use a 48-unit design grid centred on the origin. The tray and
/// flight share the same artwork. No image decoding or font lookup per frame.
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
}) {
  if (t <= 0 || t >= 1) return;
  final travel = ending ? 1.0 : _out(_unit(t / .39));
  final u = ending ? t : _unit((t - .32) / .68);
  final arch = math.min(42.0, (target - origin).distance * .18);
  final center =
      Offset.lerp(origin, target, travel)! -
      Offset(0, 4 * travel * (1 - travel) * arch);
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
  c.save();
  c.translate(center.dx, center.dy);
  if (u > 0) {
    // Independent fade keeps the expanding rings legible past the rim.
    paint.style = PaintingStyle.stroke;
    for (var j = 0; j < (lite ? 1 : 2); j++) {
      final phase = _unit((u - .16 * j) / (1 - .16 * j));
      if (phase == 0) continue;
      paint
        ..color = accent.withValues(
          alpha: (.77 - .25 * j) * (1 - phase) * visibility,
        )
        ..strokeWidth = 3.5 - 2 * phase;
      c.drawCircle(Offset.zero, 32 + (44 - 9 * j) * _out(phase), paint);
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
          -math.pi + math.pi * a + (i % 4) * .16,
          d,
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
  if (radius > 1) {
    paint
      ..style = PaintingStyle.fill
      ..color = accent.withValues(alpha: visibility);
    c.drawCircle(Offset.zero, radius, paint);
    paint
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1.6
      ..color = ink.withValues(alpha: .4 * visibility);
    c.drawCircle(Offset.zero, radius * .9, paint);
    c.scale(radius / 30);
    drawPowerUp(c, type, ink.withValues(alpha: visibility), beat);
  }
  c.restore();
}
