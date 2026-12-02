import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/core/theme/app_tactile_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/features/learning_eval/data/learning_eval_data_source.dart';

/// Home entry to the study. Shown only when the learner has something to do
/// (an invitation, a paper, or practice that is due); silent on any error,
/// since the study must never get in the way of learning.
class LearningEvalHomeCard extends StatefulWidget {
  const LearningEvalHomeCard({super.key, this.dataSource});

  /// Injected in tests; the app uses the registered one.
  final LearningEvalDataSource? dataSource;

  @override
  State<LearningEvalHomeCard> createState() => _LearningEvalHomeCardState();
}

class _LearningEvalHomeCardState extends State<LearningEvalHomeCard> {
  Map<String, dynamic>? _status;

  LearningEvalDataSource get _ds =>
      widget.dataSource ?? sl<LearningEvalDataSource>();

  @override
  void initState() {
    super.initState();
    _refresh();
  }

  Future<void> _refresh() async {
    try {
      final status = await _ds.status();
      if (mounted) setState(() => _status = status);
    } catch (_) {
      if (mounted) setState(() => _status = null);
    }
  }

  /// (title key, body key) for a phase worth showing, or null to stay hidden.
  (String, String)? _copy(Map<String, dynamic> status) {
    // Until the papers are seeded on this server, joining would be a dead end.
    if (status['papers_ready'] == false) return null;
    final practice = status['practice'] as Map?;
    return switch ('${status['phase']}') {
      'consent' => ('learningEval.cardInviteTitle', 'learningEval.cardInviteBody'),
      'pre' => ('learningEval.cardPreTitle', 'learningEval.cardPreBody'),
      'practice' when ((practice?['due_now'] as num?) ?? 0) > 0 => (
        'learningEval.cardPracticeTitle',
        'learningEval.cardPracticeBody',
      ),
      'post' => ('learningEval.cardPostTitle', 'learningEval.cardPostBody'),
      _ => null,
    };
  }

  @override
  Widget build(BuildContext context) {
    final status = _status;
    final copy = status == null ? null : _copy(status);
    if (copy == null) return const SizedBox.shrink();

    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;
    final tactile =
        theme.extension<AppTactileTheme>() ?? AppTactileTheme.from(theme);
    final radius = BorderRadius.circular(AppRadius.xl);
    return Padding(
      padding: const EdgeInsets.fromLTRB(
        AppSpacing.lg,
        AppSpacing.md,
        AppSpacing.lg,
        0,
      ),
      child: DecoratedBox(
        decoration: tactile.decoration(
          variant: TactileSurfaceVariant.clean,
          fill: isDark
              ? theme.colorScheme.surfaceContainerHighest
              : theme.colorScheme.surface,
          accent: theme.colorScheme.primary,
          borderRadius: radius,
          diagnosticId: 'home-learning-eval',
        ),
        child: Material(
          color: Colors.transparent,
          child: InkWell(
            borderRadius: radius,
            onTap: () async {
              await Navigator.pushNamed(context, '/learning-eval');
              if (mounted) _refresh();
            },
            child: Padding(
              padding: const EdgeInsets.all(AppSpacing.lg),
              child: Row(
                children: [
                  Icon(Icons.science_rounded, color: theme.colorScheme.primary),
                  const SizedBox(width: AppSpacing.md),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(copy.$1.tr(), style: theme.textTheme.titleSmall),
                        const SizedBox(height: AppSpacing.xs),
                        Text(copy.$2.tr(), style: theme.textTheme.bodySmall),
                      ],
                    ),
                  ),
                  const Icon(Icons.chevron_right_rounded),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}
