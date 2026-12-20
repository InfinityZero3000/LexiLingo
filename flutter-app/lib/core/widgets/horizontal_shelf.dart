import 'dart:ui' show PointerDeviceKind;
import 'package:flutter/widgets.dart';

/// Make horizontal shelves draggable with a mouse as well as touch and
/// trackpad. Keep this local to the shelf so text selection in the rest
/// of the page and native scrolling in vertical lists are unaffected.
class HorizontalShelf extends StatelessWidget {
  const HorizontalShelf({super.key, required this.child});
  final Widget child;

  @override
  Widget build(BuildContext context) {
    final behavior = ScrollConfiguration.of(context);
    return ScrollConfiguration(
      behavior: behavior.copyWith(
        dragDevices: {...behavior.dragDevices, PointerDeviceKind.mouse},
      ),
      child: child,
    );
  }
}
