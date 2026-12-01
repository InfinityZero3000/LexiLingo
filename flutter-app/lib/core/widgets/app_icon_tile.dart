import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';

/// Tinted rounded-square icon tile — the Home quick-action look, shared so
/// every icon tile in the learner app reads the same.
class AppIconTile extends StatelessWidget {
  const AppIconTile({
    super.key,
    required this.icon,
    required this.color,
    this.size = 52,
  });

  final IconData icon;
  final Color color;
  final double size;

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    // Light mode darkens the glyph so it keeps contrast on its own tint.
    final glyph = isDark
        ? AppColorRoles.accent(color, true)
        : Color.alphaBlend(Colors.black.withValues(alpha: 0.12), color);
    return Container(
      width: size,
      height: size,
      decoration: BoxDecoration(
        color: (isDark ? glyph : color).withValues(alpha: isDark ? 0.18 : 0.14),
        borderRadius: BorderRadius.circular(
          size >= 48 ? AppRadius.lg : AppRadius.md,
        ),
      ),
      child: Icon(icon, color: glyph, size: size * 0.5),
    );
  }
}
