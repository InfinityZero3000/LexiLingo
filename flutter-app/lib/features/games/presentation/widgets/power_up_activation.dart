import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/widgets/game_icon.dart';

/// What the burst says for each power-up, from the effect the server applied.
String powerUpActivationLabel(String itemType, Map<String, dynamic> effects) {
  String arg(String key, Object fallback) => '${effects[key] ?? fallback}';
  return switch (itemType) {
    'time_freeze' => 'games.fx.timeFreeze'.tr(
      namedArgs: {'seconds': arg('seconds', 10)},
    ),
    'extra_time' => 'games.fx.extraTime'.tr(
      namedArgs: {'seconds': arg('seconds', 20)},
    ),
    'extra_heart' => 'games.fx.extraHeart'.tr(
      namedArgs: {'lives': arg('lives', 1)},
    ),
    'score_multiplier' => 'games.fx.xpMultiplier'.tr(
      namedArgs: {'multiplier': arg('multiplier', 2)},
    ),
    _ => 'games.fx.$itemType'.tr(),
  };
}

/// Plays the "power-up used" burst over the screen: the item's icon pops,
/// rises and fades with a one-line caption, plus a haptic tap. With reduced
/// motion only the haptic remains; the game's own state change still shows.
void showPowerUpActivation(
  BuildContext context,
  String itemType,
  Map<String, dynamic> effects,
) {
  HapticFeedback.mediumImpact();
  if (MediaQuery.maybeDisableAnimationsOf(context) ?? false) return;
  final overlay = Overlay.maybeOf(context);
  final icon = gamePowerUpIcons[itemType];
  if (overlay == null || icon == null) return;
  late final OverlayEntry entry;
  entry = OverlayEntry(
    builder: (_) => _PowerUpBurst(
      icon: icon,
      label: powerUpActivationLabel(itemType, effects),
      onDone: entry.remove,
    ),
  );
  overlay.insert(entry);
}

class _PowerUpBurst extends StatefulWidget {
  const _PowerUpBurst({
    required this.icon,
    required this.label,
    required this.onDone,
  });

  final GameIcon icon;
  final String label;
  final VoidCallback onDone;

  @override
  State<_PowerUpBurst> createState() => _PowerUpBurstState();
}

class _PowerUpBurstState extends State<_PowerUpBurst>
    with SingleTickerProviderStateMixin {
  late final AnimationController _controller = AnimationController(
    vsync: this,
    duration: const Duration(milliseconds: 900),
  )..forward().whenComplete(widget.onDone);

  // Pop in past full size, settle, then hold while it rises and fades.
  late final Animation<double> _scale = TweenSequence([
    TweenSequenceItem(
      tween: Tween(
        begin: 0.6,
        end: 1.2,
      ).chain(CurveTween(curve: Curves.easeOut)),
      weight: 25,
    ),
    TweenSequenceItem(
      tween: Tween(
        begin: 1.2,
        end: 1.0,
      ).chain(CurveTween(curve: Curves.easeInOut)),
      weight: 15,
    ),
    TweenSequenceItem(tween: ConstantTween(1.0), weight: 60),
  ]).animate(_controller);

  late final Animation<double> _opacity = TweenSequence([
    TweenSequenceItem(tween: Tween(begin: 0.0, end: 1.0), weight: 15),
    TweenSequenceItem(tween: ConstantTween(1.0), weight: 55),
    TweenSequenceItem(tween: Tween(begin: 1.0, end: 0.0), weight: 30),
  ]).animate(_controller);

  late final Animation<double> _rise = CurvedAnimation(
    parent: _controller,
    curve: const Interval(0.55, 1, curve: Curves.easeIn),
  );

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return IgnorePointer(
      child: Center(
        child: AnimatedBuilder(
          animation: _controller,
          builder: (_, child) => Opacity(
            opacity: _opacity.value,
            child: Transform.translate(
              offset: Offset(0, -48 * _rise.value),
              child: Transform.scale(scale: _scale.value, child: child),
            ),
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Container(
                padding: const EdgeInsets.all(AppSpacing.lg),
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  color: AppColors.purple.withValues(alpha: 0.18),
                  boxShadow: [
                    BoxShadow(
                      color: AppColors.purple.withValues(alpha: 0.35),
                      blurRadius: 32,
                    ),
                  ],
                ),
                child: AppGameIcon(widget.icon, size: 64),
              ),
              const SizedBox(height: AppSpacing.md),
              Material(
                color: AppColors.purple,
                borderRadius: AppRadius.pillAll,
                child: Padding(
                  padding: const EdgeInsets.symmetric(
                    horizontal: AppSpacing.lg,
                    vertical: AppSpacing.sm,
                  ),
                  child: Text(
                    widget.label,
                    style: theme.textTheme.titleSmall?.copyWith(
                      color: AppColors.textInverted,
                      fontWeight: FontWeight.w800,
                    ),
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
