import 'package:flutter/material.dart';

import '../fx/fx.dart';
import '../theme/app_tokens.dart';

/// Wraps a list of widgets with staggered entrance animations.
/// Each child fades in and slides up with a configurable delay per item.
///
/// Usage:
/// ```dart
/// StaggeredList(
///   children: [card1, card2, card3],
/// )
/// ```
class StaggeredList extends StatefulWidget {
  final List<Widget> children;
  final Duration itemDelay;
  final Duration itemDuration;
  final double slideOffset;
  final Axis direction;

  const StaggeredList({
    super.key,
    required this.children,
    this.itemDelay = const Duration(milliseconds: 60),
    this.itemDuration = const Duration(milliseconds: 500),
    this.slideOffset = AppSpacing.xl,
    this.direction = Axis.vertical,
  });

  @override
  State<StaggeredList> createState() => _StaggeredListState();
}

abstract class _StaggerState<T extends StatefulWidget> extends State<T>
    with SingleTickerProviderStateMixin {
  AnimationController? _controller;
  bool _started = false;

  int get lastIndex;
  Duration get step;
  Duration get duration;
  Offset get offset;

  int _delay(int index) => (index * step.inMicroseconds).clamp(0, 320000);

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (FxPolicy.reduced(context)) {
      _started = true;
      _controller?.dispose();
      _controller = null;
    } else {
      _start();
    }
  }

  @override
  void didUpdateWidget(T oldWidget) {
    super.didUpdateWidget(oldWidget);
    _start();
  }

  void _start() {
    if (_started ||
        lastIndex < 0 ||
        duration <= Duration.zero ||
        FxPolicy.reduced(context)) {
      return;
    }
    _started = true;
    _controller = AnimationController(
      vsync: this,
      duration: duration + Duration(microseconds: _delay(lastIndex)),
    )..forward();
  }

  @override
  void dispose() {
    _controller?.dispose();
    super.dispose();
  }

  Widget item(int index, Widget child) {
    final clock = _controller;
    final total = clock?.duration?.inMicroseconds ?? 0;
    final delay = _delay(index);
    if (clock == null || delay >= total || duration <= Duration.zero) {
      return child;
    }
    final progress = clock.drive(CurveTween(curve: Interval(
      delay / total,
      ((delay + duration.inMicroseconds) / total).clamp(0.0, 1.0),
    )));
    return AnimatedBuilder(
      animation: progress,
      builder: (context, child) => ClipRect(
        // Restore card shadows once the row has settled.
        clipBehavior: progress.value >= 1 ? Clip.none : Clip.hardEdge,
        child: child,
      ),
      child: SlideTransition(
        position: Tween<Offset>(begin: offset, end: Offset.zero)
          .chain(CurveTween(curve: Curves.easeOutCubic)).animate(progress),
        child: FadeTransition(
          opacity: progress.drive(CurveTween(curve: Curves.easeOut)),
          child: child,
        ),
      ),
    );
  }
}

class _StaggeredListState extends _StaggerState<StaggeredList> {
  @override
  int get lastIndex => widget.children.length - 1;
  @override
  Duration get step => widget.itemDelay;
  @override
  Duration get duration => widget.itemDuration;
  @override
  Offset get offset => widget.direction == Axis.horizontal
    ? Offset(widget.slideOffset / 100, 0)
    : Offset(0, widget.slideOffset / 100);

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: List.generate(
      widget.children.length,
      (i) => item(i, widget.children[i]),
    ),
  );
}

/// Sliver variant for use inside CustomScrollView.
class SliverStaggeredList extends StatefulWidget {
  final List<Widget> children;
  final Duration itemDelay;
  final Duration itemDuration;
  final double slideOffset;

  const SliverStaggeredList({
    super.key,
    required this.children,
    this.itemDelay = const Duration(milliseconds: 70),
    this.itemDuration = const Duration(milliseconds: 480),
    this.slideOffset = AppSpacing.xl + AppSpacing.xs,
  });

  @override
  State<SliverStaggeredList> createState() => _SliverStaggeredListState();
}

class _SliverStaggeredListState extends _StaggerState<SliverStaggeredList> {
  @override
  int get lastIndex => widget.children.length - 1;
  @override
  Duration get step => widget.itemDelay;
  @override
  Duration get duration => widget.itemDuration;
  @override
  Offset get offset => Offset(0, widget.slideOffset / 100);

  @override
  Widget build(BuildContext context) => SliverList(
    delegate: SliverChildBuilderDelegate(
      (context, i) => item(i, widget.children[i]),
      childCount: widget.children.length,
    ),
  );
}

/// Slide-up and fade for one item of a builder-made list or grid; item
/// [index] starts `index * staggerMs` after the first. Shows its child at once
/// when the platform asks for reduced motion.
class StaggeredEntrance extends StatefulWidget {
  const StaggeredEntrance({
    super.key,
    required this.child,
    required this.index,
    this.staggerMs = 80,
    this.durationMs = 500,
  });

  final Widget child;
  final int index;
  final int staggerMs;
  final int durationMs;

  @override
  State<StaggeredEntrance> createState() => _StaggeredEntranceState();
}

class _StaggeredEntranceState extends _StaggerState<StaggeredEntrance> {
  @override
  int _delay(int index) => step.isNegative ? 0 : index * step.inMicroseconds;
  @override
  int get lastIndex => widget.index;
  @override
  Duration get step => Duration(milliseconds: widget.staggerMs);
  @override
  Duration get duration => Duration(milliseconds: widget.durationMs);
  @override
  Offset get offset => const Offset(0, 0.08);

  @override
  Widget build(BuildContext context) => item(widget.index, widget.child);
}
