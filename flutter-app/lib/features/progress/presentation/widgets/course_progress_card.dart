import 'package:lexilingo_app/core/l10n/relative_time.dart';
import 'package:flutter/material.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:lexilingo_app/features/progress/domain/entities/user_progress_entity.dart';

class CourseProgressCard extends StatelessWidget {
  final CourseProgressDetail courseProgress;
  final VoidCallback? onTap;

  const CourseProgressCard({
    super.key,
    required this.courseProgress,
    this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final course = courseProgress;
    final raw = course.progressPercentage;
    final percent = raw.isFinite ? raw.clamp(0.0, 100.0) : 0.0;
    // Rounding up here would show a completed course at 99.5%.
    final label = '${percent.floor()}%';
    final ring = SizedBox.square(
      dimension: 62,
      child: Stack(
        alignment: Alignment.center,
        children: [
          Positioned.fill(
            child: CircularProgressIndicator(
              value: percent / 100,
              semanticsLabel: course.courseTitle,
              semanticsValue: label,
              strokeCap: StrokeCap.round,
              strokeWidth: 6,
              backgroundColor: theme.colorScheme.surfaceContainerHighest,
            ),
          ),
          ExcludeSemantics(
            child: percent == 100
                ? Icon(
                    Icons.check_rounded,
                    size: 30,
                    color: theme.colorScheme.primary,
                  )
                : Padding(
                    padding: const EdgeInsets.all(6),
                    child: FittedBox(
                      fit: BoxFit.scaleDown,
                      child: Text(
                        label,
                        style: theme.textTheme.titleSmall?.copyWith(
                          fontWeight: FontWeight.w800,
                        ),
                      ),
                    ),
                  ),
          ),
        ],
      ),
    );
    final details = Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      spacing: 6,
      children: [
        Text(
          course.courseTitle,
          style: theme.textTheme.titleMedium?.copyWith(
            fontWeight: FontWeight.bold,
          ),
          maxLines: 3,
          overflow: TextOverflow.ellipsis,
        ),
        Wrap(
          spacing: 12,
          runSpacing: 4,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            Text(
              'progress.lessonsOfTotal'.tr(
                namedArgs: {
                  'completed': '${course.lessonsCompleted}',
                  'total': '${course.totalLessons}',
                },
              ),
              style: theme.textTheme.bodyMedium,
            ),
            Text(
              '${course.totalXpEarned} XP',
              style: theme.textTheme.labelLarge?.copyWith(
                color: theme.colorScheme.primary,
                fontWeight: FontWeight.bold,
              ),
            ),
          ],
        ),
        Text(
          'progress.lastActivity'.tr(
            namedArgs: {'date': relativeTime(course.lastActivityAt)},
          ),
          style: theme.textTheme.bodySmall?.copyWith(
            color: theme.colorScheme.onSurfaceVariant,
          ),
        ),
      ],
    );
    final arrow = Icon(
      Icons.chevron_right_rounded,
      color: theme.colorScheme.onSurfaceVariant,
    );
    return Card(
      elevation: 0,
      color: theme.colorScheme.surface,
      margin: EdgeInsets.zero,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(20)),
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.all(18),
          child: LayoutBuilder(
            builder: (context, bounds) {
              if (bounds.maxWidth <
                  260 * MediaQuery.textScalerOf(context).scale(1)) {
                return Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  spacing: 14,
                  children: [
                    Row(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [ring, if (onTap != null) arrow],
                    ),
                    details,
                  ],
                );
              }
              return Row(
                spacing: 16,
                children: [
                  ring,
                  Expanded(child: details),
                  if (onTap != null) arrow,
                ],
              );
            },
          ),
        ),
      ),
    );
  }
}
