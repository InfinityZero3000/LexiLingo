import 'dart:async';
import 'dart:ui' show FrameTiming;

import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'power_up_art.dart';

/// Signature accent color for each power-up item type.
Color powerUpAccentColor(String itemType, {bool isDark = false}) {
  return switch (itemType) {
    'time_freeze' => isDark ? const Color(0xFF22D3EE) : const Color(0xFF0891B2),
    'extra_time' => isDark ? const Color(0xFF34D399) : const Color(0xFF059669),
    'skip_token' => AppColorRoles.accent(AppColors.purple, isDark),
    'reveal_hint' => isDark ? const Color(0xFFFBBF24) : const Color(0xFFD97706),
    'translate_hint' => AppColorRoles.primary(isDark),
    'mistake_shield' =>
      isDark ? const Color(0xFF38BDF8) : const Color(0xFF0284C7),
    'extra_heart' => isDark ? const Color(0xFFFB7185) : AppColors.errorBright,
    'lucky_clover' =>
      isDark ? AppColors.successNeon : AppColors.greenSuccessBright,
    'score_multiplier' => AppColorRoles.accent(AppColors.orange, isDark),
    'pair_swap' => AppColorRoles.accent(AppColors.pink, isDark),
    _ => AppColorRoles.accent(AppColors.purple, isDark),
  };
}

/// Localized short title, falling back to the shop's own item name.
String powerUpDisplayName(String itemType, {String? fallbackName}) {
  final key = 'games.powerUpNames.$itemType';
  final translated = key.tr();
  if (translated != key) return translated;
  return fallbackName ?? itemType;
}

/// Localized one-line description for the quick-buy sheet.
String powerUpShortDescription(String itemType, {String? fallbackDescription}) {
  final key = 'games.powerUpDescs.$itemType';
  final translated = key.tr();
  if (translated != key) return translated;
  return fallbackDescription ?? '';
}

/// What the burst says for each power-up, from the effect the server applied.
String powerUpActivationLabel(String itemType, Map<String, dynamic> effects) {
  String arg(String key, Object fallback) => '${effects[key] ?? fallback}';
  switch (itemType) {
    case 'time_freeze':
      return 'games.fx.timeFreeze'.tr(
        namedArgs: {'seconds': arg('seconds', 10)},
      );
    case 'extra_time':
      return 'games.fx.extraTime'.tr(
        namedArgs: {'seconds': arg('seconds', 20)},
      );
    case 'extra_heart':
      return 'games.fx.extraHeart'.tr(namedArgs: {'lives': arg('lives', 1)});
    case 'score_multiplier':
      return 'games.fx.xpMultiplier'.tr(
        namedArgs: {'multiplier': arg('multiplier', 2)},
      );
    case 'translate_hint':
      final trText = (effects['translation'] as String?)?.trim();
      final base = 'games.fx.$itemType'.tr();
      return (trText != null && trText.isNotEmpty) ? '$base: $trText' : base;
    case 'reveal_hint':
      if (effects['eliminate'] case final List options) {
        return "${'games.fx.reveal_hint'.tr()} · −${options.toSet().length}";
      }
      final letter = ((effects['reveal'] as Map?)?['letter'] as String?)
          ?.trim();
      final base = 'games.fx.$itemType'.tr();
      return (letter != null && letter.isNotEmpty) ? '$base: $letter' : base;
    case 'pair_swap':
      final match = ((effects['pair'] as Map?)?['match_text'] as String?)
          ?.trim();
      final base = 'games.fx.$itemType'.tr();
      return (match != null && match.isNotEmpty) ? '$base: $match' : base;
    default:
      return 'games.fx.$itemType'.tr();
  }
}

/// Compare both contrast ratios instead of using the theme brightness heuristic.
Color powerUpInk(Color background) => background.computeLuminance() > .17913
    ? const Color(0xff000000)
    : const Color(0xffffffff);

/// One set per game. Keys stay stable through inventory refreshes and rebuilds.
class PowerUpEffects {
  final _stage = GlobalKey<_StageState>();
  final clock = GlobalKey();
  final lives = GlobalKey();
  final answer = GlobalKey();
  final translation = GlobalKey();
  final multiplier = GlobalKey();
  final protection = GlobalKey();
  final progress = GlobalKey();

  GlobalKey _target(String type) => switch (type) {
    'extra_time' || 'time_freeze' => clock,
    'extra_heart' => lives,
    'translate_hint' => translation,
    'score_multiplier' => multiplier,
    'mistake_shield' || 'lucky_clover' => protection,
    'pair_swap' => progress,
    _ => answer,
  };

  Widget wrap(Widget child) => _Stage(key: _stage, child: child);
  void activate(String type, Map<String, dynamic> data, Offset? from) {
    _stage.currentState?.play(
      type,
      _target(type),
      powerUpActivationLabel(type, data),
      from,
    );
  }

  void expire(String type) => _stage.currentState?.expire(type, _target(type));
  void reset() => _stage.currentState?.clear();
}

class _Stage extends StatefulWidget {
  const _Stage({required super.key, required this.child});
  final Widget child;
  @override
  State<_Stage> createState() => _StageState();
}

/// Only the newest visual survives. Gameplay never waits on the clock and
/// pending layout callbacks cannot resurrect a previous question's effect.
class _StageState extends State<_Stage> with SingleTickerProviderStateMixin {
  late final AnimationController _clock;
  DateTime? _liteUntil;
  Rect _bounds = Rect.zero;

  @override
  void initState() {
    super.initState();
    _clock = AnimationController(vsync: this);
    WidgetsBinding.instance.addTimingsCallback(_watchFrames);
  }

  // Only sample active flights. Reduce the next burst after repeated
  // slow raster frames; don't change particle count halfway through a flight.
  void _watchFrames(List<FrameTiming> frames) {
    if (_lite ||
        _last == null ||
        DateTime.now().difference(_last!) > const Duration(milliseconds: 1500))
      return;
    if (frames
            .where((f) => f.rasterDuration.inMicroseconds > 16667)
            .take(2)
            .length ==
        2) {
      _liteUntil = DateTime.now().add(const Duration(seconds: 8));
    }
  }

  Timer? _hide;
  int _generation = 0;
  String? _text;
  String? _type;
  Offset _from = Offset.zero;
  Offset _to = Offset.zero;
  bool _ending = false;
  bool _lite = false;
  DateTime? _last;
  bool _moving = false;

  Offset? _position(GlobalKey key) {
    final box = key.currentContext?.findRenderObject();
    if (box is! RenderBox || !box.attached || !box.hasSize) return null;
    final point = box.localToGlobal(box.size.center(Offset.zero));
    return point.isFinite ? point : null;
  }

  void clear() {
    _generation++;
    _hide?.cancel();
    _clock.stop();
    if (_type != null) {
      setState(() {
        _type = null;
        _text = null;
        _moving = false;
      });
    }
  }

  void expire(String type, GlobalKey key) {
    if (_clock.isAnimating || MediaQuery.disableAnimationsOf(context)) return;
    final point = _position(key);
    if (point != null && (_type == null || _type == type))
      play(type, key, null, point);
  }

  void play(String type, GlobalKey key, String? label, Offset? origin) {
    if (ModalRoute.isCurrentOf(context) == false) return;
    clear();
    final generation = _generation;
    final ending = label == null;
    if (!ending) unawaited(HapticFeedback.lightImpact());
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted ||
          generation != _generation ||
          ModalRoute.isCurrentOf(context) == false) {
        return;
      }
      final box = context.findRenderObject();
      if (box is! RenderBox || !box.hasSize || box.size.isEmpty) return;
      final now = DateTime.now();
      final rapid =
          _last != null &&
          now.difference(_last!) < const Duration(milliseconds: 550);
      _last = now;
      final size = box.size;
      final target = ending ? origin : _position(key);
      final point = target == null ? null : box.globalToLocal(target);
      final fallback = Offset(size.width * .5, size.height * .37);
      _to = point != null && (Offset.zero & size).contains(point)
          ? point
          : fallback;
      _from = origin == null ? fallback : box.globalToLocal(origin);
      if (!_from.isFinite) _from = fallback;
      _ending = ending;
      _lite =
          rapid ||
          size.shortestSide < 360 ||
          (_liteUntil?.isAfter(now) ?? false);
      // 112 px encloses the longest spark and the curved flight.
      _bounds = Rect.fromPoints(
        _from,
        _to,
      ).inflate(112).intersect(Offset.zero & size);
      _moving = !MediaQuery.disableAnimationsOf(context);
      setState(() {
        _type = type;
        _text = label;
      });
      if (_moving) {
        _clock.duration = Duration(
          milliseconds: ending
              ? 380
              : rapid
              ? 460
              : 720,
        );
        _clock.forward(from: 0).whenCompleteOrCancel(() {
          if (!mounted || generation != _generation) return;
          if (ending) {
            clear();
          } else {
            setState(() => _moving = false);
          }
        });
      }
      if (label != null) {
        _hide = Timer(
          Duration(milliseconds: label.length > 28 ? 2200 : 1350),
          clear,
        );
      } else if (!_moving) {
        clear();
      }
    });
    WidgetsBinding.instance.ensureVisualUpdate();
  }

  @override
  void dispose() {
    _generation++;
    _hide?.cancel();
    WidgetsBinding.instance.removeTimingsCallback(_watchFrames);
    _clock.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final type = _type;
    final visible = type != null && ModalRoute.isCurrentOf(context) != false;
    final accent = powerUpAccentColor(
      type ?? '',
      isDark: Theme.of(context).brightness == Brightness.dark,
    );
    final ink = powerUpInk(accent);
    return Stack(
      fit: StackFit.expand,
      children: [
        widget.child,
        if (visible && _moving && !MediaQuery.disableAnimationsOf(context))
          Positioned.fromRect(
            rect: _bounds,
            child: IgnorePointer(
              child: RepaintBoundary(
                child: CustomPaint(
                  painter: _FlightPainter(
                    _clock,
                    type,
                    accent,
                    ink,
                    _from - _bounds.topLeft,
                    _to - _bounds.topLeft,
                    _ending,
                    _lite,
                  ),
                ),
              ),
            ),
          ),
        if (visible && _text != null)
          IgnorePointer(
            child: SafeArea(
              child: Align(
                alignment: _to.dy < MediaQuery.sizeOf(context).height * .45
                    ? const Alignment(0, .65)
                    : const Alignment(0, -.65),
                child: FractionallySizedBox(
                  widthFactor: .86,
                  child: Center(
                    heightFactor: 1,
                    child: Semantics(
                      liveRegion: true,
                      label: _text,
                      excludeSemantics: true,
                      child: TweenAnimationBuilder<double>(
                        key: ValueKey(_generation),
                        tween: Tween(
                          begin: MediaQuery.disableAnimationsOf(context)
                              ? 1.0
                              : 0.0,
                          end: 1.0,
                        ),
                        duration: const Duration(milliseconds: 145),
                        curve: Curves.easeOutCubic,
                        builder: (_, value, child) => Transform.translate(
                          offset: Offset(0, 10 * (1 - value)),
                          child: Opacity(opacity: value, child: child),
                        ),
                        child: DecoratedBox(
                          decoration: BoxDecoration(
                            color: accent,
                            borderRadius: AppRadius.pillAll,
                          ),
                          child: Padding(
                            padding: const EdgeInsets.symmetric(
                              horizontal: 16,
                              vertical: 8,
                            ),
                            child: Text(
                              _text!,
                              maxLines: 2,
                              overflow: TextOverflow.ellipsis,
                              textAlign: TextAlign.center,
                              style: Theme.of(context).textTheme.titleSmall
                                  ?.copyWith(
                                    color: ink,
                                    fontWeight: FontWeight.w800,
                                    decoration: TextDecoration.none,
                                  ),
                            ),
                          ),
                        ),
                      ),
                    ),
                  ),
                ),
              ),
            ),
          ),
      ],
    );
  }
}

class _FlightPainter extends CustomPainter {
  _FlightPainter(
    this.clock,
    this.type,
    this.accent,
    this.ink,
    this.from,
    this.to,
    this.ending,
    this.lite,
  ) : super(repaint: clock);
  final Animation<double> clock;
  final String type;
  final Color accent, ink;
  final Offset from, to;
  final bool ending, lite;
  @override
  void paint(Canvas canvas, Size size) => drawPowerUpFlight(
    canvas,
    type,
    accent,
    ink,
    from,
    to,
    clock.value,
    ending: ending,
    lite: lite,
  );
  @override
  bool shouldRepaint(_FlightPainter old) => true;
}

class PowerUpGlyph extends CustomPainter {
  const PowerUpGlyph(this.type, this.ink);
  final String type;
  final Color ink;
  @override
  void paint(Canvas canvas, Size size) {
    canvas.save();
    canvas.translate(size.width / 2, size.height / 2);
    canvas.scale(size.shortestSide / 48);
    drawPowerUp(canvas, type, ink, 0);
    canvas.restore();
  }

  @override
  bool shouldRepaint(PowerUpGlyph old) => old.type != type || old.ink != ink;
}
