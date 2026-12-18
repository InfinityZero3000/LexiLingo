import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/shop_item_icon.dart';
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
String powerUpDisplayName(
  String itemType, {
  String? fallbackName,
  Map<String, dynamic> effects = const {},
}) {
  if (itemType == 'score_multiplier' && effects['multiplier'] == 3) {
    return powerUpActivationLabel(itemType, effects);
  }
  final key = 'games.powerUpNames.$itemType';
  final translated = key.tr();
  if (translated != key) return translated;
  return fallbackName ?? itemType;
}

/// Localized one-line description for the quick-buy sheet.
String powerUpShortDescription(
  String itemType, {
  String? fallbackDescription,
  Map<String, dynamic> effects = const {},
}) {
  // The catalog's default descriptions include specific numbers. Use the
  // localized effect instead when a shop variant changes those numbers.
  if (itemType == 'lucky_clover' && effects['chance'] is num) {
    final chance = effects['chance'] as num;
    if (chance.isFinite) {
      return 'shop.luckyCloverDescription'.tr(
        namedArgs: {'chance': '${(chance * 100).round()}'},
      );
    }
  }
  final customAmount = switch (itemType) {
    'time_freeze' => (effects['seconds'] ?? 10) != 10,
    'extra_time' => (effects['seconds'] ?? 20) != 20,
    'extra_heart' => (effects['lives'] ?? 1) != 1,
    'score_multiplier' => (effects['multiplier'] ?? 2) != 2,
    _ => false,
  };
  if (customAmount) return powerUpActivationLabel(itemType, effects);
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
      if (effects['lives'] case num lives when lives > 1) {
        return '+${lives.toInt()} ♥';
      }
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
      asset: shopItemAsset(type, data),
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
class _StageState extends State<_Stage> with TickerProviderStateMixin {
  AnimationController? _clock;
  Animation<double>? _flight;
  Animation<double>? _banner;
  VoidCallback? _endMonitor;
  Rect _bounds = Rect.zero;
  int _sparks = 0;
  int _generation = 0;
  String? _text;
  String? _type;
  String? _asset;
  Offset _from = Offset.zero;
  Offset _to = Offset.zero;
  bool _ending = false;
  bool _bannerBelow = true;
  bool _lite = false;
  DateTime? _last;
  bool _moving = false;

  Offset? _position(GlobalKey key) {
    final box = key.currentContext?.findRenderObject();
    if (box is! RenderBox || !box.attached || !box.hasSize) return null;
    final point = box.localToGlobal(box.size.center(Offset.zero));
    return point.isFinite ? point : null;
  }

  void _stopFlight() {
    _endMonitor?.call();
    _endMonitor = null;
    _moving = false;
  }

  void _stopClock() {
    _clock?.dispose();
    _clock = null;
    _flight = null;
    _banner = null;
    _stopFlight();
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (FxPolicy.reduced(context)) {
      _stopFlight();
      _banner = null;
      if (_ending) clear();
    }
  }

  void clear() {
    _generation++;
    _clock?.stop();
    _stopFlight();
    if (_type != null) {
      setState(() {
        _type = null;
        _text = null;
      });
    }
  }

  void _tick() {
    if (_clock!.isCompleted) {
      clear();
    } else if (_moving && _flight!.value >= 1) {
      setState(_stopFlight);
    }
  }

  void expire(String type, GlobalKey key) {
    if (_moving || FxPolicy.reduced(context)) return;
    final point = _position(key);
    if (point != null && (_type == null || _type == type)) {
      play(type, key, null, point);
    }
  }

  void play(
    String type,
    GlobalKey key,
    String? label,
    Offset? origin, {
    String? asset,
  }) {
    if (ModalRoute.isCurrentOf(context) == false) return;
    clear();
    final generation = _generation;
    final ending = label == null;
    if (!ending) FxPolicy.haptic(FxHaptic.reward);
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
      _bannerBelow = _to.dy < size.height * .5;
      _ending = ending;
      _lite = rapid || FxPolicy.isLite;
      _asset = _lite || ending ? null : asset;
      _moving = !FxPolicy.reduced(context);
      if (!_moving && ending) return;
      final flightMs = ending ? 380 : (rapid ? 460 : 720);
      final totalMs = label == null
          ? flightMs
          : (label.length > 28 ? 2200 : 1350);
      _clock?.dispose();
      final clock = _clock =
          AnimationController(
            vsync: this,
            animationBehavior: AnimationBehavior.preserve,
          )..addListener(() {
            if (_generation == generation) _tick();
          });
      clock.duration = Duration(milliseconds: totalMs);
      if (_moving) {
        _sparks =
            (FxPolicy.particleCap(FxKind.reward, lite: _lite) *
                    FxPolicy.density(context))
                .round();
        _bounds = Rect.fromPoints(_from, _to)
            .inflate(AppSpacing.xxl * 3 + AppSpacing.lg)
            .intersect(Offset.zero & size);
        _flight = clock.drive(
          CurveTween(curve: Interval(0, flightMs / totalMs)),
        );
        _banner = clock.drive(CurveTween(curve: Interval(0, 240 / totalMs)));
        _endMonitor = FxFrameMonitor.instance.begin(context);
      } else {
        _banner = null;
      }
      clock.forward();
      setState(() {
        _type = type;
        _text = label;
      });
    });
    WidgetsBinding.instance.ensureVisualUpdate();
  }

  @override
  void dispose() {
    _generation++;
    _stopClock();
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
        if (visible && _text != null && FxPolicy.reduced(context))
          Listener(
            behavior: HitTestBehavior.translucent,
            onPointerDown: (_) => clear(),
          ),
        if (visible && _moving)
          Positioned.fromRect(
            rect: _bounds,
            child: IgnorePointer(
              child: RepaintBoundary(
                child: CustomPaint(
                  painter: _FlightPainter(
                    _flight!,
                    type,
                    accent,
                    ink,
                    _from - _bounds.topLeft,
                    _to - _bounds.topLeft,
                    _ending,
                    _lite,
                    _sparks,
                    _asset != null,
                  ),
                  child: _asset == null
                      ? null
                      : _FlyingItem(
                          clock: _flight!,
                          type: type,
                          asset: _asset!,
                          from: _from - _bounds.topLeft,
                          to: _to - _bounds.topLeft,
                        ),
                ),
              ),
            ),
          ),
        if (visible && _text != null)
          IgnorePointer(
            child: SafeArea(
              child: Align(
                alignment: _bannerBelow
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
                      child: FxPop(
                        eventId: 'use:$type:$_generation',
                        animateInitial: true,
                        timeline: _banner,
                        child: DecoratedBox(
                          decoration: BoxDecoration(
                            color: accent,
                            borderRadius: AppRadius.pillAll,
                          ),
                          child: Padding(
                            padding: const EdgeInsets.symmetric(
                              horizontal: AppSpacing.lg,
                              vertical: AppSpacing.sm,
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

/// Decode the same cached icon as the tray once, outside the frame builder.
class _FlyingItem extends StatelessWidget {
  const _FlyingItem({
    required this.clock,
    required this.type,
    required this.asset,
    required this.from,
    required this.to,
  });
  final Animation<double> clock;
  final String type, asset;
  final Offset from, to;

  @override
  Widget build(BuildContext context) {
    const side = 52.0;
    return Align(
      alignment: Alignment.topLeft,
      child: AnimatedBuilder(
        animation: clock,
        child: Image.asset(
          asset,
          width: side,
          height: side,
          excludeFromSemantics: true,
          errorBuilder: (_, _, _) => SizedBox.square(
            dimension: side,
            child: CustomPaint(
              painter: PowerUpGlyph(type, powerUpAccentColor(type)),
            ),
          ),
        ),
        builder: (_, child) {
          final pose = powerUpPose(type, from, to, clock.value);
          return Transform.translate(
            offset: pose.center - const Offset(side / 2, side / 2),
            child: Transform.rotate(
              angle: pose.angle,
              child: Transform.scale(
                scale: pose.scale,
                child: Opacity(opacity: pose.opacity, child: child),
              ),
            ),
          );
        },
      ),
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
    this.sparks,
    this.hasSprite,
  ) : super(repaint: clock);
  final Animation<double> clock;
  final String type;
  final Color accent, ink;
  final Offset from, to;
  final bool ending, lite, hasSprite;
  final int sparks;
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
    sparks: sparks,
    hasSprite: hasSprite,
  );
  @override
  bool shouldRepaint(_FlightPainter old) =>
      clock != old.clock ||
      type != old.type ||
      accent != old.accent ||
      ink != old.ink ||
      from != old.from ||
      to != old.to ||
      ending != old.ending ||
      lite != old.lite ||
      hasSprite != old.hasSprite ||
      sparks != old.sparks;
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
