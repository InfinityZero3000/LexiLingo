import 'dart:async';

import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/startup/web_splash.dart';
import 'package:lexilingo_app/core/widgets/app_splash.dart';

/// Root of the mobile and desktop apps. `main` shows it with no [app] so the
/// animation runs while services initialise, then again with the app, which
/// signs in, sends its first requests and lays out underneath the animation.
///
/// It leaves once the intro has played and the app has a page to show; the idle
/// part of the animation is seen only when the app needs longer than that.
class StartupSplash extends StatefulWidget {
  const StartupSplash({super.key, this.app, this.onAppMounted});

  final Widget? app;

  /// After the first frame that contains [app]. A post-frame callback in `main`
  /// would fire on a frame of the animation instead, before a navigator exists.
  final VoidCallback? onAppMounted;

  static final ValueNotifier<bool> covering = ValueNotifier(false);
  static final ValueNotifier<bool> _appReady = ValueNotifier(false);

  /// The app knows which page it opens on, and has built it.
  static void markAppReady() {
    _appReady.value = true;
    if (_webHoldTimer != null) _uncoverWeb();
  }

  static Timer? _webHoldTimer;

  /// The web plays the animation in the page itself, from before Flutter is
  /// downloaded (`web/splash.js`). This keeps it up until [markAppReady]; it
  /// does not wait for the intro, since a reload is quicker than that.
  static void coverOnWeb() {
    covering.value = true;
    holdWebSplash();
    _webHoldTimer = Timer(maxCover, _uncoverWeb);
  }

  static void _uncoverWeb() {
    _webHoldTimer?.cancel();
    _webHoldTimer = null;
    covering.value = false;
    releaseWebSplash();
  }

  /// The app is shown after this long even if it never reports ready; it has
  /// its own waiting screen.
  static const maxCover = Duration(seconds: 10);
  static const fade = Duration(milliseconds: 250);

  @visibleForTesting
  static void debugReset() {
    _webHoldTimer?.cancel();
    _webHoldTimer = null;
    covering.value = false;
    _appReady.value = false;
  }

  @override
  State<StartupSplash> createState() => _StartupSplashState();
}

class _StartupSplashState extends State<StartupSplash> {
  bool _introDone = false;
  bool _leaving = false;
  bool _gone = false;
  Timer? _capTimer;

  @override
  void initState() {
    super.initState();
    StartupSplash.covering.value = true;
    StartupSplash._appReady.addListener(_leaveWhenDone);
    if (widget.app != null) _onAppAttached();
  }

  @override
  void didUpdateWidget(StartupSplash old) {
    super.didUpdateWidget(old);
    if (old.app == null && widget.app != null) _onAppAttached();
  }

  void _onAppAttached() {
    _capTimer = Timer(StartupSplash.maxCover, _leave);
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) widget.onAppMounted?.call();
    });
  }

  void _onIntroDone() {
    _introDone = true;
    _leaveWhenDone();
  }

  void _leaveWhenDone() {
    if (_introDone && StartupSplash._appReady.value) _leave();
  }

  void _leave() {
    if (_leaving || !mounted) return;
    _capTimer?.cancel();
    setState(() {
      _leaving = true;
      _gone = MediaQuery.disableAnimationsOf(context);
    });
    StartupSplash.covering.value = false;
  }

  @override
  void dispose() {
    _capTimer?.cancel();
    StartupSplash._appReady.removeListener(_leaveWhenDone);
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final app = widget.app;
    return Stack(
      textDirection: TextDirection.ltr,
      fit: StackFit.expand,
      children: [
        if (app != null)
          ExcludeSemantics(
            key: const ValueKey('app'),
            excluding: !_leaving,
            child: app,
          ),
        if (!_gone)
          IgnorePointer(
            key: const ValueKey('splash'),
            ignoring: _leaving,
            child: AbsorbPointer(
              child: AnimatedOpacity(
                opacity: _leaving ? 0 : 1,
                duration: StartupSplash.fade,
                onEnd: () => setState(() => _gone = true),
                child: RepaintBoundary(
                  child: Semantics(
                    label: 'LexiLingo',
                    textDirection: TextDirection.ltr,
                    child: SplashAnimation(onIntroDone: _onIntroDone),
                  ),
                ),
              ),
            ),
          ),
      ],
    );
  }
}
