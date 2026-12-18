import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/widgets/app_surface.dart';
import 'package:lexilingo_app/features/games/presentation/screens/word_scramble_screen.dart';
import 'package:lexilingo_app/features/learning/domain/entities/course_roadmap.dart';

class UnitMilestone extends StatelessWidget {
  const UnitMilestone({super.key, required this.unit, required this.level});

  final UnitRoadmap unit;
  final String level;

  static const _lineHeight = 1.3;

  static double extent(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final scaler = MediaQuery.textScalerOf(context);
    double line(TextStyle style) =>
        (scaler.scale(style.fontSize!) * _lineHeight).ceilToDouble();

    // The roadmap reserves the same slot for every unit. Allow a wrapped
    // title and one amount line for each of the two possible rewards.
    final row = 2 * line(text.titleSmall!) + line(text.bodyMedium!);
    return 2 * row + 2 * AppSpacing.md + AppSpacing.sm;
  }

  @override
  Widget build(BuildContext context) {
    final bonus = unit.bonusGems ?? 0;
    final canPlay = bonus > 0 && unit.rewardClaimed && !unit.bonusClaimed;
    return AppSurface(
      key: ValueKey('unit-reward-${unit.unitId}'),
      padding: const EdgeInsets.all(AppSpacing.md),
      onTap: canPlay
          ? () => Navigator.of(context).push(
              MaterialPageRoute<void>(
                builder: (_) => WordScrambleScreen(
                  unitId: unit.unitId,
                  initialLevel: level,
                ),
              ),
            )
          : null,
      child: Column(
        mainAxisSize: MainAxisSize.min,
        mainAxisAlignment: MainAxisAlignment.center,
        children: [
          _rewardRow(
            context,
            title: 'unitRewards.chapterTitle'.tr(),
            gems: unit.rewardGems ?? 0,
            claimed: unit.rewardClaimed,
          ),
          if (bonus > 0) ...[
            const SizedBox(height: AppSpacing.sm),
            _rewardRow(
              context,
              title: 'unitRewards.bonusTitle'.tr(),
              gems: bonus,
              claimed: unit.bonusClaimed,
              playable: canPlay,
            ),
          ],
        ],
      ),
    );
  }

  Widget _rewardRow(
    BuildContext context, {
    required String title,
    required int gems,
    required bool claimed,
    bool playable = false,
  }) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final accent = playable ? scheme.primary : scheme.onSurfaceVariant;
    final progress = '${unit.completedLessons}/${unit.totalLessons}';
    final amount = 'unitRewards.amount'.tr(namedArgs: {'count': '$gems'});
    final state = claimed
        ? 'unitRewards.claimed'.tr()
        : playable
        ? 'unitRewards.available'.tr()
        : progress;
    return Semantics(
      container: true,
      excludeSemantics: true,
      label: '$title, $amount, $state',
      child: Row(
        children: [
          Icon(Icons.diamond_rounded, color: accent),
          const SizedBox(width: AppSpacing.sm),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  title,
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  style: theme.textTheme.titleSmall?.copyWith(
                    height: _lineHeight,
                    color: playable ? scheme.primary : scheme.onSurface,
                    fontWeight: claimed ? FontWeight.normal : FontWeight.w600,
                  ),
                ),
                Text(
                  amount,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: theme.textTheme.bodyMedium?.copyWith(
                    height: _lineHeight,
                    color: accent,
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(width: AppSpacing.sm),
          if (claimed)
            Icon(Icons.check_circle_rounded, color: context.status.success)
          else if (playable)
            Icon(Icons.chevron_right_rounded, color: accent)
          else
            Text(
              progress,
              style: theme.textTheme.labelLarge?.copyWith(color: accent),
            ),
        ],
      ),
    );
  }
}
