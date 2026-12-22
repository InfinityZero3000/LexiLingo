import 'package:flutter/material.dart';
import 'package:lottie/lottie.dart';

/// The app's loading animation, for a wait with no layout to preview.
/// Fills a tightly sized parent (a button icon slot), otherwise [size].
class AppLoader extends StatelessWidget {
  const AppLoader({super.key, this.size = 48});

  final double size;

  // The artwork leaves a wide empty margin, unreadable at button size.
  static const _artworkScale = 1.35;

  @override
  Widget build(BuildContext context) => SizedBox.square(
    dimension: size,
    child: Transform.scale(
      scale: _artworkScale,
      child: Lottie.asset(
        'animation/Sandy Loading.json',
        fit: BoxFit.contain,
        errorBuilder: (_, _, _) =>
            const CircularProgressIndicator(strokeWidth: 2),
      ),
    ),
  );
}
