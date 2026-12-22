part of 'fx.dart';

enum FxKind { micro, reward, milestone }
enum FxHaptic { reward, wrongAnswer }
enum FxTone {
  primary,
  success,
  warning,
  error;
  Color resolve(BuildContext context) => switch (this) {
    FxTone.primary => Theme.of(context).colorScheme.primary,
    FxTone.success => context.status.success,
    FxTone.warning => context.status.warning,
    FxTone.error => Theme.of(context).colorScheme.error,
  };
}

abstract final class FxPolicy {
  static bool reduced(BuildContext context) => MediaQuery.disableAnimationsOf(context);
  static bool get isLite => FxFrameMonitor.instance.isLite;
  static int particleCap(FxKind kind, {bool reduced = false, bool? lite}) {
    if (reduced) return 0;
    final low = lite ?? isLite;
    return switch (kind) {
      FxKind.micro => low ? 4 : 6,
      FxKind.reward => low ? 6 : 12,
      FxKind.milestone => low ? 10 : 24,
    };
  }
  static double density(BuildContext context) => (MediaQuery.sizeOf(context).width / 400).clamp(.7, 1.0).toDouble();
  static void haptic(FxHaptic kind) {
    if (
      !kIsWeb && (
        defaultTargetPlatform == TargetPlatform.android || defaultTargetPlatform == TargetPlatform.iOS
      )
    ) {
      unawaited(HapticFeedback.lightImpact());
    }
  }
}

class FxFrameMonitor {
  FxFrameMonitor({Duration Function()? now}) : _now = now ?? _elapsed;
  static final instance = FxFrameMonitor();
  // Starting an effect decodes art and can drop a frame or two on any device;
  // only a sustained run means the device cannot keep up.
  static const slowFrameLimit = 5;
  static final _watch = Stopwatch()..start();
  static Duration _elapsed() => _watch.elapsed;
  final Duration Function() _now;
  final _active = <Object, ModalRoute<dynamic>?>{};
  int get activeEffects => _active.length;
  Duration _liteUntil = Duration.zero;
  bool get isLite => _now() < _liteUntil;
  int _window = 0;
  double _hz = 60;

  VoidCallback begin(BuildContext context) {
    final token = Object();
    _hz = View.of(context).display.refreshRate;
    _active[token] = ModalRoute.of(context);
    if (activeEffects == 1) WidgetsBinding.instance.addTimingsCallback(_frames);
    return () {
      if (!_active.containsKey(token)) return;
      _active.remove(token);
      if (activeEffects == 0) WidgetsBinding.instance.removeTimingsCallback(_frames);
    };
  }

  void _frames(List<FrameTiming> frames) {
    // Debug frame times are not representative; lite mode there hid every
    // Lottie behind its static fallback while the app was being tried out.
    if (kDebugMode) return;
    if (
      !_active.values.any(
        (r) => r == null || (
          r.isCurrent && r.animation?.isAnimating != true && r.secondaryAnimation?.isAnimating != true
        )
      )
    ) {
      return;
    }
    record(frames, refreshRate: _hz);
  }

  @visibleForTesting
  void record(Iterable<FrameTiming> frames, {required double refreshRate}) {
    // A 90/120 Hz screen that falls back to 60 fps still looks smooth.
    final hz = refreshRate > 0 && refreshRate < 60 ? refreshRate : 60;
    final budget = (Duration.microsecondsPerSecond / hz).round();
    for (final frame in frames) {
      if (isLite) break;
      final slow = frame.buildDuration.inMicroseconds > budget || frame.rasterDuration.inMicroseconds > budget;
      _window = ((_window << 1) | (slow ? 1 : 0)) & 0xfff;
      var slowFrames = 0;
      for (var bits = _window; bits != 0; bits &= bits - 1) {
        slowFrames++;
      }
      if (slowFrames >= slowFrameLimit) {
        _liteUntil = _now() + const Duration(seconds: 8);
        _window = 0;
      }
    }
  }
}

int _seed(Object id) {
  var hash = 0x811c9dc5;
  for (final byte in utf8.encode(id.toString())) {
    hash ^= byte;
    // Split the multiplier to keep intermediate integers exact on web.
    hash = ((hash * 0x193) + (hash << 24)).toUnsigned(32);
  }
  return hash;
}
