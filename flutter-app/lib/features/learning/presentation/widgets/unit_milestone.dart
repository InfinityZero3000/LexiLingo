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

  static double extent(BuildContext context) =>
      MediaQuery.textScalerOf(context).scale(14) * 1.4 * 4 + 2 * AppSpacing.md;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final complete =
        unit.totalLessons > 0 && unit.completedLessons >= unit.totalLessons;
    final showBonus = unit.rewardClaimed && (unit.bonusGems ?? 0) > 0;
    final canPlay = showBonus && !unit.bonusClaimed;
    final title = unit.rewardClaimed
        ? 'unitRewards.earned'
        : complete
        ? 'unitRewards.replay'
        : 'unitRewards.finish';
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
      child: Row(
        children: [
          Icon(Icons.diamond_rounded, color: theme.colorScheme.primary),
          const SizedBox(width: AppSpacing.md),
          Expanded(
            child: Column(
              mainAxisAlignment: MainAxisAlignment.center,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  title.tr(namedArgs: {'count': '${unit.rewardGems}'}),
                  maxLines: showBonus ? 2 : 4,
                  overflow: TextOverflow.ellipsis,
                  style: theme.textTheme.titleSmall?.copyWith(height: 1.25),
                ),
                if (showBonus)
                  Text(
                    (canPlay ? 'unitRewards.play' : 'unitRewards.bonusEarned')
                        .tr(namedArgs: {'count': '${unit.bonusGems}'}),
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                    style: theme.textTheme.bodyMedium?.copyWith(
                      height: 1.25,
                      color: theme.colorScheme.primary,
                    ),
                  ),
              ],
            ),
          ),
          if (canPlay) const Icon(Icons.chevron_right_rounded),
        ],
      ),
    );
  }
}
