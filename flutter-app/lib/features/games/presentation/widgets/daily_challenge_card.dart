import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/features/progress/domain/entities/daily_challenge_entity.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/features/games/presentation/theme/game_palette.dart';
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
    final foreground = completed ? theme.colorScheme.onSurface : Colors.white;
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
                      colors: [
                        for (final color in GamePalette.skySoftGradient)
                          Color.alphaBlend(Colors.black26, color),
                      ],
                      begin: Alignment.topLeft,
                      end: Alignment.bottomRight,
                    ),
            ),
            child: InkWell(
              borderRadius: radius,
              onTap: claimed ? null : onTap,
              child: Padding(
                padding: const EdgeInsets.all(AppSpacing.lg),
                child: Row(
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
                            description.isEmpty ? challenge.title : description,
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
                          Wrap(
                            spacing: AppSpacing.sm,
                            runSpacing: AppSpacing.xs,
                            crossAxisAlignment: WrapCrossAlignment.center,
                            children: [
                              Container(
                                padding: const EdgeInsets.symmetric(
                                  horizontal: AppSpacing.sm,
                                  vertical: AppSpacing.xs,
                                ),
                                decoration: BoxDecoration(
                                  color: completed
                                      ? theme
                                            .colorScheme
                                            .surfaceContainerHighest
                                      : Colors.amber,
                                  borderRadius: BorderRadius.circular(
                                    AppRadius.sm,
                                  ),
                                ),
                                child: Text(
                                  '+${challenge.xpReward} XP',
                                  style: theme.textTheme.titleSmall?.copyWith(
                                    color: completed
                                        ? foreground
                                        : Colors.black87,
                                    fontWeight: FontWeight.bold,
                                  ),
                                ),
                              ),
                              if (claimed)
                                Text(
                                  'unitRewards.claimed'.tr(),
                                  style: theme.textTheme.labelLarge,
                                )
                              else if (completed)
                                Row(
                                  mainAxisSize: MainAxisSize.min,
                                  children: [
                                    Icon(
                                      Icons.redeem_rounded,
                                      size: 18,
                                      color: theme.colorScheme.primary,
                                    ),
                                    const SizedBox(width: AppSpacing.xs),
                                    Flexible(
                                      child: Text(
                                        'home.claimReward'.tr(),
                                        style: theme.textTheme.labelLarge
                                            ?.copyWith(
                                              color: theme.colorScheme.primary,
                                            ),
                                      ),
                                    ),
                                  ],
                                )
                              else
                                Text(
                                  'games.play'.tr(),
                                  style: theme.textTheme.labelLarge?.copyWith(
                                    color: foreground,
                                  ),
                                ),
                            ],
                          ),
                        ],
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
      ],
    );
  }
}
