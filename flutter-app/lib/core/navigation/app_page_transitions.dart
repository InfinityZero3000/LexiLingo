import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';

/// Browsers use a short fade rather than moving two full pages horizontally.
/// Native builds retain platform back gestures and predictive-back transitions.
abstract final class AppPageTransitions {
  static PageTransitionsTheme theme({bool isWeb = kIsWeb}) => isWeb
      ? PageTransitionsTheme(
          builders: {
            for (final platform in TargetPlatform.values)
              platform: const WebPageTransitionsBuilder(),
          },
        )
      : const PageTransitionsTheme();
}

class WebPageTransitionsBuilder extends PageTransitionsBuilder {
  const WebPageTransitionsBuilder();

  @override
  Duration get transitionDuration => const Duration(milliseconds: 180);

  @override
  Duration get reverseTransitionDuration => const Duration(milliseconds: 140);

  @override
  Widget buildTransitions<T>(
    PageRoute<T> route,
    BuildContext context,
    Animation<double> animation,
    Animation<double> secondaryAnimation,
    Widget child,
  ) {
    if (MediaQuery.disableAnimationsOf(context)) return child;
    return FadeTransition(opacity: animation, child: child);
  }
}
