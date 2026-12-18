part of 'fx.dart';

enum FxMilestonePriority {
  session(1),
  questBonus(1),
  achievement(2),
  streak(3);
  const FxMilestonePriority(this.level);
  final int level;
}

class FxMilestoneScope extends StatefulWidget {
  const FxMilestoneScope({super.key, required this.child});
  final Widget child;
  static FxMilestoneScopeState? maybeOf(BuildContext context) => context.findAncestorStateOfType<FxMilestoneScopeState>();
  static FxMilestoneScopeState of(BuildContext context) => maybeOf(context)!;

  @override
  FxMilestoneScopeState createState() => FxMilestoneScopeState();
}

class FxMilestoneScopeState extends State<FxMilestoneScope> {
  FxMilestoneLease? _current;
  FxMilestoneLease? tryClaim(FxMilestonePriority priority) {
    if ((_current?.priority.level ?? 0) >= priority.level) return null;
    _current?.release();
    return _current = FxMilestoneLease._(this, priority);
  }

  @override
  Widget build(BuildContext context) => widget.child;

  @override
  void dispose() {
    _current?.release();
    super.dispose();
  }
}

class FxMilestoneLease extends ChangeNotifier {
  FxMilestoneLease._(this._scope, this.priority);
  final FxMilestonePriority priority;
  final FxMilestoneScopeState _scope;
  bool get isActive => _scope._current == this;
  void release() {
    if (!isActive) return;
    _scope._current = null;
    notifyListeners();
  }
}
