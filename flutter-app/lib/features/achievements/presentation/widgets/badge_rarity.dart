import 'dart:math' as math;

import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/features/achievements/domain/entities/achievement_entity.dart';

/// A badge's illustration can use any colors. Only the catalog rarity
/// determines its frame, label and highlights.
class _RarityColors {
  const _RarityColors(this.border, this.wash, this.band, this.ink);

  final Color border;
  final Color wash;
  final Color band;
  final Color ink;

  static _RarityColors of(String rarity, Brightness brightness) {
    final dark = brightness == Brightness.dark;
    return switch (rarity) {
      'rare' =>
        dark
            ? const _RarityColors(
                Color(0xFF458FDE),
                Color(0xFF1D344D),
                Color(0xFF1C436C),
                Color(0xFF9DD5FF),
              )
            : const _RarityColors(
                Color(0xFF80BBFF),
                Color(0xFFEFF7FF),
                Color(0xFFDDECFF),
                Color(0xFF075DB9),
              ),
      'epic' =>
        dark
            ? const _RarityColors(
                Color(0xFFA669DE),
                Color(0xFF332645),
                Color(0xFF49305F),
                Color(0xFFE4BCFF),
              )
            : const _RarityColors(
                Color(0xFFCF9DF6),
                Color(0xFFF9F1FF),
                Color(0xFFF1E2FF),
                Color(0xFF7926B1),
              ),
      'legendary' =>
        dark
            ? const _RarityColors(
                Color(0xFFDBA829),
                Color(0xFF3D3424),
                Color(0xFF594423),
                Color(0xFFFFE084),
              )
            : const _RarityColors(
                Color(0xFFF5C347),
                Color(0xFFFFF9E6),
                Color(0xFFFFEFC0),
                Color(0xFF895100),
              ),
      _ =>
        dark
            ? const _RarityColors(
                Color(0xFF627691),
                Color(0xFF2A3848),
                Color(0xFF39495F),
                Color(0xFFDCE3ED),
              )
            : const _RarityColors(
                Color(0xFFBBC5D4),
                Color(0xFFF3F5F9),
                Color(0xFFE7ECF3),
                Color(0xFF49576D),
              ),
    };
  }
}

/// Shared by the profile, pin picker and collection. Callers retain ownership
/// of the badge image, its cache size and any existing shine animation.
class BadgeRarityTile extends StatelessWidget {
  const BadgeRarityTile({
    super.key,
    required this.achievement,
    required this.name,
    required this.artwork,
    required this.isUnlocked,
    this.onTap,
    this.marker,
  });

  final AchievementEntity achievement;
  final String name;
  final Widget artwork;
  final bool isUnlocked;
  final VoidCallback? onTap;
  final Widget? marker;

  static double heightFor(BuildContext context, {required double artworkSize}) {
    final scale = MediaQuery.textScalerOf(context);
    // Two lines of title and one line of rarity, even at large text sizes.
    return artworkSize + 28 + scale.scale(12) * 2.5 + scale.scale(11) * 1.3;
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final palette = _RarityColors.of(achievement.rarity, theme.brightness);
    final nameHeight = MediaQuery.textScalerOf(context).scale(12) * 2.5;
    final highlight = isUnlocked && achievement.rarity == 'legendary';
    return Semantics(
      button: onTap != null,
      label: isUnlocked ? null : 'achievements.locked'.tr(),
      child: Material(
        color: colors.surface,
        clipBehavior: Clip.antiAlias,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(16),
          side: BorderSide(
            color: marker == null ? palette.border : palette.ink,
            width: marker == null ? 1 : 2,
          ),
        ),
        child: Ink(
          decoration: ShapeDecoration(
            shape: const RoundedRectangleBorder(),
            gradient: LinearGradient(
              begin: Alignment.topCenter,
              end: Alignment.bottomCenter,
              colors: [palette.wash, colors.surface],
            ),
          ),
          child: InkWell(
            onTap: onTap,
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Expanded(
                  child: Stack(
                    alignment: Alignment.center,
                    fit: StackFit.expand,
                    children: [
                      if (highlight) const LegendaryGlow(),
                      Padding(
                        padding: const EdgeInsets.only(top: 6),
                        child: FittedBox(fit: BoxFit.scaleDown, child: artwork),
                      ),
                      if (marker != null)
                        PositionedDirectional(top: 6, end: 6, child: marker!),
                    ],
                  ),
                ),
                Padding(
                  padding: const EdgeInsets.fromLTRB(4, 0, 4, 6),
                  child: SizedBox(
                    height: nameHeight,
                    child: Center(
                      child: Text(
                        name,
                        textAlign: TextAlign.center,
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                        style: theme.textTheme.labelMedium?.copyWith(
                          fontSize: 12,
                          height: 1.2,
                          letterSpacing: -.2,
                          fontWeight: FontWeight.bold,
                          color: isUnlocked
                              ? colors.onSurface
                              : colors.onSurfaceVariant,
                        ),
                      ),
                    ),
                  ),
                ),
                BadgeRarityLabel(achievement: achievement),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class BadgeRarityLabel extends StatelessWidget {
  const BadgeRarityLabel({
    super.key,
    required this.achievement,
    this.compact = false,
  });

  final AchievementEntity achievement;
  final bool compact;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final palette = _RarityColors.of(achievement.rarity, theme.brightness);
    return Ink(
      decoration: ShapeDecoration(
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(compact ? 16 : 0),
        ),
        color: palette.band,
      ),
      padding: EdgeInsets.symmetric(horizontal: compact ? 12 : 4, vertical: 7),
      child: FittedBox(
        fit: BoxFit.scaleDown,
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(
              Icons.diamond_rounded,
              size: compact ? 15 : 13,
              color: palette.ink,
            ),
            const SizedBox(width: 4),
            Text(
              achievement.rarityDisplayName,
              maxLines: 1,
              style: theme.textTheme.labelSmall?.copyWith(
                color: palette.ink,
                fontSize: compact ? 13 : 11,
                height: 1.3,
                letterSpacing: 0,
                fontWeight: FontWeight.w700,
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// Static light behind the original artwork. No ticker, shader mask or
/// extra image decode is needed when several legendary badges are visible.
class LegendaryGlow extends StatelessWidget {
  const LegendaryGlow({super.key});

  @override
  Widget build(BuildContext context) =>
      const ExcludeSemantics(child: CustomPaint(painter: _Sunburst()));
}

class _Sunburst extends CustomPainter {
  const _Sunburst();

  @override
  void paint(Canvas canvas, Size size) {
    final center = size.center(Offset.zero);
    final radius = math.min(size.width / 2, size.height * .67);
    if (radius <= 0) return;
    final bounds = Rect.fromCircle(center: center, radius: radius);
    final light = Paint()
      ..shader = const RadialGradient(
        colors: [Color(0x66FFD454), Color(0x00FFD454)],
      ).createShader(bounds);
    canvas.drawCircle(center, radius, light);
    final ray = Path();
    for (var i = 0; i < 16; i++) {
      final angle = math.pi * i / 8;
      final left = center + Offset.fromDirection(angle - .09, radius);
      final right = center + Offset.fromDirection(angle + .09, radius);
      ray
        ..moveTo(center.dx, center.dy)
        ..lineTo(left.dx, left.dy)
        ..lineTo(right.dx, right.dy)
        ..close();
    }
    canvas.drawPath(ray, light);
    final glint = Paint()..color = const Color(0xD9ECA600);
    for (final side in [-1, 1]) {
      final p = center + Offset(side * radius * .78, side * radius * .28);
      final r = side < 0 ? 5.0 : 3.5;
      canvas.drawPath(
        Path()
          ..moveTo(p.dx, p.dy - r)
          ..quadraticBezierTo(p.dx, p.dy, p.dx + r, p.dy)
          ..quadraticBezierTo(p.dx, p.dy, p.dx, p.dy + r)
          ..quadraticBezierTo(p.dx, p.dy, p.dx - r, p.dy)
          ..quadraticBezierTo(p.dx, p.dy, p.dx, p.dy - r),
        glint,
      );
    }
  }

  @override
  bool shouldRepaint(_Sunburst oldDelegate) => false;
}
