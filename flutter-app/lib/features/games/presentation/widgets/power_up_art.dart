import 'dart:math' as math;
import 'dart:ui';

/// Vector fallback for items without bundled artwork.
void drawPowerUp(Canvas c, String type, Color ink) {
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
      for (var i = 0; i < 6; i++) {
        line(0, 0, 0, -19);
        line(-5, -13, 0, -9);
        line(5, -13, 0, -9);
        c.rotate(math.pi / 3);
      }
    case 'extra_time':
      c.drawCircle(Offset.zero, 16, p);
      line(-4, -21, 4, -21);
      line(-7, 0, 7, 0);
      line(0, -7, 0, 7);
    case 'skip_token':
      for (final x in const [-16.0, -2.0]) {
        line(x, -12, x + 10, 0);
        line(x + 10, 0, x, 12);
      }
      line(16, -12, 16, 12);
    case 'reveal_hint':
      c.drawCircle(const Offset(-4, -4), 12, p);
      line(5, 5, 16, 16);
      line(-8, -4, 0, -4);
      line(-4, -8, -4, 0);
    case 'translate_hint':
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
      line(0, 0, -6, 19);
      p.style = PaintingStyle.fill;
      for (var i = 0; i < 4; i++) {
        c.drawCircle(const Offset(8, -8), 7.5, p);
        c.rotate(math.pi / 2);
      }
    case 'score_multiplier':
      line(-18, 9, -5, -4);
      line(-5, -4, 2, 3);
      line(2, 3, 17, -12);
      line(6, -12, 17, -12);
      line(17, -12, 17, -1);
    case 'pair_swap':
      for (var i = 0; i < 2; i++) {
        tile(-11, -5, 12, 21);
        c.rotate(math.pi);
      }
    default:
      line(-10, 0, 10, 0);
      line(0, -10, 0, 10);
  }
  c.restore();
}
