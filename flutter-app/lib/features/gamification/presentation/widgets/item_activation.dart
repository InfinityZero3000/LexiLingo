import 'package:lexilingo_app/core/fx/motion_assets.dart';
import 'dart:math' as math;
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lottie/lottie.dart';

import 'shop_item_icon.dart';

/// The game stage supplies its own timeline. Only activations outside the
/// game own a controller, so route changes and rapid uses have one deadline.
class ItemActivation extends StatelessWidget {
  const ItemActivation({
    super.key,
    required this.type,
    required this.timeline,
    required this.icon,
    this.fallbackColor,
    this.lightweight = false,
  });

  static const duration = Duration(milliseconds: 1600);
  final String type;
  final Animation<double> timeline;
  final Widget? icon;
  final Color? fallbackColor;
  final bool lightweight;

  static String _path(String type) => 'animation/use-$type.json';

  static void warm(BuildContext context, Iterable<String?> types) =>
      MotionAssets.warm(context, types.whereType<String>().map(_path));

  static Widget bundleBurst() =>
      const _OneShot(type: 'bundle', asset: null, route: null, onDone: null);

  static final _current = Expando<VoidCallback>();

  static void show(
    BuildContext context,
    String? type, [
    Map<String, dynamic> effects = const {},
  ]) {
    final route = ModalRoute.of(context);
    if (route?.isCurrent == false || type == null) return;
    final overlay = Overlay.of(context, rootOverlay: true);
    _current[overlay]?.call();
    if (FxPolicy.reduced(context)) return;
    final asset = shopItemAsset(type, effects);
    if (asset == null) return;

    late final OverlayEntry entry;
    var removed = false;
    void remove() {
      if (removed) return;
      removed = true;
      _current[overlay] = null;
      entry.remove();
      entry.dispose();
    }

    entry = OverlayEntry(
      builder: (_) => Positioned.fill(
        child: _OneShot(type: type, asset: asset, route: route, onDone: remove),
      ),
    );
    _current[overlay] = remove;
    overlay.insert(entry);
  }

  Widget _fallback() => fallbackColor == null
      ? const SizedBox.shrink()
      : CustomPaint(painter: _InstantBurst(timeline, fallbackColor!));

  @override
  Widget build(BuildContext context) => IgnorePointer(
    child: ExcludeSemantics(
      child: RepaintBoundary(
        child: Stack(
          fit: StackFit.expand,
          children: [
            if (lightweight)
              _fallback()
            else
              Lottie.asset(
                _path(type),
                key: ValueKey(type),
                frameBuilder: (_, child, composition) =>
                    composition == null ? _fallback() : child,
                controller: timeline,
                repeat: false,
                frameRate: FrameRate.composition,
                fit: BoxFit.fill,
                errorBuilder: (_, _, _) => _fallback(),
              ),
            if (icon != null)
              Center(
                child: FractionallySizedBox(
                  widthFactor: .46,
                  heightFactor: .46,
                  child: Center(
                    child: ConstrainedBox(
                      constraints: const BoxConstraints(
                        maxHeight: 210,
                        maxWidth: 210,
                      ),
                      child: AspectRatio(
                        aspectRatio: 1,
                        child: AnimatedBuilder(
                          animation: timeline,
                          child: icon,
                          builder: (_, child) {
                            final t = timeline.value;
                            final enter = Curves.easeOutBack.transform(
                              (t / .29).clamp(0.0, 1.0),
                            );
                            final exit = Curves.easeInCubic.transform(
                              ((t - .57) / .32).clamp(0.0, 1.0),
                            );
                            return Transform.translate(
                              offset: Offset(0, 60 * (1 - enter) - 54 * exit),
                              child: Transform.scale(
                                scale: enter * (1 - exit),
                                child: child,
                              ),
                            );
                          },
                        ),
                      ),
                    ),
                  ),
                ),
              ),
          ],
        ),
      ),
    ),
  );
}

class _OneShot extends StatefulWidget {
  const _OneShot({
    required this.type,
    required this.asset,
    required this.route,
    required this.onDone,
  });
  final String type;
  final String? asset;
  final ModalRoute<dynamic>? route;
  final VoidCallback? onDone;

  @override
  State<_OneShot> createState() => _OneShotState();
}

class _OneShotState extends State<_OneShot>
    with SingleTickerProviderStateMixin {
  late final AnimationController _clock;
  VoidCallback? _end;

  @override
  void initState() {
    super.initState();

    _clock = AnimationController(vsync: this, duration: ItemActivation.duration)
      ..addListener(_tick)
      ..forward();
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _end ??= FxFrameMonitor.instance.begin(context);
  }

  void _tick() {
    if (_clock.isCompleted || widget.route?.isCurrent == false) {
      _clock.stop();
      _end?.call();
      widget.onDone?.call();
      if (widget.onDone == null) setState(() {});
    }
  }

  @override
  void dispose() {
    _clock.dispose();
    _end?.call();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    if (_clock.isCompleted || FxPolicy.reduced(context)) {
      return const SizedBox.shrink();
    }
    return ItemActivation(
      timeline: _clock,
      lightweight: FxPolicy.isLite,
      fallbackColor: const Color(0xff9162ff),
      type: widget.type,
      icon: widget.asset == null
          ? null
          : Image.asset(
              widget.asset!,
              errorBuilder: (_, _, _) => const SizedBox.shrink(),
            ),
    );
  }
}

/// A cold or failed web request still gets motion on the first frame.
/// Uses the same game clock, so a late composition cannot restart the effect.
class _InstantBurst extends CustomPainter {
  _InstantBurst(this.clock, this.color) : super(repaint: clock);
  final Animation<double> clock;
  final Color color;

  @override
  void paint(Canvas canvas, Size size) {
    final t = clock.value;
    if (t <= 0 || t >= 1) return;
    final strength = math.min(1.0, math.min(t * 6, (1 - t) * 4));
    final paint = Paint()
      ..color = const Color(0xff100a36).withValues(alpha: .45 * strength);
    canvas.drawRect(Offset.zero & size, paint);
    final center = size.center(Offset.zero);
    final radius = size.longestSide;
    canvas.save();
    canvas.translate(center.dx, center.dy);
    canvas.rotate(t * .55);
    paint.color = color.withValues(alpha: .32 * strength);
    final ray = Path()
      ..moveTo(0, 0)
      ..lineTo(-radius * .09, radius)
      ..lineTo(radius * .09, radius)
      ..close();
    for (var i = 0; i < 14; i++) {
      canvas.drawPath(ray, paint);
      canvas.rotate(math.pi / 7);
    }
    canvas.restore();
    paint
      ..style = PaintingStyle.stroke
      ..strokeWidth = 2
      ..color = Colors.white.withValues(alpha: .75 * strength);
    canvas.drawCircle(center, size.shortestSide * (.12 + .72 * t), paint);
  }

  @override
  bool shouldRepaint(_InstantBurst old) =>
      old.clock != clock || old.color != color;
}
