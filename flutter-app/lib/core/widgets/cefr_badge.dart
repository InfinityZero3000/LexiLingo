import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';

import '../theme/app_theme.dart';

enum CefrBadgeSize { small, medium, large }

/// Shared CEFR palette and badge.
class CefrBadge extends StatelessWidget {
  final String level;
  final CefrBadgeSize size;
  final bool outlined;
  final bool onColored;
  final bool solid;
  final String? label;

  const CefrBadge({
    super.key,
    required this.level,
    this.size = CefrBadgeSize.medium,
    this.outlined = false,
    this.onColored = false,
    this.solid = false,
    this.label,
  });

  static Color colorForLevel(String level) =>
      switch (level.trim().toUpperCase()) {
        'A1' || 'A2' => AppColors.cefrA,
        'B1' || 'B2' => AppColors.cefrB,
        'C1' || 'C2' => AppColors.cefrC,
        _ => AppColors.grey500,
      };

  static Color foregroundForLevel(String level, {required bool isDark}) =>
      Color.lerp(
        colorForLevel(level),
        isDark ? AppColors.textInverted : AppColors.textDark,
        isDark ? 0.58 : 0.36,
      )!;

  static ({Color foreground, Color background, Color onSolid}) colorsForLevel(
    String level,
    ThemeData theme,
  ) {
    final isDark = theme.brightness == Brightness.dark;
    return (
      foreground: foregroundForLevel(level, isDark: isDark),
      background: Color.alphaBlend(
        colorForLevel(level).withValues(alpha: isDark ? 0.18 : 0.12),
        theme.colorScheme.surface,
      ),
      onSolid: isDark ? AppColors.surfaceDarkInk : AppColors.textInverted,
    );
  }

  double get _fontSize => switch (size) {
    CefrBadgeSize.small => 10,
    CefrBadgeSize.medium => 11.5,
    CefrBadgeSize.large => 13,
  };

  EdgeInsetsGeometry get _padding => switch (size) {
    CefrBadgeSize.small => const EdgeInsets.symmetric(
      horizontal: AppSpacing.sm,
      vertical: 2,
    ),
    CefrBadgeSize.medium => const EdgeInsets.symmetric(
      horizontal: AppSpacing.sm,
      vertical: 3,
    ),
    CefrBadgeSize.large => const EdgeInsets.symmetric(
      horizontal: AppSpacing.md,
      vertical: AppSpacing.xs,
    ),
  };

  double get _borderRadius => switch (size) {
    CefrBadgeSize.small => 5,
    CefrBadgeSize.medium => 6,
    CefrBadgeSize.large => 7,
  };

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = colorsForLevel(level, theme);
    final normalized = level.trim().toUpperCase();

    return Container(
      padding: _padding,
      decoration: BoxDecoration(
        color: solid
            ? colors.foreground
            : onColored || outlined
            ? theme.colorScheme.surface
            : colors.background,
        borderRadius: BorderRadius.circular(_borderRadius),
        border: outlined ? Border.all(color: colors.foreground) : null,
      ),
      child: Text(
        label ?? (normalized.isEmpty ? '—' : normalized),
        maxLines: 1,
        overflow: TextOverflow.ellipsis,
        style: TextStyle(
          fontSize: _fontSize,
          fontWeight: FontWeight.w700,
          color: solid ? colors.onSolid : colors.foreground,
          letterSpacing: 0.3,
          height: 1.2,
        ),
      ),
    );
  }
}
