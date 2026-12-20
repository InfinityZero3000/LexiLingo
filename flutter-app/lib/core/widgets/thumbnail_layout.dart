import 'package:flutter/material.dart';

/// Decode close to the laid-out width. A small set of pixel sizes lets
/// nearby card widths share cached images. Leave height to the codec so
/// portrait covers and landscape banners keep their source aspect ratio.
class ThumbnailLayout extends StatelessWidget {
  const ThumbnailLayout({super.key, required this.builder});

  final Widget Function(int? cacheWidth) builder;

  static int? decodeWidth(BuildContext context, double width) {
    if (!width.isFinite || width <= 0) return null;
    final pixels = width * MediaQuery.devicePixelRatioOf(context);
    return ((pixels / 64).ceil() * 64).clamp(64, 2048);
  }

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, constraints) =>
        builder(decodeWidth(context, constraints.maxWidth)),
  );
}
