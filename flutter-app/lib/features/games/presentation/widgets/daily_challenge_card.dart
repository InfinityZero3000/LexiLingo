import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/features/progress/domain/entities/daily_challenge_entity.dart';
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
    final ready = challenge.isCompleted && !claimed;
    return Material(
      color: theme.colorScheme.surface,
      borderRadius: BorderRadius.circular(20),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          spacing: 10,
          children: [
            Row(
              spacing: 10,
              children: [
                Icon(
                  claimed
                      ? Icons.task_alt_rounded
                      : Icons.track_changes_rounded,
                  size: 28,
                  color: theme.colorScheme.primary,
                ),
                Expanded(
                  child: Text(
                    'gamesHub.dailyChallengeLabel'.tr(),
                    style: theme.textTheme.titleMedium?.copyWith(
                      fontWeight: FontWeight.bold,
                    ),
                  ),
                ),
              ],
            ),
            Text(
              description.isEmpty ? challenge.title : description,
              style: theme.textTheme.bodyMedium,
            ),
            if (!challenge.isCompleted && challenge.target > 0)
              Row(
                children: [
                  Expanded(
                    child: LinearProgressIndicator(
                      value: challenge.progress,
                      borderRadius: BorderRadius.circular(8),
                      minHeight: 7,
                    ),
                  ),
                  const SizedBox(width: 12),
                  Text(
                    '${challenge.current}/${challenge.target}',
                    style: theme.textTheme.labelLarge,
                  ),
                ],
              ),
            Wrap(
              alignment: WrapAlignment.spaceBetween,
              crossAxisAlignment: WrapCrossAlignment.center,
              spacing: 10,
              runSpacing: 6,
              children: [
                Text(
                  '+${challenge.xpReward} XP',
                  style: theme.textTheme.titleMedium?.copyWith(
                    color: theme.colorScheme.primary,
                    fontWeight: FontWeight.w800,
                  ),
                ),
                if (claimed)
                  Text(
                    'unitRewards.claimed'.tr(),
                    style: theme.textTheme.labelLarge,
                  )
                else
                  FilledButton.icon(
                    onPressed: onTap,
                    icon: Icon(
                      ready ? Icons.redeem_rounded : Icons.play_arrow_rounded,
                      size: 18,
                    ),
                    label: Text(
                      (ready ? 'home.claimReward' : 'games.play').tr(),
                    ),
                  ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}
