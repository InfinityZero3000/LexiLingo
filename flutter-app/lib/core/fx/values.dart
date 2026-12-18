part of 'fx.dart';

class FxCount extends StatelessWidget {
  const FxCount({
    super.key,
    required this.value,
    required this.eventId,
    required this.builder,
    this.animateInitial = false,
    this.timeline,
    this.session = false,
    this.semanticLabel
  });
  final int? value;
  final Object? eventId;
  final Widget Function(BuildContext, int) builder;
  final bool animateInitial, session;
  final Animation<double>? timeline;
  final String? semanticLabel;

  @override
  Widget build(BuildContext context) => Semantics(
    container: true,
    liveRegion: value != null,
    excludeSemantics: true,
    label: semanticLabel ?? value?.toString(),
    child: _Value(
      target: value?.toDouble(),
      eventId: eventId,
      animateInitial: animateInitial,
      timeline: timeline,
      duration: Duration(milliseconds: session ? 650 : 480),
      builder: (context, n) => builder(context, n.round())
    )
  );
}

class FxProgress extends StatelessWidget {
  const FxProgress({
    super.key,
    required this.value,
    required this.eventId,
    required this.builder,
    this.animateInitial = false,
    this.timeline,
    this.onCompleted
  });
  final double value;
  final Object? eventId;
  final Widget Function(BuildContext, double) builder;
  final bool animateInitial;
  final Animation<double>? timeline;
  final VoidCallback? onCompleted;

  @override
  Widget build(BuildContext context) => _Value(
    target: value.clamp(0.0, 1.0).toDouble(),
    eventId: eventId,
    animateInitial: animateInitial,
    timeline: timeline,
    duration: const Duration(milliseconds: 420),
    builder: builder,
    onCompleted: onCompleted
  );
}

class _Value extends StatefulWidget {
  const _Value({
    required this.target,
    required this.eventId,
    required this.animateInitial,
    required this.timeline,
    required this.duration,
    required this.builder,
    this.onCompleted
  });
  final double? target;
  final Object? eventId;
  final bool animateInitial;
  final Animation<double>? timeline;
  final Duration duration;
  final Widget Function(BuildContext, double) builder;
  final VoidCallback? onCompleted;

  @override
  State<_Value> createState() => _ValueState();
}

class _ValueState extends State<_Value> {
  double _from = 0;
  Object? _event;

  @override
  void initState() {
    super.initState();
    if (
      widget.animateInitial && widget.target != null && widget.target != 0
    ) {
      _event = widget.eventId;
    }
  }

  @override
  void didUpdateWidget(_Value old) {
    super.didUpdateWidget(old);
    if (old.eventId == widget.eventId && old.target == widget.target) return;
    _from = old.target ?? 0;
    final changed = old.target != null &&
        widget.target != null &&
        old.target != widget.target &&
        old.eventId != widget.eventId;
    _event = changed ? widget.eventId : null;
  }

  @override
  Widget build(BuildContext context) {
    final to = widget.target ?? 0.0;
    return _Clock(
      eventId: _event,
      animateInitial: widget.animateInitial,
      timeline: widget.timeline,
      duration: widget.duration,
      onComplete: _from < 1 && to >= 1 ? widget.onCompleted : null,
      builder: (_, clock, _) => ListenableBuilder(
        listenable: clock,
        builder: (context, _) {
          final t = Curves.easeOutCubic.transform(clock.value);
          return widget.builder(context, _from + (to - _from) * t);
        }
      )
    );
  }
}
