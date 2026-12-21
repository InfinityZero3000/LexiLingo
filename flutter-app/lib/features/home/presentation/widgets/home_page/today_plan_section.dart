import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/core/widgets/learning_progress_motion.dart';
import 'package:lexilingo_app/core/widgets/app_icon_tile.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/features/home/presentation/widgets/home_page/today_plan_models.dart';

/// Full task tile for the Today's Plan page. Home shows tasks inside the
/// "Up next" hero instead (see next_up_hero.dart).
class TodayPlanTaskTile extends StatelessWidget {
  const TodayPlanTaskTile({
    super.key,
    required this.task,
    this.isNext = false,
    required this.onTap,
  });

  final TodayPlanTask task;
  final bool isNext;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;
    final colorScheme = theme.colorScheme;
    final muted = AppColorRoles.textMuted(isDark);

    return Material(
      color: Colors.transparent,
      child: InkWell(
        borderRadius: BorderRadius.circular(AppRadius.lg),
        onTap: onTap,
        child: AnimatedContainer(
          duration: FxPolicy.reduced(context) || FxPolicy.isLite
              ? Duration.zero
              : const Duration(milliseconds: 220),
          curve: Curves.easeOut,
          padding: const EdgeInsets.all(14),
          decoration: BoxDecoration(
            color: task.isCompleted
                ? task.color.withValues(alpha: 0.10)
                : colorScheme.surface.withValues(alpha: isDark ? 0.36 : 0.92),
            borderRadius: BorderRadius.circular(AppRadius.lg),
            border: Border.all(
              color: isNext
                  ? task.color
                  : task.isCompleted
                  ? task.color.withValues(alpha: 0.32)
                  : colorScheme.outlineVariant.withValues(alpha: 0.55),
            ),
          ),
          child: Row(
            children: [
              FxPulse(
                eventId: isNext && !FxPolicy.isLite ? task.type : null,
                child: AppIconTile(icon: task.icon, color: task.color),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      task.title,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: theme.textTheme.titleSmall?.copyWith(
                        fontWeight: FontWeight.w800,
                      ),
                    ),
                    const SizedBox(height: 3),
                    Text(
                      task.subtitle,
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: theme.textTheme.bodySmall?.copyWith(color: muted),
                    ),
                    const SizedBox(height: 8),
                    ClipRRect(
                      borderRadius: BorderRadius.circular(AppRadius.pill),
                      child: LearningProgressMotion(
                        scopeId: (task.type, task.subjectId),
                        value: task.progress,
                        builder: (_, value) => LinearProgressIndicator(
                          minHeight: 5,
                          value: value,
                          backgroundColor: task.color.withValues(alpha: 0.12),
                          valueColor: AlwaysStoppedAnimation<Color>(task.color),
                        ),
                      ),
                    ),
                  ],
                ),
              ),
              if (task.rewardLabel != null || task.metaLabel != null) ...[
                const SizedBox(width: AppSpacing.sm),
                ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 112),
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    crossAxisAlignment: CrossAxisAlignment.end,
                    children: [
                      if (task.rewardLabel != null)
                        Text(
                          task.rewardLabel!,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          textAlign: TextAlign.end,
                          style: theme.textTheme.labelMedium?.copyWith(
                            color: task.color,
                            fontWeight: FontWeight.w800,
                          ),
                        ),
                      if (task.metaLabel != null)
                        Text(
                          task.metaLabel!,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          textAlign: TextAlign.end,
                          style: theme.textTheme.labelMedium?.copyWith(
                            color: muted,
                            fontWeight: FontWeight.w600,
                          ),
                        ),
                    ],
                  ),
                ),
              ],
              const SizedBox(width: AppSpacing.sm),
              SizedBox(
                width: 18,
                child: Align(
                  alignment: AlignmentDirectional.centerEnd,
                  child: FxPop(
                    eventId: task.isCompleted ? task.type : null,
                    child: Icon(
                      task.isCompleted
                          ? Icons.check_circle_rounded
                          : Icons.arrow_forward_ios_rounded,
                      color: task.isCompleted ? task.color : muted,
                      size: task.isCompleted ? 18 : 14,
                    ),
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
