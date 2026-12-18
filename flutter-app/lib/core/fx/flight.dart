part of 'fx.dart';

typedef FxTokenRenderer = void Function(Canvas canvas, int index, double progress);

@immutable
class FxFlightBudget {
  const FxFlightBudget({this.tokens = 1, this.sparks = 6});
  final int tokens, sparks;
}

class FxFlight extends StatelessWidget {
  const FxFlight({
    super.key,
    required this.eventId,
    required this.from,
    required this.to,
    required this.renderer,
    this.budget = const FxFlightBudget(),
    this.timeline,
    this.animateInitial = false,
    this.onArrive
  });
  final Object? eventId;
  final Offset from, to;
  final FxTokenRenderer renderer;
  final FxFlightBudget budget;
  final Animation<double>? timeline;
  final bool animateInitial;
  final VoidCallback? onArrive;

  @override
  Widget build(BuildContext context) => _Clock(
    eventId: eventId,
    animateInitial: animateInitial,
    timeline: timeline,
    duration: const Duration(milliseconds: 720),
    onComplete: onArrive,
    builder: (context, clock, _) => IgnorePointer(
      child: SizedBox.expand(
        child: CustomPaint(
          painter: clock == kAlwaysCompleteAnimation ? null : _FlightPainter(
            clock,
            from,
            to,
            renderer,
            budget.tokens.clamp(0, FxPolicy.isLite ? 3 : 5),
            budget.sparks.clamp(0, FxPolicy.particleCap(FxKind.reward)),
            context.status.warning,
            _seed(eventId!)
          )
        )
      )
    )
  );
}

class _FlightPainter extends CustomPainter {
  _FlightPainter(
    this.clock,
    this.from,
    this.to,
    this.renderer,
    this.tokens,
    this.sparks,
    this.color,
    this.seed
  ) : super(repaint: clock);
  final Animation<double> clock;
  final Offset from, to;
  final FxTokenRenderer renderer;
  final int tokens, sparks, seed;
  final Color color;
  final _paint = Paint();

  @override
  void paint(Canvas canvas, Size size) {
    final t = clock.value;
    if (t <= 0 || t >= 1) return;
    for (var i = 0; i < tokens; i++) {
      final u = (t - i * .05) / (.8 - (tokens - 1) * .05);
      if (u < 0 || u >= 1) continue;
      final p = Curves.easeInOut.transform(u);
      final point = Offset.lerp(from, to, p)!;
      canvas.save();
      canvas.translate(
        point.dx,
        point.dy - AppSpacing.xxl * (1 + i * .25) * 4 * p * (1 - p)
      );
      renderer(canvas, i, p);
      canvas.restore();
    }
    if (t < .8 || sparks == 0) return;
    final p = (t - .8) * 5;
    _paint.color = color;
    for (var i = 0; i < sparks; i++) {
      final offset = Offset.fromDirection(
        2 * math.pi * (i / sparks + (seed % 360) / 360),
        AppSpacing.xxl * p
      );
      canvas.drawCircle(to + offset, AppSpacing.xs * (1 - p), _paint);
    }
  }

  @override
  bool shouldRepaint(_FlightPainter old) =>
      clock != old.clock ||
      from != old.from ||
      to != old.to ||
      renderer != old.renderer ||
      tokens != old.tokens ||
      sparks != old.sparks ||
      color != old.color ||
      seed != old.seed;
}

class FxFlightController {
  _FxFlightStageState? _stage;
  void fly({
    required Object? eventId,
    required GlobalKey from,
    required GlobalKey to,
    required FxTokenRenderer renderer,
    FxFlightBudget budget = const FxFlightBudget(),
    Animation<double>? timeline,
    VoidCallback? onArrive
  }) {
    _stage?._fly(eventId, from, to, renderer, budget, timeline, onArrive);
  }
}

class FxFlightStage extends StatefulWidget {
  const FxFlightStage({super.key, required this.controller, required this.child});
  final FxFlightController controller;
  final Widget child;

  @override
  State<FxFlightStage> createState() => _FxFlightStageState();
}

class _FxFlightStageState extends State<FxFlightStage> {
  FxFlight? _flight;
  Object? _event;
  int _generation = 0;

  @override
  void initState() {
    super.initState();
    widget.controller._stage = this;
  }

  @override
  void didUpdateWidget(FxFlightStage old) {
    super.didUpdateWidget(old);
    if (widget.controller != old.controller) {
      old.controller._stage = null;
      widget.controller._stage = this;
      _generation++;
      _event = null;
      _flight = null;
    }
  }

  Offset? _center(GlobalKey key) {
    final target = key.currentContext?.findRenderObject();
    final stage = context.findRenderObject();
    if (
      target is! RenderBox || stage is! RenderBox || !target.attached || !target.hasSize || !stage.hasSize
    ) {
      return null;
    }
    final point = stage.globalToLocal(target.localToGlobal(target.size.center(Offset.zero)));
    return point.isFinite ? point : null;
  }

  void _fly(
    Object? id,
    GlobalKey from,
    GlobalKey to,
    FxTokenRenderer renderer,
    FxFlightBudget budget,
    Animation<double>? timeline,
    VoidCallback? onArrive
  ) {
    if (_event == id) return;
    _event = id;
    final generation = ++_generation;
    WidgetsBinding.instance.addPostFrameCallback(
      (_) {
        if (!mounted || generation != _generation) return;
        final a = _center(from);
        final b = _center(to);
        if (
          id == null || a == null || b == null || FxPolicy.reduced(context) || ModalRoute.isCurrentOf(context) == false
        ) {
          if (_flight != null) setState(() => _flight = null);
          if (id != null) onArrive?.call();
          return;
        }
        setState(
          () => _flight = FxFlight(
            key: ValueKey(generation),
            eventId: id,
            animateInitial: true,
            from: a,
            to: b,
            renderer: renderer,
            budget: budget,
            timeline: timeline,
            onArrive: () {
              if (!mounted || generation != _generation) return;
              setState(() => _flight = null);
              onArrive?.call();
            }
          )
        );
      }
    );
    WidgetsBinding.instance.ensureVisualUpdate();
  }

  @override
  Widget build(BuildContext context) => Stack(
    fit: StackFit.passthrough,
    children: [
      widget.child,
      if (_flight != null) Positioned.fill(child: _flight!)
    ]
  );

  @override
  void dispose() {
    widget.controller._stage = null;
    super.dispose();
  }
}
