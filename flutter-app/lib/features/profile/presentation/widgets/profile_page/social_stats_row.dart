import 'package:flutter/material.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:lexilingo_app/features/profile/presentation/providers/profile_provider.dart';
import 'package:lexilingo_app/features/profile/presentation/widgets/profile_ui_components.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/core/widgets/skeleton_loading.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';

/// Social stats row showing XP, followers, following
class SocialStatsRow extends StatelessWidget {
  const SocialStatsRow({super.key});

  @override
  Widget build(BuildContext context) {
    return Consumer<ProfileProvider>(
      builder: (context, profileProvider, _) {
        final stats = profileProvider.stats;

        if (stats == null) {
          if (profileProvider.statsError != null) {
            return Column(
              children: [
                Text(profileProvider.statsError!),
                TextButton(
                  onPressed: profileProvider.loadStats,
                  child: Text('common.retry'.tr()),
                ),
              ],
            );
          }
          return Semantics(
            label: 'common.loading'.tr(),
            child: ExcludeSemantics(
              child: ShimmerContainer(
                child: const Row(
                  mainAxisAlignment: MainAxisAlignment.spaceEvenly,
                  children: [
                    SkeletonBox(width: 72, height: 56),
                    SkeletonBox(width: 72, height: 56),
                    SkeletonBox(width: 72, height: 56),
                  ],
                ),
              ),
            ),
          );
        }

        return Row(
          mainAxisAlignment: MainAxisAlignment.spaceEvenly,
          children: [
            AnimatedSocialStat(
              value: '${stats.totalVocabularyReviewed}',
              label: 'profile.words'.tr(),
              icon: Icons.spellcheck_rounded,
              color: context.status.success,
            ),
            Container(
              height: 40,
              width: 1,
              color: Theme.of(
                context,
              ).colorScheme.onSurfaceVariant.withValues(alpha: 0.5),
            ),
            AnimatedSocialStat(
              value: '${stats.totalLessonsCompleted}',
              label: 'profile.lessons'.tr(),
              icon: Icons.menu_book,
              color: AppColorRoles.primary(
                Theme.of(context).brightness == Brightness.dark,
              ),
            ),
            Container(
              height: 40,
              width: 1,
              color: Theme.of(
                context,
              ).colorScheme.onSurfaceVariant.withValues(alpha: 0.5),
            ),
            AnimatedSocialStat(
              value: '${stats.currentStreak}',
              label: 'profile.dayStreak'.tr(),
              icon: Icons.local_fire_department,
              color: AppColors.dangerGradient[0],
            ),
          ],
        );
      },
    );
  }
}
