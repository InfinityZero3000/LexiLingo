import 'package:lexilingo_app/core/widgets/learning_progress_motion.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/review_session_entity.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';

/// Session Header Widget
/// Clean Code: Single responsibility - display session progress
class SessionHeader extends StatelessWidget {
  final ReviewSessionEntity session;

  const SessionHeader({super.key, required this.session});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final muted = theme.colorScheme.onSurfaceVariant;

    // A flashcard rating schedules the next review; it is not a grade.
    return Padding(
      padding: const EdgeInsets.fromLTRB(20, AppSpacing.xs, 20, AppSpacing.md),
      child: LearningProgressMotion(
        scopeId: (session.startedAt, session.totalCards),
        value: session.progress,
        builder: (context, fraction) => Row(
          children: [
            Expanded(
              child: ClipRRect(
                borderRadius: BorderRadius.circular(AppRadius.sm),
                child: LinearProgressIndicator(
                  value: fraction,
                  minHeight: 10,
                  backgroundColor: muted.withValues(alpha: 0.18),
                  valueColor: AlwaysStoppedAnimation<Color>(
                    theme.colorScheme.primary,
                  ),
                ),
              ),
            ),
            const SizedBox(width: 12),
            Flexible(
              child: FittedBox(
                fit: BoxFit.scaleDown,
                child: Text(
                  '${(fraction * session.totalCards).round()}/${session.totalCards}',
                  style: theme.textTheme.labelLarge?.copyWith(
                    fontWeight: FontWeight.w700,
                    color: muted,
                    fontFeatures: const [FontFeature.tabularFigures()],
                  ),
                ),
              ),
            ),
            const SizedBox(width: 12),
            Flexible(
              child: FittedBox(
                fit: BoxFit.scaleDown,
                child: _StatChip(
                  icon: Icons.star_rounded,
                  value: '+${session.totalXpEarned}',
                  color: context.status.warning,
                  semanticLabel: 'XP',
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _StatChip extends StatelessWidget {
  final IconData icon;
  final String value;
  final Color color;
  final String semanticLabel;

  const _StatChip({
    required this.icon,
    required this.value,
    required this.color,
    required this.semanticLabel,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Semantics(
      label: '$semanticLabel: $value',
      child: ExcludeSemantics(
        child: Material(
          color: color.withValues(alpha: 0.14),
          shape: const StadiumBorder(),
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
            child: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                Icon(icon, size: 16, color: color),
                const SizedBox(width: 4),
                Text(
                  value,
                  style: theme.textTheme.labelLarge?.copyWith(
                    fontWeight: FontWeight.w700,
                    color: theme.colorScheme.onSurface,
                    fontFeatures: const [FontFeature.tabularFigures()],
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
