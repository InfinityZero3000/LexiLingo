import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';

/// Rounded pill progress bar used across all mini-game screens for both
/// session progress (questions/words/pairs) and per-question timers.
///
/// Animates value changes smoothly while respecting [MediaQuery.disableAnimationsOf].
class GameProgressBar extends StatelessWidget {
  final double value;
  final double height;
  final Color? color;
  final List<Color>? gradientColors;
  final Color? trackColor;
  final EdgeInsetsGeometry padding;
  final String? semanticsLabel;

  const GameProgressBar({
    super.key,
    required this.value,
    this.height = 10,
    this.color,
    this.gradientColors,
    this.trackColor,
    this.padding = const EdgeInsets.symmetric(
      horizontal: AppSpacing.lg,
      vertical: AppSpacing.sm,
    ),
    this.semanticsLabel,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;
    final clamped = value.isFinite ? value.clamp(0.0, 1.0) : 0.0;
    final fillColor = color ?? AppColorRoles.primary(isDark);
    final resolvedTrack =
        trackColor ??
        (isDark
            ? theme.colorScheme.surfaceContainerHighest
            : AppColors.grey200);
    final disableAnimations =
        MediaQuery.maybeDisableAnimationsOf(context) ?? false;

    Widget bar = Container(
      height: height,
      width: double.infinity,
      decoration: BoxDecoration(
        color: resolvedTrack,
        borderRadius: AppRadius.pillAll,
      ),
      child: ClipRRect(
        borderRadius: AppRadius.pillAll,
        child: LayoutBuilder(
          builder: (context, constraints) {
            final maxW = constraints.maxWidth.isFinite
                ? constraints.maxWidth
                : 0.0;
            if (disableAnimations) {
              return _buildFill(maxW * clamped, fillColor);
            }
            return TweenAnimationBuilder<double>(
              tween: Tween<double>(end: clamped),
              duration: const Duration(milliseconds: 320),
              curve: Curves.easeOutCubic,
              builder: (context, animatedValue, _) =>
                  _buildFill(maxW * animatedValue.clamp(0.0, 1.0), fillColor),
            );
          },
        ),
      ),
    );

    bar = Semantics(
      label: semanticsLabel,
      value: '${(clamped * 100).round()}%',
      child: bar,
    );

    if (padding == EdgeInsets.zero) return bar;
    return Padding(padding: padding, child: bar);
  }

  Widget _buildFill(double width, Color fillColor) {
    final colors =
        gradientColors ??
        [
          fillColor,
          Color.lerp(fillColor, Colors.white, 0.16) ?? fillColor,
        ];
    return Align(
      alignment: Alignment.centerLeft,
      child: SizedBox(
        width: width,
        height: height,
        child: DecoratedBox(
          decoration: BoxDecoration(
            borderRadius: AppRadius.pillAll,
            gradient: LinearGradient(
              colors: colors,
              begin: Alignment.centerLeft,
              end: Alignment.centerRight,
            ),
          ),
          child: height >= 8
              ? Align(
                  alignment: Alignment.topCenter,
                  child: Container(
                    margin: const EdgeInsets.symmetric(
                      horizontal: 4,
                      vertical: 1.5,
                    ),
                    height: 2,
                    decoration: BoxDecoration(
                      color: Colors.white.withValues(alpha: 0.28),
                      borderRadius: AppRadius.pillAll,
                    ),
                  ),
                )
              : null,
        ),
      ),
    );
  }
}

/// Compact pill timer badge used in game AppBars & HUD headers.
/// Automatically shifts from green → amber → red as time runs down, or
/// switches to icy cyan with a snowflake when Time Freeze is active.
class GameTimerPill extends StatelessWidget {
  final int timeLeft;
  final int total;
  final bool frozen;
  final int freezeLeft;

  const GameTimerPill({
    super.key,
    required this.timeLeft,
    required this.total,
    this.frozen = false,
    this.freezeLeft = 0,
  });

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final ratio = total > 0 ? (timeLeft / total).clamp(0.0, 1.0) : 0.0;
    final Color color = frozen
        ? (isDark ? const Color(0xFF22D3EE) : const Color(0xFF0891B2))
        : ratio > 0.5
        ? (isDark ? AppColors.successNeon : AppColors.greenSuccess)
        : ratio > 0.25
        ? AppColors.orange
        : AppColors.errorBright;

    return AnimatedContainer(
      duration: const Duration(milliseconds: 220),
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.md,
        vertical: 5,
      ),
      decoration: BoxDecoration(
        color: color.withValues(alpha: isDark ? 0.18 : 0.12),
        borderRadius: AppRadius.pillAll,
        border: Border.all(
          color: color.withValues(alpha: isDark ? 0.55 : 0.45),
          width: 1.5,
        ),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(
            frozen ? Icons.ac_unit_rounded : Icons.timer_outlined,
            size: 15,
            color: color,
          ),
          const SizedBox(width: AppSpacing.xs),
          Text(
            frozen && freezeLeft > 0
                ? '${timeLeft}s · ❄${freezeLeft}s'
                : '${timeLeft}s',
            style: Theme.of(context).textTheme.labelLarge?.copyWith(
              fontWeight: FontWeight.w800,
              color: color,
              fontFeatures: const [FontFeature.tabularFigures()],
            ),
          ),
        ],
      ),
    );
  }
}

/// Small CEFR / category badge pill for game headers.
class GameTagPill extends StatelessWidget {
  final String label;
  final IconData? icon;
  final Color? color;

  const GameTagPill({
    super.key,
    required this.label,
    this.icon,
    this.color,
  });

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final accent = color ?? AppColorRoles.primary(isDark);
    return Container(
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.md,
        vertical: 5,
      ),
      decoration: BoxDecoration(
        color: accent.withValues(alpha: isDark ? 0.18 : 0.10),
        borderRadius: AppRadius.pillAll,
        border: Border.all(
          color: accent.withValues(alpha: isDark ? 0.45 : 0.30),
        ),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          if (icon != null) ...[
            Icon(icon, size: 14, color: accent),
            const SizedBox(width: AppSpacing.xs),
          ],
          Text(
            label,
            style: Theme.of(context).textTheme.labelMedium?.copyWith(
              fontWeight: FontWeight.w800,
              color: accent,
            ),
          ),
        ],
      ),
    );
  }
}
