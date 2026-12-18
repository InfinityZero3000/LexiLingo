part of 'fx.dart';

class _Clock extends StatefulWidget {
  const _Clock({
    required this.eventId,
    required this.animateInitial,
    required this.timeline,
    required this.duration,
    required this.builder,
    this.onComplete,
    this.haptic,
    this.priority,
    this.monitor = true
  });
  final Object? eventId;
  final bool animateInitial, monitor;
  final Animation<double>? timeline;
  final Duration duration;
  final VoidCallback? onComplete;
  final FxHaptic? haptic;
  final FxMilestonePriority? priority;
  final Widget Function(BuildContext, Animation<double>, FxMilestoneLease?) builder;

  @override
  State<_Clock> createState() => _ClockState();
}

class _ClockState extends State<_Clock> with TickerProviderStateMixin {
  AnimationController? _owned;
  Animation<double>? _playing;
  VoidCallback? _end;
  FxMilestoneLease? _lease;
  bool _first = true;
  Object? _id;
  int _generation = 0;

  void _detach() {
    _playing?.removeListener(_tick);
    _playing = null;
    _end?.call();
    _end = null;
    _lease?.release();
    _lease = null;
    _owned?.stop();
  }

  void _tick() {
    if (_playing!.value >= 1) setState(_finish);
  }

  void _finish() {
    _detach();
    final generation = _generation;
    WidgetsBinding.instance.addPostFrameCallback(
      (_) {
        if (mounted && generation == _generation) widget.onComplete?.call();
      }
    );
    WidgetsBinding.instance.ensureVisualUpdate();
  }

  @override
  Widget build(BuildContext context) {
    final reduced = FxPolicy.reduced(context);
    final changed = _first || _id != widget.eventId;
    final play = changed && widget.eventId != null && (!_first || widget.animateInitial);
    _first = false;
    _id = widget.eventId;
    if (changed) {
      _generation++;
      _detach();
    }
    if (reduced || widget.timeline != null) {
      if (_playing != null && reduced) _finish();
      if (_owned != null) {
        if (_playing == _owned) _detach();
        _owned!.dispose();
        _owned = null;
      }
    }
    if (play) {
      if (widget.timeline == null && widget.haptic != null) FxPolicy.haptic(widget.haptic!);
      if (reduced) {
        _finish();
      } else {
        final scope = widget.priority == null ? null : FxMilestoneScope.maybeOf(context);
        _lease = scope?.tryClaim(widget.priority!);
        if (scope == null || _lease != null) {
          if (widget.monitor) _end = FxFrameMonitor.instance.begin(context);
          if (widget.timeline == null) {
            _owned ??= AnimationController(vsync: this);
            _owned!
              ..duration = widget.duration
              ..forward(from: 0);
          }
          _listen(widget.timeline ?? _owned!);
        }
      }
    } else if (
      _playing != null && widget.timeline != _playing && _owned == null
    ) {
      _playing!.removeListener(_tick);
      if (widget.timeline == null) {
        _finish();
      } else {
        _listen(widget.timeline!);
      }
    }
    return RepaintBoundary(
      child: widget.builder(context, _playing ?? kAlwaysCompleteAnimation, _lease)
    );
  }

  void _listen(Animation<double> animation) {
    _playing = animation;
    if (animation.value >= 1) {
      _finish();
    } else {
      animation.addListener(_tick);
    }
  }

  @override
  void dispose() {
    _detach();
    _owned?.dispose();
    super.dispose();
  }
}
