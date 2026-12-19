import 'dart:async';
import 'package:lexilingo_app/core/fx/motion_assets.dart';
import 'celebration_widget.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:flutter/material.dart';
import 'package:lottie/lottie.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';

/// Available Lottie animations in the app
enum LottieAnimation {
  /// Welcome animation for login/onboarding
  welcome('animation/Welcome.json'),

  /// Sandy loading animation
  sandyLoading('animation/Sandy Loading.json'),

  /// Confetti celebration
  confetti('animation/Confetti.json'),

  /// Live Love Learn animation
  liveLoveLearn('animation/Live Love Learn.json'),

  /// Pulse loader animation (custom)
  pulseLoader('animation/PulseLoader.json'),

  /// Success checkmark animation (custom)
  successCheck('animation/SuccessCheck.json'),

  /// Spinning dots loader (custom)
  spinningDots('animation/SpinningDots.json'),

  /// Heartbeat animation (custom)
  heartbeat('animation/HeartBeat.json'),

  /// Star burst celebration (custom)
  starBurst('animation/StarBurst.json'),

  /// Level-up orbit celebration (custom)
  levelUpOrbit('animation/LevelUpOrbit.json'),

  /// Fire loop animation (streaks)
  fire('animation/Fire.json'),

  /// Flame loop animation (high streaks)
  flame('animation/Flame.json');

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

  /// Quick constructor for heartbeat
  const LottieAnimationWidget.heartbeat({
    super.key,
    this.width = 60,
    this.height = 60,
    this.fit = BoxFit.contain,
    this.repeat = true,
    this.reverse = false,
    this.controller,
    this.onLoaded,
    this.duration,
  }) : animation = LottieAnimation.heartbeat;

  /// Quick constructor for star burst celebration
  const LottieAnimationWidget.starBurst({
    super.key,
    this.width = 100,
    this.height = 100,
    this.fit = BoxFit.contain,
    this.repeat = false,
    this.reverse = false,
    this.controller,
    this.onLoaded,
    this.duration,
  }) : animation = LottieAnimation.starBurst;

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

  /// Quick constructor for the fire loop (streaks)
  const LottieAnimationWidget.fire({
    super.key,
    this.width = 60,
    this.height = 60,
    this.fit = BoxFit.contain,
    this.repeat = true,
    this.reverse = false,
    this.controller,
    this.onLoaded,
    this.duration,
  }) : animation = LottieAnimation.fire;

  /// Quick constructor for the flame loop (high streaks)
  const LottieAnimationWidget.flame({
    super.key,
    this.width = 60,
    this.height = 60,
    this.fit = BoxFit.contain,
    this.repeat = true,
    this.reverse = false,
    this.controller,
    this.onLoaded,
    this.duration,
  }) : animation = LottieAnimation.flame;

  Widget _placeholder() {
    final sz = Size(width ?? 80, height ?? 80);
    Widget fallback;
    switch (animation) {
      case LottieAnimation.pulseLoader:
      case LottieAnimation.spinningDots:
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
      case LottieAnimation.heartbeat:
        fallback = Icon(
          Icons.favorite_rounded,
          size: sz.shortestSide,
          color: AppColors.error,
        );
      case LottieAnimation.starBurst:
      case LottieAnimation.levelUpOrbit:
        fallback = Icon(
          Icons.star_rounded,
          size: sz.shortestSide,
          color: AppColors.warning,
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

/// Animated Success Dialog
/// Shows a success animation with optional message
class AnimatedSuccessDialog extends StatefulWidget {
  final String? title;
  final String? message;
  final VoidCallback? onDismiss;
  final Duration autoCloseDuration;

  const AnimatedSuccessDialog({
    super.key,
    this.title,
    this.message,
    this.onDismiss,
    this.autoCloseDuration = const Duration(seconds: 2),
  });

  /// Show the dialog
  static Future<void> show(
    BuildContext context, {
    String? title,
    String? message,
    Duration autoCloseDuration = const Duration(seconds: 2),
  }) async {
    MotionAssets.warm(context, [LottieAnimation.successCheck.path]);
    await showDialog(
      context: context,
      barrierDismissible: false,
      builder: (context) => AnimatedSuccessDialog(
        title: title,
        message: message,
        autoCloseDuration: autoCloseDuration,
      ),
    );
  }

  Widget _content(BuildContext context) {
    final title = this.title;
    final message = this.message;
    return Dialog(
      backgroundColor: Colors.transparent,
      child: Container(
        padding: const EdgeInsets.all(24),
        decoration: BoxDecoration(
          color: Theme.of(context).cardColor,
          borderRadius: BorderRadius.circular(AppRadius.lg),
        ),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const LottieAnimationWidget.success(width: 100, height: 100),
            if (title != null) ...[
              const SizedBox(height: 16),
              Text(
                title,
                style: Theme.of(
                  context,
                ).textTheme.titleLarge?.copyWith(fontWeight: FontWeight.bold),
                textAlign: TextAlign.center,
              ),
            ],
            if (message != null) ...[
              const SizedBox(height: 8),
              Text(
                message,
                style: Theme.of(context).textTheme.bodyMedium,
                textAlign: TextAlign.center,
              ),
            ],
          ],
        ),
      ),
    );
  }

  @override
  State<AnimatedSuccessDialog> createState() => _AnimatedSuccessDialogState();
}

class _AnimatedSuccessDialogState extends State<AnimatedSuccessDialog> {
  late final Timer _timer;

  @override
  void initState() {
    super.initState();
    _timer = Timer(widget.autoCloseDuration, () {
      if (mounted && ModalRoute.isCurrentOf(context) == true) {
        Navigator.of(context).pop();
        widget.onDismiss?.call();
      }
    });
  }

  @override
  void dispose() {
    _timer.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => widget._content(context);
}

/// Animated Celebration Overlay
/// Full screen celebration with star burst
class StarBurstOverlay extends StatelessWidget {
  final Widget child;
  final bool showCelebration;
  final VoidCallback? onAnimationComplete;

  const StarBurstOverlay({
    super.key,
    required this.child,
    this.showCelebration = false,
    this.onAnimationComplete,
  });

  @override
  Widget build(BuildContext context) => CelebrationOverlay(
    show: showCelebration,
    duration: const Duration(milliseconds: 1500),
    onComplete: onAnimationComplete,
    effectBuilder: (clock) => Center(
      child: SizedBox.square(
        dimension: 200,
        child: Lottie.asset(
          LottieAnimation.starBurst.path,
          controller: clock,
          repeat: false,
          frameBuilder: (_, child, loaded) =>
              loaded == null ? MotionPulse(clock, color: Colors.amber) : child,
          errorBuilder: (_, _, _) => MotionPulse(clock, color: Colors.amber),
        ),
      ),
    ),
    child: child,
  );
}
