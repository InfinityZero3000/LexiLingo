import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/features/learning/domain/entities/course_roadmap.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/widgets/app_back_button.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';

/// Roadmap Header Widget
/// Displays course info, progress stats, and streak at the top of roadmap
class RoadmapHeaderWidget extends StatelessWidget {
  final CourseRoadmap roadmap;
  final VoidCallback onBack;

  const RoadmapHeaderWidget({
    super.key,
    required this.roadmap,
    required this.onBack,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;
    final primaryAccent = AppColorRoles.primary(isDark);

    final primary = theme.primaryColor;
    final deepPrimary =
        Color.lerp(primary, AppColors.slate900, isDark ? 0.35 : 0.22) ??
        primary;

    return Container(
      decoration: BoxDecoration(
        gradient: LinearGradient(
          colors: [primary, deepPrimary],
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
        ),
        borderRadius: const BorderRadius.vertical(
          bottom: Radius.circular(AppRadius.xl),
        ),
        boxShadow: AppShadows.card(theme),
      ),
      child: SafeArea(
        bottom: false,
        child: Column(
          children: [
            // App bar
            Padding(
              padding: const EdgeInsets.fromLTRB(
                AppSpacing.sm,
                AppSpacing.sm,
                AppSpacing.lg,
                AppSpacing.sm,
              ),
              child: Row(
                children: [
                  Container(
                    decoration: BoxDecoration(
                      color: AppColors.surfaceLight.withValues(alpha: 0.16),
                      shape: BoxShape.circle,
                    ),
                    child: AppBackButton(
                      icon: Icons.arrow_back,
                      color: AppColors.surfaceLight,
                      onPressed: onBack,
                    ),
                  ),
                  const SizedBox(width: AppSpacing.sm),
                  Expanded(
                    child: Text(
                      roadmap.courseTitle,
                      style: theme.textTheme.titleLarge?.copyWith(
                        fontSize: 19,
                        fontWeight: FontWeight.w800,
                        color: AppColors.surfaceLight,
                        letterSpacing: -0.2,
                      ),
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
                  const SizedBox(width: AppSpacing.sm),
                  _buildLevelBadge(context, roadmap.level),
                ],
              ),
            ),

            // Progress stats bento row
            Padding(
              padding: const EdgeInsets.fromLTRB(
                AppSpacing.lg,
                AppSpacing.xs,
                AppSpacing.lg,
                AppSpacing.md,
              ),
              child: Row(
                children: [
                  _buildStatItem(
                    context,
                    icon: Icons.local_fire_department_rounded,
                    value: '${roadmap.currentStreak}',
                    label: 'common.streak'.tr(),
                    iconColor: AppColors.orange,
                  ),
                  const SizedBox(width: AppSpacing.sm),
                  _buildStatItem(
                    context,
                    icon: Icons.star_rounded,
                    value: '${roadmap.totalXpEarned}',
                    label: 'XP',
                    iconColor: context.status.warning,
                  ),
                  const SizedBox(width: AppSpacing.sm),
                  _buildStatItem(
                    context,
                    icon: Icons.check_circle_rounded,
                    value:
                        '${roadmap.completedLessons}/${roadmap.totalLessons}',
                    label: 'course.lessons'.tr(),
                    iconColor: context.status.success,
                  ),
                  const SizedBox(width: AppSpacing.sm),
                  _buildStatItem(
                    context,
                    icon: Icons.pie_chart_rounded,
                    value:
                        '${roadmap.completionPercentage.toStringAsFixed(0)}%',
                    label: 'profile.progress'.tr(),
                    iconColor: primaryAccent,
                  ),
                ],
              ),
            ),

            // Overall progress bar
            Padding(
              padding: const EdgeInsets.fromLTRB(
                AppSpacing.lg,
                0,
                AppSpacing.lg,
                AppSpacing.lg,
              ),
              child: Container(
                padding: const EdgeInsets.all(AppSpacing.md),
                decoration: BoxDecoration(
                  color: AppColors.surfaceLight.withValues(alpha: 0.12),
                  borderRadius: AppRadius.lgAll,
                  border: Border.all(
                    color: AppColors.surfaceLight.withValues(alpha: 0.18),
                  ),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [
                        Flexible(
                          child: Text(
                            'learning.courseProgress'.tr(),
                            style: theme.textTheme.labelMedium?.copyWith(
                              color: AppColors.surfaceLight.withValues(
                                alpha: 0.85,
                              ),
                              fontWeight: FontWeight.w600,
                            ),
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                          ),
                        ),
                        Text(
                          '${roadmap.completionPercentage.toStringAsFixed(1)}%',
                          style: theme.textTheme.labelMedium?.copyWith(
                            color: AppColors.surfaceLight,
                            fontWeight: FontWeight.w800,
                          ),
                        ),
                      ],
                    ),
                    const SizedBox(height: AppSpacing.sm),
                    ClipRRect(
                      borderRadius: AppRadius.pillAll,
                      child: LinearProgressIndicator(
                        value: (roadmap.completionPercentage / 100).clamp(
                          0.0,
                          1.0,
                        ),
                        minHeight: 8,
                        // A solid white track made 0% look complete.
                        backgroundColor: Colors.white.withValues(alpha: 0.28),
                        valueColor: const AlwaysStoppedAnimation<Color>(
                          Colors.white,
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildLevelBadge(BuildContext context, String level) {
    Color badgeColor;
    switch (level.toLowerCase()) {
      case 'beginner':
        badgeColor = context.status.success;
        break;
      case 'intermediate':
        badgeColor = AppColors.orange;
        break;
      case 'advanced':
        badgeColor = Theme.of(context).colorScheme.error;
        break;
      default:
        // CEFR codes: the header itself is primary, so primary was invisible.
        badgeColor = Colors.white;
    }

    return Container(
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.md,
        vertical: 6,
      ),
      decoration: BoxDecoration(
        color: badgeColor.withValues(alpha: 0.2),
        borderRadius: BorderRadius.circular(AppRadius.lg),
        border: Border.all(color: badgeColor, width: AppBorderWidth.hairline),
      ),
      child: Text(
        level.toUpperCase(),
        style: Theme.of(context).textTheme.bodySmall!.copyWith(
          fontWeight: FontWeight.bold,
          color: badgeColor,
        ),
      ),
    );
  }

  Widget _buildStatItem(
    BuildContext context, {
    required IconData icon,
    required String value,
    required String label,
    required Color iconColor,
  }) {
    final theme = Theme.of(context);
    return Expanded(
      child: Container(
        padding: const EdgeInsets.symmetric(
          horizontal: AppSpacing.xs,
          vertical: AppSpacing.sm,
        ),
        decoration: BoxDecoration(
          color: AppColors.surfaceLight.withValues(alpha: 0.13),
          borderRadius: AppRadius.lgAll,
          border: Border.all(
            color: AppColors.surfaceLight.withValues(alpha: 0.18),
          ),
        ),
        child: FittedBox(
          fit: BoxFit.scaleDown,
          child: Column(
            children: [
              Container(
                padding: const EdgeInsets.all(6),
                decoration: BoxDecoration(
                  color: AppColors.surfaceLight,
                  borderRadius: BorderRadius.circular(AppRadius.sm),
                ),
                child: Icon(icon, color: iconColor, size: 20),
              ),
              const SizedBox(height: 6),
              Text(
                value,
                style: theme.textTheme.titleSmall?.copyWith(
                  fontWeight: FontWeight.w800,
                  color: AppColors.surfaceLight,
                ),
              ),
              Text(
                label,
                style: theme.textTheme.labelSmall?.copyWith(
                  color: AppColors.surfaceLight.withValues(alpha: 0.85),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
