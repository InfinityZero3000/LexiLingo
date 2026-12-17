import 'dart:math' as math;
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter/semantics.dart';
import 'package:flutter/services.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/widgets/game_icon.dart';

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
    'extra_heart' =>
      isDark ? const Color(0xFFFB7185) : AppColors.errorBright,
    'lucky_clover' =>
      isDark ? AppColors.successNeon : AppColors.greenSuccessBright,
    'score_multiplier' => AppColorRoles.accent(AppColors.orange, isDark),
    'pair_swap' => AppColorRoles.accent(AppColors.pink, isDark),
    _ => AppColorRoles.accent(AppColors.purple, isDark),
  };
}

/// Localized short display title for each in-game power-up type.
String powerUpDisplayName(String itemType, {String? fallbackName}) {
  if (fallbackName != null && fallbackName.trim().isNotEmpty) {
    return fallbackName;
  }
  final key = 'games.powerUpNames.$itemType';
  final translated = key.tr();
  if (translated != key) return translated;
  return switch (itemType) {
    'time_freeze' => 'Time Freeze',
    'extra_time' => 'Extra Time',
    'skip_token' => 'Skip Token',
    'reveal_hint' => 'Reveal Hint',
    'translate_hint' => 'Quick Translate',
    'mistake_shield' => 'Shield',
    'extra_heart' => 'Extra Heart',
    'lucky_clover' => 'Lucky Clover',
    'score_multiplier' => 'Score x2',
    'pair_swap' => 'Pair Swap',
    _ => itemType,
  };
}

/// Localized concise description for an unowned in-game power-up slot.
String powerUpShortDescription(String itemType, {String? fallbackDescription}) {
  if (fallbackDescription != null && fallbackDescription.trim().isNotEmpty) {
    return fallbackDescription;
  }
  final key = 'games.powerUpDescs.$itemType';
  final translated = key.tr();
  if (translated != key) return translated;
  return switch (itemType) {
    'time_freeze' => 'Pause the countdown timer for 10 seconds.',
    'extra_time' => 'Add 20 bonus seconds to the timer.',
    'skip_token' => 'Skip this question and keep its XP.',
    'reveal_hint' => 'Reveal a letter or remove 2 wrong choices.',
    'translate_hint' => 'Show the Vietnamese meaning of this word.',
    'mistake_shield' => 'Block your next wrong guess or mistake.',
    'extra_heart' => 'Gain 1 extra life for this Hangman round.',
    'lucky_clover' => 'Chance to preserve XP on your next wrong answer.',
    'score_multiplier' => 'Multiply your score for this game round.',
    'pair_swap' => 'Automatically match one remaining pair.',
    _ => '',
  };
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
      final letter =
          ((effects['reveal'] as Map?)?['letter'] as String?)?.trim();
      final eliminated = effects['eliminate'] as List?;
      final base = 'games.fx.$itemType'.tr();
      if (letter != null && letter.isNotEmpty) return '$base: $letter';
      if (eliminated != null && eliminated.isNotEmpty) {
        return '$base (-${eliminated.length})';
      }
      return base;
    case 'pair_swap':
      final match =
          ((effects['pair'] as Map?)?['match_text'] as String?)?.trim();
      final base = 'games.fx.$itemType'.tr();
      return (match != null && match.isNotEmpty) ? '$base: $match' : base;
    default:
      return 'games.fx.$itemType'.tr();
  }
}

/// Plays the "power-up used" burst over the screen: the item's icon pops,
/// emits a color-coded shockwave + sparkle burst, rises and fades with a
/// one-line caption, plus a haptic tap.
void showPowerUpActivation(
  BuildContext context,
  String itemType,
  Map<String, dynamic> effects,
) {
  HapticFeedback.mediumImpact();
  final label = powerUpActivationLabel(itemType, effects);
  if (MediaQuery.maybeDisableAnimationsOf(context) ?? false) {
    final view = View.maybeOf(context);
    if (view != null) {
      SemanticsService.sendAnnouncement(
        view,
        label,
        Directionality.of(context),
      );
    }
    return;
  }
  final overlay = Overlay.maybeOf(context);
  final icon = gamePowerUpIcons[itemType];
  if (overlay == null || icon == null) return;
  final isDark = Theme.of(context).brightness == Brightness.dark;
  final accent = powerUpAccentColor(itemType, isDark: isDark);
  late final OverlayEntry entry;
  entry = OverlayEntry(
    builder: (_) => _PowerUpBurst(
      icon: icon,
      accent: accent,
      label: label,
      onDone: () {
        if (entry.mounted) entry.remove();
      },
    ),
  );
  overlay.insert(entry);
}

class _PowerUpBurst extends StatefulWidget {
  const _PowerUpBurst({
    required this.icon,
    required this.accent,
    required this.label,
    required this.onDone,
  });

  final GameIcon icon;
  final Color accent;
  final String label;
  final VoidCallback onDone;

  @override
  State<_PowerUpBurst> createState() => _PowerUpBurstState();
}

class _PowerUpBurstState extends State<_PowerUpBurst>
    with SingleTickerProviderStateMixin {
  late final AnimationController _controller = AnimationController(
    vsync: this,
    duration: const Duration(milliseconds: 1050),
  )..forward().whenComplete(widget.onDone);

  // Pop in past full size, settle, then hold while it rises and fades.
  late final Animation<double> _scale = TweenSequence([
    TweenSequenceItem(
      tween: Tween(
        begin: 0.55,
        end: 1.22,
      ).chain(CurveTween(curve: Curves.easeOutBack)),
      weight: 26,
    ),
    TweenSequenceItem(
      tween: Tween(
        begin: 1.22,
        end: 1.0,
      ).chain(CurveTween(curve: Curves.easeInOut)),
      weight: 14,
    ),
    TweenSequenceItem(tween: ConstantTween(1.0), weight: 60),
  ]).animate(_controller);

  late final Animation<double> _opacity = TweenSequence([
    TweenSequenceItem(tween: Tween(begin: 0.0, end: 1.0), weight: 14),
    TweenSequenceItem(tween: ConstantTween(1.0), weight: 58),
    TweenSequenceItem(tween: Tween(begin: 1.0, end: 0.0), weight: 28),
  ]).animate(_controller);

  late final Animation<double> _rise = CurvedAnimation(
    parent: _controller,
    curve: const Interval(0.58, 1, curve: Curves.easeIn),
  );

  late final Animation<double> _burst = CurvedAnimation(
    parent: _controller,
    curve: const Interval(0.0, 0.72, curve: Curves.easeOutCubic),
  );

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final accent = widget.accent;
    final onPill =
        ThemeData.estimateBrightnessForColor(accent) == Brightness.light
        ? AppColors.textDark
        : AppColors.textInverted;

    return IgnorePointer(
      child: Center(
        child: AnimatedBuilder(
          animation: _controller,
          builder: (_, child) => Opacity(
            opacity: _opacity.value,
            child: Transform.translate(
              offset: Offset(0, -48 * _rise.value),
              child: Stack(
                alignment: Alignment.center,
                clipBehavior: Clip.none,
                children: [
                  CustomPaint(
                    size: const Size(188, 188),
                    painter: _PowerUpBurstPainter(
                      progress: _burst.value,
                      color: accent,
                    ),
                  ),
                  Transform.scale(scale: _scale.value, child: child),
                ],
              ),
            ),
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Container(
                padding: const EdgeInsets.all(AppSpacing.lg),
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  color: accent.withValues(alpha: 0.22),
                  border: Border.all(
                    color: accent.withValues(alpha: 0.7),
                    width: 2,
                  ),
                  boxShadow: [
                    BoxShadow(
                      color: accent.withValues(alpha: 0.40),
                      blurRadius: 28,
                      offset: const Offset(0, 6),
                    ),
                  ],
                ),
                child: AppGameIcon(
                  widget.icon,
                  size: 64,
                  fallbackColor: accent,
                ),
              ),
              const SizedBox(height: AppSpacing.md),
              Material(
                color: accent,
                elevation: 4,
                shadowColor: accent.withValues(alpha: 0.45),
                borderRadius: AppRadius.pillAll,
                child: Padding(
                  padding: const EdgeInsets.symmetric(
                    horizontal: AppSpacing.lg,
                    vertical: AppSpacing.sm,
                  ),
                  child: Text(
                    widget.label,
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                    textAlign: TextAlign.center,
                    style: theme.textTheme.titleSmall?.copyWith(
                      color: onPill,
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

class _PowerUpBurstPainter extends CustomPainter {
  const _PowerUpBurstPainter({required this.progress, required this.color});

  final double progress;
  final Color color;

  @override
  void paint(Canvas canvas, Size size) {
    if (progress <= 0 || progress >= 1) return;
    final center = Offset(size.width / 2, size.height / 2 - 18);
    final alpha = (1 - progress).clamp(0.0, 1.0);

    // Expanding shockwave ring
    final ringRadius = 32 + 56 * progress;
    final ringPaint = Paint()
      ..color = color.withValues(alpha: alpha * 0.55)
      ..style = PaintingStyle.stroke
      ..strokeWidth = 3 * (1 - progress * 0.6);
    canvas.drawCircle(center, ringRadius, ringPaint);

    // 8 radial sparkle dots
    final dotPaint = Paint()..color = color.withValues(alpha: alpha * 0.9);
    const count = 8;
    for (var i = 0; i < count; i++) {
      final angle = (2 * math.pi * i) / count;
      final dist = 28 + 54 * progress;
      final offset = Offset(
        center.dx + math.cos(angle) * dist,
        center.dy + math.sin(angle) * dist,
      );
      final dotRadius = 3.5 * (1 - progress * 0.5);
      canvas.drawCircle(offset, dotRadius, dotPaint);
    }
  }

  @override
  bool shouldRepaint(_PowerUpBurstPainter oldDelegate) =>
      oldDelegate.progress != progress || oldDelegate.color != color;
}
