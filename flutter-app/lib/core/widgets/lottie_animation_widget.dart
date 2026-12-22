import 'package:flutter/material.dart';
import 'package:lottie/lottie.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';

/// Available Lottie animations in the app
enum LottieAnimation {
  /// Sandy loading animation
  sandyLoading('animation/Sandy Loading.json'),

  /// Confetti celebration
  confetti('animation/Confetti.json'),

  /// Pulse loader animation (custom)
  pulseLoader('animation/PulseLoader.json'),

  /// Success checkmark animation (custom)
  successCheck('animation/SuccessCheck.json');

  final String path;
  const LottieAnimation(this.path);
}

/// Reusable Lottie Animation Widget
/// Easy to use wrapper for all Lottie animations in the app
class LottieAnimationWidget extends StatelessWidget {
  final LottieAnimation animation;
  final double? width;
  final double? height;
  final BoxFit fit;
  final bool repeat;
  final bool reverse;
  final AnimationController? controller;
  final void Function(LottieComposition)? onLoaded;
  final Duration? duration;

  const LottieAnimationWidget({
    super.key,
    required this.animation,
    this.width,
    this.height,
    this.fit = BoxFit.contain,
    this.repeat = true,
    this.reverse = false,
    this.controller,
    this.onLoaded,
    this.duration,
  });

  /// Quick constructor for success checkmark
  const LottieAnimationWidget.success({
    super.key,
    this.width = 80,
    this.height = 80,
    this.fit = BoxFit.contain,
    this.repeat = false,
    this.reverse = false,
    this.controller,
    this.onLoaded,
    this.duration,
  }) : animation = LottieAnimation.successCheck;

  /// Quick constructor for loading
  const LottieAnimationWidget.loading({
    super.key,
    this.width = 80,
    this.height = 80,
    this.fit = BoxFit.contain,
    this.repeat = true,
    this.reverse = false,
    this.controller,
    this.onLoaded,
    this.duration,
  }) : animation = LottieAnimation.sandyLoading;

  /// Quick constructor for pulse loader
  const LottieAnimationWidget.pulse({
    super.key,
    this.width = 60,
    this.height = 60,
    this.fit = BoxFit.contain,
    this.repeat = true,
    this.reverse = false,
    this.controller,
    this.onLoaded,
    this.duration,
  }) : animation = LottieAnimation.pulseLoader;

  Widget _placeholder() {
    final sz = Size(width ?? 80, height ?? 80);
    Widget fallback;
    switch (animation) {
      case LottieAnimation.pulseLoader:
      case LottieAnimation.sandyLoading:
        fallback = Center(
          child: SizedBox(
            width: sz.shortestSide * 0.6,
            height: sz.shortestSide * 0.6,
            child: const CircularProgressIndicator(strokeWidth: 3),
          ),
        );
      case LottieAnimation.successCheck:
        fallback = Icon(
          Icons.check_circle_rounded,
          size: sz.shortestSide,
          color: AppColors.greenSuccess,
        );
      default:
        fallback = const SizedBox.shrink();
    }
    return SizedBox(width: sz.width, height: sz.height, child: fallback);
  }

  @override
  Widget build(BuildContext context) {
    return Lottie.asset(
      animation.path,
      key: ValueKey(animation),
      width: width,
      height: height,
      fit: fit,
      repeat: repeat,
      reverse: reverse,
      controller: controller,
      onLoaded: onLoaded,
      frameRate: const FrameRate(60),
      renderCache: RenderCache.raster,
      frameBuilder: (_, child, loaded) =>
          loaded == null ? _placeholder() : child,
      errorBuilder: (_, _, _) => _placeholder(),
    );
  }
}
