import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/widgets/lottie_loading_widget.dart';
import 'package:lexilingo_app/core/widgets/startup_splash.dart';
import 'package:lottie/lottie.dart';

/// Full-bleed wait screen while a session is being resolved. The web shows the
/// light spinner instead when its own start animation has already left.
class AppSplash extends StatelessWidget {
  const AppSplash({super.key});

  @override
  Widget build(BuildContext context) {
    return ValueListenableBuilder<bool>(
      valueListenable: StartupSplash.covering,
      builder: (_, covered, _) {
        // Hidden behind the cold-start animation: do not run a second one.
        if (covered) return const ColoredBox(color: SplashAnimation.sky);
        return kIsWeb
            ? LoadingScreen(message: 'common.loading'.tr())
            : const SplashAnimation(idleOnly: true);
      },
    );
  }
}

/// Portrait animation on tall viewports, landscape on wide ones. Both keep Lexi
/// and the wordmark centred, so `cover` crops only sky. The intro plays once,
/// then the idle part loops for as long as this is on screen.
class SplashAnimation extends StatefulWidget {
  const SplashAnimation({super.key, this.idleOnly = false, this.onIntroDone});

  final bool idleOnly;

  /// Also called when there is no intro to wait for: reduced motion, or a file
  /// that cannot be read.
  final VoidCallback? onIntroDone;

  static const mobileAsset = 'assets/loading/splash-mobile.json';
  static const desktopAsset = 'assets/loading/splash-desktop.json';
  static const mobileSize = Size(1080, 1920);
  static const desktopSize = Size(1920, 1080);
  static const mobileFallback = 'assets/loading/loading-mobile.jpg';
  static const desktopFallback = 'assets/loading/loading-pc.jpg';

  static const sky = Color(0xFF4FC3F7);

  // The `intro` and `idle` markers in both files, in frames at 60 fps.
  static const totalFrames = 348;
  static const introFrames = 168;
  static const _stillFrame = 215;
  static const total = Duration(milliseconds: 5800);

  @override
  State<SplashAnimation> createState() => _SplashAnimationState();
}

class _SplashAnimationState extends State<SplashAnimation>
    with SingleTickerProviderStateMixin {
  static const _idleStart =
      SplashAnimation.introFrames / SplashAnimation.totalFrames;

  late final AnimationController _controller = AnimationController(
    vsync: this,
    value: widget.idleOnly ? _idleStart : 0,
  );
  bool _started = false;
  bool _introReported = false;

  // Loading, not mounting, starts the clock: a slow read never eats the intro.
  void _start(LottieComposition _) {
    if (_started || !mounted) return;
    _started = true;
    if (MediaQuery.disableAnimationsOf(context)) {
      _controller.value =
          SplashAnimation._stillFrame / SplashAnimation.totalFrames;
      _reportIntroDone();
    } else if (widget.idleOnly) {
      _idle();
    } else {
      _controller
          .animateTo(_idleStart, duration: SplashAnimation.total * _idleStart)
          .whenComplete(_idle);
    }
  }

  void _idle() {
    if (!mounted) return;
    _controller.repeat(
      min: _idleStart,
      max: 1,
      period: SplashAnimation.total * (1 - _idleStart),
    );
    _reportIntroDone();
  }

  void _reportIntroDone() {
    if (_introReported) return;
    _introReported = true;
    // Can be reached while building; the listener is free to setState.
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) widget.onIntroDone?.call();
    });
    WidgetsBinding.instance.ensureVisualUpdate();
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return ColoredBox(
      // The intro opens on white, like the native launch screens before it.
      color: widget.idleOnly ? SplashAnimation.sky : Colors.white,
      child: LayoutBuilder(
        builder: (context, constraints) {
          final portrait = constraints.maxHeight >= constraints.maxWidth;
          return SizedBox.expand(
            child: ExcludeSemantics(
              // Not `Lottie.asset(fit: cover)`: the package scales for cover but
              // never shifts, so a tall phone lost the end of the wordmark.
              child: FittedBox(
                fit: BoxFit.cover,
                clipBehavior: Clip.hardEdge,
                child: SizedBox.fromSize(
                  size: portrait
                      ? SplashAnimation.mobileSize
                      : SplashAnimation.desktopSize,
                  child: Lottie.asset(
                    portrait
                        ? SplashAnimation.mobileAsset
                        : SplashAnimation.desktopAsset,
                    controller: _controller,
                    onLoaded: _start,
                    fit: BoxFit.fill,
                    errorBuilder: (_, _, _) {
                      _reportIntroDone();
                      return Image.asset(
                        portrait
                            ? SplashAnimation.mobileFallback
                            : SplashAnimation.desktopFallback,
                        fit: BoxFit.cover,
                        errorBuilder: (_, _, _) =>
                            const ColoredBox(color: SplashAnimation.sky),
                      );
                    },
                  ),
                ),
              ),
            ),
          );
        },
      ),
    );
  }
}
