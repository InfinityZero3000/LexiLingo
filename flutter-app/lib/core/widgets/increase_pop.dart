import 'package:flutter/widgets.dart';
import '../fx/fx.dart';

class IncreasePop extends StatefulWidget {
  const IncreasePop({super.key, required this.value, required this.child});

  final int? value;
  final Widget child;

  @override
  State<IncreasePop> createState() => _IncreasePopState();
}

class _IncreasePopState extends State<IncreasePop> {
  int? _increase;

  @override
  void didUpdateWidget(IncreasePop oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.value == widget.value) return;
    final previous = oldWidget.value;
    final current = widget.value;
    _increase = previous != null && current != null && current > previous
        ? current
        : null;
  }

  @override
  Widget build(BuildContext context) =>
      FxPop(eventId: _increase, child: widget.child);
}
