import 'package:lexilingo_app/core/ui/app_notifier.dart';
import 'package:lexilingo_app/core/widgets/cefr_badge.dart';
import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/widgets/lottie_loading_widget.dart';
import 'package:provider/provider.dart';
import '../../../../core/theme/app_theme.dart';
import '../../domain/entities/news_entities.dart';
import '../providers/news_provider.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';

/// News Quiz Screen — comprehension quiz after reading an article.
///
/// Features:
/// - Multiple choice questions (comprehension, vocabulary, grammar)
/// - Immediate answer feedback with explanations
/// - Score summary with XP reward
///
/// Phase 2: News Reading.
class NewsQuizScreen extends StatefulWidget {
  final NewsArticle article;

  const NewsQuizScreen({super.key, required this.article});

  @override
  State<NewsQuizScreen> createState() => _NewsQuizScreenState();
}

class _NewsQuizScreenState extends State<NewsQuizScreen>
    with TickerProviderStateMixin {
  late final AnimationController _fadeController;
  final _questionKeys = <int, GlobalKey>{};
  final _listKey = GlobalKey();
  bool _requested = false;

  @override
  void initState() {
    super.initState();
    _fadeController = AnimationController(
      vsync: this,
      duration: const Duration(milliseconds: 400),
    )..forward();

    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      _requested = true;
      context.read<NewsProvider>().loadQuiz(
        widget.article.id,
        article: widget.article,
      );
    });
  }

  @override
  void dispose() {
    _fadeController.dispose();
    // Don't resetQuiz here - let the provider keep state for re-entry
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final accent = Theme.of(context).colorScheme.primary;

    return Scaffold(
      backgroundColor: isDark
          ? AppColors.backgroundDark
          : AppColors.backgroundLight,
      appBar: AppBar(
        title: Text(
          'newsQuiz.title'.tr(),
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
        ),
        leading: IconButton(
          onPressed: () {
            context.read<NewsProvider>().resetQuiz();
            Navigator.pop(context);
          },
          icon: const Icon(Icons.close_rounded),
        ),
      ),
      body: SafeArea(
        top: false,
        child: LayoutBuilder(
          builder: (context, box) {
            final wide =
                box.maxWidth >= 960 &&
                box.maxHeight >= 450 &&
                MediaQuery.textScalerOf(context).scale(16) <= 22;
            return ContentWidth(
              maxWidth: wide ? ContentWidth.wide : ContentWidth.reading,
              child: FadeTransition(
                opacity: _fadeController,
                child: Consumer<NewsProvider>(
                  builder: (context, provider, _) {
                    if (!_requested || provider.isLoadingQuiz) {
                      return const Center(child: LottieLoadingWidget.medium());
                    }

                    if (provider.currentQuiz == null ||
                        provider.currentQuiz!.questions.isEmpty) {
                      return Center(
                        child: SingleChildScrollView(
                          child: Column(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              Icon(
                                Icons.quiz_outlined,
                                size: 64,
                                color: Theme.of(
                                  context,
                                ).colorScheme.onSurfaceVariant,
                              ),
                              const SizedBox(height: AppSpacing.md),
                              Text(
                                'newsQuiz.quizNotAvailable'.tr(),
                                style: Theme.of(context).textTheme.bodyLarge
                                    ?.copyWith(
                                      color: Theme.of(
                                        context,
                                      ).colorScheme.onSurfaceVariant,
                                    ),
                              ),
                              const SizedBox(height: AppSpacing.lg),
                              OutlinedButton(
                                onPressed: () => provider.loadQuiz(
                                  widget.article.id,
                                  article: widget.article,
                                ),
                                child: Text('common.retry'.tr()),
                              ),
                            ],
                          ),
                        ),
                      );
                    }

                    if (provider.quizSubmitted) {
                      return _buildResultsView(provider, wide);
                    }
                    return _buildQuizView(provider, accent, isDark, wide);
                  },
                ),
              ),
            );
          },
        ),
      ),
    );
  }

  Widget _articleHeading(bool wide) {
    final article = widget.article;
    final theme = Theme.of(context);
    return Row(
      children: [
        Icon(
          Icons.newspaper_rounded,
          color: theme.colorScheme.primary,
          size: wide ? 36 : 26,
        ),
        const SizedBox(width: 12),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Wrap(
                spacing: AppSpacing.sm,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  if (article.cefrLevel.isNotEmpty)
                    CefrBadge(
                      level: article.cefrLevel,
                      size: CefrBadgeSize.small,
                    ),
                  if (article.sourceName.isNotEmpty)
                    Text(
                      article.sourceName,
                      style: theme.textTheme.labelMedium?.copyWith(
                        color: theme.colorScheme.primary,
                      ),
                    ),
                ],
              ),
              Text(
                article.title,
                style: theme.textTheme.titleMedium?.copyWith(
                  fontWeight: FontWeight.bold,
                ),
                maxLines: wide ? 5 : 3,
                overflow: TextOverflow.ellipsis,
              ),
            ],
          ),
        ),
      ],
    );
  }

  Widget _buildQuizView(
    NewsProvider provider,
    Color accent,
    bool isDark,
    bool wide,
  ) {
    final questions = provider.currentQuiz!.questions;
    final count = provider.answers.length;
    final theme = Theme.of(context);
    final progress = Row(
      children: [
        Text(
          '$count/${questions.length}',
          style: theme.textTheme.titleSmall?.copyWith(
            fontWeight: FontWeight.bold,
          ),
        ),
        const SizedBox(width: 12),
        Expanded(
          child: LinearProgressIndicator(
            value: count / questions.length,
            minHeight: 8,
            borderRadius: BorderRadius.circular(8),
          ),
        ),
      ],
    );
    final submit = SizedBox(
      width: double.infinity,
      child: FilledButton(
        onPressed: count != questions.length || provider.isSubmittingQuiz
            ? null
            : () async {
                await provider.submitQuiz();
                if (mounted && provider.quizError != null) {
                  AppNotifier.error('errors.submitFailed'.tr());
                }
              },
        style: FilledButton.styleFrom(padding: const EdgeInsets.all(14)),
        child: provider.isSubmittingQuiz
            ? SizedBox.square(
                dimension: 20,
                child: CircularProgressIndicator(
                  color: theme.colorScheme.onSurfaceVariant,
                  strokeWidth: 2,
                ),
              )
            : Text('newsQuiz.submitAnswers'.tr()),
      ),
    );
    final short =
        MediaQuery.sizeOf(context).height < 440 ||
        MediaQuery.textScalerOf(context).scale(16) > 24;
    final list = SingleChildScrollView(
      key: _listKey,
      primary: false,
      padding: const EdgeInsets.symmetric(horizontal: 16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          if (!wide) ...[_articleHeading(false), const SizedBox(height: 14)],
          for (final (i, q) in questions.indexed)
            KeyedSubtree(
              key: _questionKeys.putIfAbsent(q.id, () => GlobalKey()),
              child: _buildQuestionCard(q, provider, accent, isDark, i + 1),
            ),
          if (!wide && short) submit,
        ],
      ),
    );
    if (!wide) {
      return Padding(
        padding: const EdgeInsets.symmetric(vertical: 8),
        child: Column(
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
              child: progress,
            ),
            Expanded(child: list),
            if (!short)
              Padding(
                padding: const EdgeInsets.fromLTRB(16, 8, 16, 4),
                child: submit,
              ),
          ],
        ),
      );
    }
    return Padding(
      padding: const EdgeInsets.only(top: 16, left: 16),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SizedBox(
            width: 340,
            child: SingleChildScrollView(
              primary: false,
              child: Material(
                color: theme.colorScheme.surfaceContainerLow,
                borderRadius: BorderRadius.circular(20),
                child: Padding(
                  padding: const EdgeInsets.all(18),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      _articleHeading(true),
                      const SizedBox(height: 20),
                      progress,
                      const SizedBox(height: 18),
                      Wrap(
                        spacing: 8,
                        runSpacing: 8,
                        children: [
                          for (final (i, q) in questions.indexed)
                            ChoiceChip(
                              label: Text('${i + 1}'),
                              selected: provider.answers.containsKey(q.id),
                              onSelected: (_) {
                                final target =
                                    _questionKeys[q.id]?.currentContext;
                                if (target != null) {
                                  Scrollable.ensureVisible(
                                    target,
                                    duration:
                                        MediaQuery.disableAnimationsOf(context)
                                        ? Duration.zero
                                        : const Duration(milliseconds: 240),
                                    curve: Curves.easeOut,
                                  );
                                }
                              },
                            ),
                        ],
                      ),
                      const SizedBox(height: 18),
                      submit,
                    ],
                  ),
                ),
              ),
            ),
          ),
          Expanded(child: list),
        ],
      ),
    );
  }

  Widget _buildQuestionCard(
    QuizQuestion question,
    NewsProvider provider,
    Color accent,
    bool isDark,
    int number,
  ) {
    final selectedAnswer = provider.answers[question.id];
    final typeColor = switch (question.type) {
      'vocabulary' =>
        isDark
            ? Color.lerp(
                AppColors.purple,
                Theme.of(context).colorScheme.onSurface,
                0.65,
              )!
            : AppColors.purple,
      'grammar' => context.status.onWarningContainer,
      _ => isDark ? AppColors.primaryDarkMode : AppColors.primaryDark,
    };

    return Container(
      margin: const EdgeInsets.only(bottom: 20),
      padding: const EdgeInsets.all(AppSpacing.lg),
      decoration: BoxDecoration(
        color: isDark
            ? AppColors.onGradient.withValues(alpha: 0.05)
            : Theme.of(context).colorScheme.surface,
        borderRadius: BorderRadius.circular(AppRadius.lg),
        boxShadow: [
          if (!isDark)
            BoxShadow(
              color: Theme.of(
                context,
              ).colorScheme.shadow.withValues(alpha: 0.04),

              blurRadius: 8,
              offset: const Offset(0, 2),
            ),
        ],
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          // Question type badge
          Container(
            padding: const EdgeInsets.symmetric(
              horizontal: AppSpacing.sm,
              vertical: 3,
            ),
            decoration: BoxDecoration(
              color: typeColor.withValues(alpha: 0.1),
              borderRadius: BorderRadius.circular(AppRadius.sm),
            ),
            child: Text(
              '$number · ${question.type.toUpperCase()}',
              style: Theme.of(context).textTheme.labelSmall?.copyWith(
                color: typeColor,
                fontWeight: FontWeight.w700,
                letterSpacing: 0.5,
              ),
            ),
          ),
          const SizedBox(height: 10),

          // Question text
          Text(
            question.question,
            style: Theme.of(context).textTheme.bodyLarge?.copyWith(
              fontWeight: FontWeight.w600,
              height: 1.4,
            ),
          ),
          const SizedBox(height: 14),

          // Options
          ...question.options.asMap().entries.map((entry) {
            final index = entry.key;
            final option = entry.value;
            final isSelected = selectedAnswer == index;

            return Padding(
              padding: const EdgeInsets.only(bottom: AppSpacing.sm),
              child: InkWell(
                onTap: provider.isSubmittingQuiz
                    ? null
                    : () => provider.answerQuestion(question.id, index),
                child: AnimatedContainer(
                  duration: const Duration(milliseconds: 200),
                  padding: const EdgeInsets.all(14),
                  decoration: BoxDecoration(
                    color: isSelected
                        ? accent.withValues(alpha: 0.08)
                        : (isDark
                              ? AppColors.onGradient.withValues(alpha: 0.03)
                              : AppColors.grey50),
                    borderRadius: BorderRadius.circular(AppRadius.md),
                    border: Border.all(
                      color: isSelected
                          ? accent
                          : (isDark
                                ? AppColors.onGradient.withValues(alpha: 0.08)
                                : Theme.of(context).colorScheme.outlineVariant),

                      width: isSelected ? 2 : 1,
                    ),
                  ),
                  child: Row(
                    children: [
                      // Letter badge
                      Container(
                        width: 28,
                        height: 28,
                        decoration: BoxDecoration(
                          color: isSelected
                              ? accent
                              : (isDark
                                    ? AppColors.onGradient.withValues(
                                        alpha: 0.06,
                                      )
                                    : AppColors.grey100),
                          shape: BoxShape.circle,
                        ),
                        child: Center(
                          child: Text(
                            String.fromCharCode(65 + index), // A, B, C, D
                            style: Theme.of(context).textTheme.bodySmall
                                ?.copyWith(
                                  color: isSelected
                                      ? Theme.of(context).colorScheme.onPrimary
                                      : (isDark
                                            ? AppColors.onGradient.withValues(
                                                alpha: 0.54,
                                              )
                                            : Theme.of(
                                                context,
                                              ).colorScheme.onSurfaceVariant),
                                  fontWeight: FontWeight.w700,
                                ),
                          ),
                        ),
                      ),
                      const SizedBox(width: AppSpacing.md),
                      Expanded(
                        child: Text(
                          option,
                          style: Theme.of(context).textTheme.bodyMedium
                              ?.copyWith(
                                fontWeight: isSelected
                                    ? FontWeight.w600
                                    : FontWeight.normal,
                              ),
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            );
          }),
        ],
      ),
    );
  }

  // ──────────────────────────────────────
  //  Results View
  // ──────────────────────────────────────

  Widget _buildResultsView(NewsProvider provider, bool wide) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final score = provider.quizScore;
    final total = provider.quizTotal;
    final percentage = total == 0 ? 0 : (100 * score / total).round();
    final summary = Material(
      color: colors.surfaceContainerLow,
      borderRadius: BorderRadius.circular(22),
      child: Padding(
        padding: const EdgeInsets.all(20),
        child: Column(
          children: [
            _articleHeading(wide),
            const Divider(height: 32),
            Text(
              '$score/$total',
              style: theme.textTheme.displaySmall?.copyWith(
                color: colors.primary,
                fontWeight: FontWeight.w800,
              ),
            ),
            Text('$percentage%', style: theme.textTheme.titleMedium),
            const SizedBox(height: 12),
            Text(
              _resultMessage(percentage),
              style: theme.textTheme.titleLarge?.copyWith(
                fontWeight: FontWeight.w800,
              ),
              textAlign: TextAlign.center,
            ),
            const SizedBox(height: 8),
            Text(_resultSubMessage(percentage), textAlign: TextAlign.center),
            if (provider.quizXpAwarded > 0) ...[
              const SizedBox(height: 14),
              Text(
                '+${provider.quizXpAwarded} XP',
                style: theme.textTheme.titleLarge?.copyWith(
                  color: colors.primary,
                  fontWeight: FontWeight.bold,
                ),
              ),
            ],
            const SizedBox(height: 16),
            FilledButton(
              onPressed: () {
                provider.resetQuiz();
                Navigator.pop(context);
              },
              child: Text('newsQuiz.done'.tr()),
            ),
          ],
        ),
      ),
    );
    final review = Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        for (final (i, q) in provider.currentQuiz!.questions.indexed)
          _reviewQuestion(q, i + 1, provider.answers[q.id]),
      ],
    );
    return SingleChildScrollView(
      padding: const EdgeInsets.all(16),
      child: wide
          ? Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Expanded(flex: 4, child: summary),
                const SizedBox(width: 22),
                Expanded(flex: 7, child: review),
              ],
            )
          : Column(children: [summary, const SizedBox(height: 16), review]),
    );
  }

  Widget _reviewQuestion(QuizQuestion q, int number, int? selected) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final graded = q.isGraded && q.correctIndex < q.options.length;
    final correct = selected == q.correctIndex;
    return Padding(
      padding: const EdgeInsets.only(bottom: 12),
      child: Material(
        color: colors.surface,
        borderRadius: BorderRadius.circular(18),
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(
                '$number. ${q.question}',
                style: theme.textTheme.titleSmall?.copyWith(
                  fontWeight: FontWeight.bold,
                ),
              ),
              if (selected != null &&
                  selected >= 0 &&
                  selected < q.options.length) ...[
                const SizedBox(height: 10),
                Row(
                  children: [
                    Icon(
                      !graded
                          ? Icons.radio_button_checked
                          : correct
                          ? Icons.check_circle_rounded
                          : Icons.cancel_rounded,
                      color: !graded
                          ? colors.primary
                          : correct
                          ? context.status.success
                          : colors.error,
                      size: 20,
                    ),
                    const SizedBox(width: 8),
                    Expanded(child: Text(q.options[selected])),
                  ],
                ),
              ],
              if (graded && !correct) ...[
                const SizedBox(height: 8),
                Text(
                  'newsQuiz.correct'.tr(
                    namedArgs: {'answer': q.options[q.correctIndex]},
                  ),
                  style: theme.textTheme.bodyMedium?.copyWith(
                    color: context.status.success,
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ],
              if (q.explanation.isNotEmpty) ...[
                const SizedBox(height: 10),
                Text(
                  q.explanation,
                  style: theme.textTheme.bodyMedium?.copyWith(
                    color: colors.onSurfaceVariant,
                    height: 1.5,
                  ),
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }

  String _resultMessage(int percentage) {
    if (percentage >= 80) return 'newsQuiz.excellentMessage'.tr();
    if (percentage >= 60) return 'newsQuiz.goodJobMessage'.tr();
    if (percentage >= 40) return 'newsQuiz.keepPracticingMessage'.tr();
    return 'newsQuiz.dontGiveUpMessage'.tr();
  }

  String _resultSubMessage(int percentage) {
    if (percentage >= 80) {
      return 'newsQuiz.excellentSub'.tr();
    }
    if (percentage >= 60) {
      return 'newsQuiz.goodJobSub'.tr();
    }
    if (percentage >= 40) {
      return 'newsQuiz.keepPracticingSub'.tr();
    }
    return 'newsQuiz.dontGiveUpSub'.tr();
  }
}
