import 'package:lexilingo_app/core/widgets/app_icon_tile.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/features/vocabulary/due_vocabulary_count.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/providers/flashcard_provider.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/providers/quiz_provider.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/screens/flashcard_review_screen.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/screens/quiz_review_screen.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/features/vocabulary/vocabulary_di.dart'
    as vocab_di;

/// One-line "words due" strip that starts a review. Hidden when nothing is due.
class DailyReviewCard extends StatefulWidget {
  const DailyReviewCard({super.key, this.revision, this.loadDueCount});

  /// The count is read again when this changes.
  final Object? revision;
  final Future<int?> Function()? loadDueCount;

  @override
  State<DailyReviewCard> createState() => _DailyReviewCardState();
}

class _DailyReviewCardState extends State<DailyReviewCard> {
  int _dueCount = 0;
  int _request = 0;
  bool _current = false;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    // Reviews can start anywhere above this page: count again on return.
    final current = ModalRoute.isCurrentOf(context) != false;
    if (current && !_current) _loadDueCount();
    _current = current;
  }

  @override
  void didUpdateWidget(DailyReviewCard old) {
    super.didUpdateWidget(old);
    if (old.revision != widget.revision) _loadDueCount();
  }

  Future<void> _loadDueCount() async {
    final request = ++_request;
    int? count;
    try {
      count = await (widget.loadDueCount ?? fetchDueVocabularyCount)();
    } catch (_) {
      count = null;
    }
    // An older reply must not undo a newer one.
    if (mounted && request == _request) {
      setState(() => _dueCount = count ?? 0);
    }
  }

  void _startFlashcards() {
    Navigator.of(context).push(
      MaterialPageRoute(
        builder: (_) => ChangeNotifierProvider(
          create: (_) => vocab_di.getIt<FlashcardProvider>(),
          child: const FlashcardReviewScreen(),
        ),
      ),
    );
  }

  void _startQuiz() {
    Navigator.of(context).push(
      MaterialPageRoute(
        builder: (_) => ChangeNotifierProvider(
          create: (_) => vocab_di.getIt<QuizProvider>(),
          child: const QuizReviewScreen(),
        ),
      ),
    );
  }

  void _startReview() {
    showModalBottomSheet<void>(
      context: context,
      backgroundColor: Theme.of(context).scaffoldBackgroundColor,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(AppRadius.xl)),
      ),
      builder: (sheetContext) => SafeArea(
        child: Padding(
          padding: const EdgeInsets.fromLTRB(20, 20, 20, AppSpacing.xl),
          child: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'vocabQuiz.chooseMode'.tr(),
                  style: const TextStyle(
                    fontSize: 18,
                    fontWeight: FontWeight.bold,
                  ),
                ),
                const SizedBox(height: 16),
                _ReviewModeTile(
                  icon: Icons.quiz_rounded,
                  title: 'vocabQuiz.modeQuizTitle'.tr(),
                  subtitle: 'vocabQuiz.modeQuizSubtitle'.tr(),
                  onTap: () {
                    Navigator.of(sheetContext).pop();
                    _startQuiz();
                  },
                ),
                SizedBox(height: 12),
                _ReviewModeTile(
                  icon: Icons.style_rounded,
                  title: 'vocabQuiz.modeFlashcardTitle'.tr(),
                  subtitle: 'vocabQuiz.modeFlashcardSubtitle'.tr(),
                  onTap: () {
                    Navigator.of(sheetContext).pop();
                    _startFlashcards();
                  },
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    // Nothing to review means no strip at all.
    if (_dueCount == 0) return const SizedBox.shrink();
    final theme = Theme.of(context);
    final color = theme.colorScheme.onErrorContainer;
    final label = theme.textTheme.bodyMedium!.copyWith(
      color: color,
      fontWeight: FontWeight.w700,
    );
    return Padding(
      padding: const EdgeInsets.only(top: AppSpacing.sm),
      child: Material(
        color: theme.colorScheme.errorContainer,
        borderRadius: BorderRadius.circular(AppRadius.md),
        child: InkWell(
          onTap: _startReview,
          borderRadius: BorderRadius.circular(AppRadius.md),
          child: ConstrainedBox(
            constraints: const BoxConstraints(minHeight: kMinTapTarget),
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: AppSpacing.md),
              child: Row(
                children: [
                  Icon(Icons.schedule_rounded, color: color),
                  const SizedBox(width: AppSpacing.sm),
                  Expanded(
                    child: Wrap(
                      alignment: WrapAlignment.spaceBetween,
                      crossAxisAlignment: WrapCrossAlignment.center,
                      spacing: AppSpacing.sm,
                      children: [
                        Text(
                          'vocabulary.dueWords'.tr(
                            namedArgs: {'count': '$_dueCount'},
                          ),
                          style: label,
                        ),
                        Text('home.startReview'.tr(), style: label),
                      ],
                    ),
                  ),
                  Icon(Icons.chevron_right_rounded, color: color),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class _ReviewModeTile extends StatelessWidget {
  final IconData icon;
  final String title;
  final String subtitle;
  final VoidCallback onTap;

  const _ReviewModeTile({
    required this.icon,
    required this.title,
    required this.subtitle,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;
    final accent = AppColorRoles.primary(isDark);
    return Material(
      color: isDark ? AppColors.surfaceDarkMuted : Colors.white,
      borderRadius: BorderRadius.circular(AppRadius.lg),
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(AppRadius.lg),
        child: Container(
          padding: const EdgeInsets.all(AppSpacing.lg),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(AppRadius.lg),
            border: Border.all(color: theme.colorScheme.outlineVariant),
          ),
          child: Row(
            children: [
              AppIconTile(icon: icon, color: accent, size: 48),
              const SizedBox(width: 14),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      title,
                      style: Theme.of(context).textTheme.bodyLarge!.copyWith(
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                    const SizedBox(height: 2),
                    Text(
                      subtitle,
                      style: Theme.of(context).textTheme.bodyMedium!.copyWith(
                        color: theme.colorScheme.onSurfaceVariant,
                      ),
                    ),
                  ],
                ),
              ),
              Icon(
                Icons.chevron_right_rounded,
                color: theme.colorScheme.onSurfaceVariant,
              ),
            ],
          ),
        ),
      ),
    );
  }
}
