import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/features/progress/domain/entities/daily_challenge_entity.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'daily_challenge_mapper.dart';

class DailyChallengeCard extends StatelessWidget {
  const DailyChallengeCard({
    super.key,
    required this.challenge,
    required this.claimed,
    required this.onTap,
  });
  final DailyChallengeEntity challenge;
  final bool claimed;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final description = localizedChallengeDescription(challenge);
    final completed = challenge.isCompleted;
    final isDark = theme.brightness == Brightness.dark;
    final foreground = completed
        ? theme.colorScheme.onSurface
        : theme.colorScheme.onPrimary;
    final actionColor = completed ? theme.colorScheme.primary : foreground;
    final icon = completed
        ? Icons.check_circle_rounded
        : gameTypeForDailyChallenge(challenge).icon;
    final radius = BorderRadius.circular(AppRadius.lg);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: AppSpacing.sm,
      children: [
        Text(
          'gamesHub.dailyChallengeLabel'.tr(),
          style: theme.textTheme.titleMedium?.copyWith(
            fontWeight: FontWeight.bold,
          ),
        ),
        Material(
          color: theme.colorScheme.surface,
          borderRadius: radius,
          child: Ink(
            decoration: BoxDecoration(
              borderRadius: radius,
              gradient: completed
                  ? null
                  : LinearGradient(
                      colors: AppColorRoles.primaryGradient(isDark),
                      begin: Alignment.topLeft,
                      end: Alignment.bottomRight,
                    ),
            ),
            child: Semantics(
              button: true,
              enabled: !claimed && onTap != null,
              child: InkWell(
                borderRadius: radius,
                onTap: claimed ? null : onTap,
                child: Padding(
                  padding: const EdgeInsets.all(AppSpacing.lg),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    mainAxisSize: MainAxisSize.min,
                    spacing: AppSpacing.md,
                    children: [
                      Row(
                        children: [
                          CircleAvatar(
                            radius: 26,
                            backgroundColor: foreground.withValues(alpha: .18),
                            child: Icon(
                              icon,
                              color: completed
                                  ? theme.colorScheme.primary
                                  : foreground,
                              size: 26,
                            ),
                          ),
                          const SizedBox(width: AppSpacing.md),
                          Expanded(
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              spacing: AppSpacing.xs,
                              children: [
                                Text(
                                  description.isEmpty
                                      ? challenge.title
                                      : description,
                                  style: theme.textTheme.bodyLarge?.copyWith(
                                    color: foreground,
                                    fontWeight: FontWeight.bold,
                                  ),
                                ),
                                if (!completed && challenge.target > 0)
                                  Text(
                                    '${challenge.current}/${challenge.target}',
                                    style: theme.textTheme.bodySmall?.copyWith(
                                      color: foreground,
                                    ),
                                  ),
                              ],
                            ),
                          ),
                        ],
                      ),
                      OverflowBar(
                        alignment: MainAxisAlignment.spaceBetween,
                        spacing: AppSpacing.sm,
                        overflowSpacing: AppSpacing.sm,
                        overflowAlignment: OverflowBarAlignment.end,
                        children: [
                          Container(
                            padding: const EdgeInsets.symmetric(
                              horizontal: AppSpacing.sm,
                              vertical: AppSpacing.xs,
                            ),
                            decoration: BoxDecoration(
                              color: completed
                                  ? theme.colorScheme.surfaceContainerHighest
                                  : AppColors.accentYellow,
                              borderRadius: BorderRadius.circular(AppRadius.sm),
                            ),
                            child: Text(
                              '+${challenge.xpReward} XP',
                              style: theme.textTheme.titleSmall?.copyWith(
                                color: completed
                                    ? foreground
                                    : AppColors.textDark,
                                fontWeight: FontWeight.bold,
                              ),
                            ),
                          ),
                          if (claimed)
                            Text(
                              'unitRewards.claimed'.tr(),
                              style: theme.textTheme.labelLarge,
                            )
                          else
                            Opacity(
                              opacity: onTap == null ? .5 : 1,
                              child: DecoratedBox(
                                decoration: BoxDecoration(
                                  borderRadius: BorderRadius.circular(
                                    AppRadius.md,
                                  ),
                                  border: Border.all(color: actionColor),
                                  color: actionColor.withValues(alpha: .12),
                                ),
                                child: Padding(
                                  padding: const EdgeInsets.symmetric(
                                    horizontal: AppSpacing.md,
                                    vertical: AppSpacing.sm,
                                  ),
                                  child: Row(
                                    mainAxisSize: MainAxisSize.min,
                                    children: [
                                      Icon(
                                        completed
                                            ? Icons.redeem_rounded
                                            : Icons.play_arrow_rounded,
                                        size: 20,
                                        color: actionColor,
                                      ),
                                      const SizedBox(width: AppSpacing.xs),
                                      Flexible(
                                        child: Text(
                                          (completed
                                                  ? 'home.claimReward'
                                                  : 'games.play')
                                              .tr(),
                                          style: theme.textTheme.labelLarge
                                              ?.copyWith(
                                                color: actionColor,
                                                fontWeight: FontWeight.bold,
                                              ),
                                        ),
                                      ),
                                    ],
                                  ),
                                ),
                              ),
                            ),
                        ],
                      ),
                    ],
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
