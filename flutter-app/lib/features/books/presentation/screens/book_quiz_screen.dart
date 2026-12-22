import 'package:lexilingo_app/core/widgets/app_loader.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';
import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/widgets/lottie_loading_widget.dart';
import 'package:provider/provider.dart';

import '../../../../core/theme/app_theme.dart';
import '../providers/book_provider.dart';
import '../../domain/entities/book_entities.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';

/// Comprehension quiz for one section of a book (see [QuizSections]).
///
/// Loads quiz questions from the provider, lets user answer one at a time,
/// then shows score + XP earned on completion.
///
/// Phase 5: Book Reading — skill: gamification.
class BookQuizScreen extends StatefulWidget {
  final int section;

  const BookQuizScreen({super.key, required this.section});

  @override
  State<BookQuizScreen> createState() => _BookQuizScreenState();
}

class _BookQuizScreenState extends State<BookQuizScreen> {
  int _currentQuestion = 0;
  int? _selectedAnswer;
  bool _answered = false;
  bool _requested = false;
  bool _grading = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) _load();
    });
  }

  void _load() {
    setState(() {
      _requested = true;
      _currentQuestion = 0;
      _selectedAnswer = null;
      _answered = false;
    });
    context.read<BookProvider>().loadChapterQuiz(widget.section);
  }

  /// The answer is graded on the server; until it replies the option stays
  /// selected but neither right nor wrong.
  Future<void> _selectAnswer(int index) async {
    if (_answered || _grading) return;
    setState(() {
      _selectedAnswer = index;
      _grading = true;
    });
    final provider = context.read<BookProvider>();
    final ok = await provider.submitQuizAnswer(_currentQuestion, index);
    if (!mounted) return;
    setState(() {
      _grading = false;
      _answered = ok;
      _selectedAnswer = ok ? provider.gradedAnswer(_currentQuestion) : null;
    });
    if (!ok) {
      AppNotifier.error('errors.submitFailed'.tr());
    }
  }

  void _nextQuestion(BookProvider provider) {
    final quiz = provider.currentQuiz;
    if (quiz == null || !_answered || provider.quizCompleted) return;

    if (_currentQuestion < quiz.questions.length - 1) {
      setState(() {
        _currentQuestion++;
        _selectedAnswer = null;
        _answered = false;
      });
    } else {
      provider.completeQuiz();
    }
  }

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    return Scaffold(
      backgroundColor: isDark
          ? AppColors.backgroundDark
          : AppColors.backgroundLight,
      appBar: AppBar(
        title: Text(
          'books.sectionQuizTitle'.tr(
            namedArgs: {'section': '${widget.section}'},
          ),
          style: Theme.of(
            context,
          ).textTheme.sectionTitle?.copyWith(fontWeight: FontWeight.w700),
        ),
        backgroundColor: Colors.transparent,
        elevation: 0,
      ),
      body: SafeArea(
        top: false,
        child: LayoutBuilder(
          builder: (context, box) {
            final wide =
                box.maxWidth >= 940 &&
                box.maxHeight >= 460 &&
                MediaQuery.textScalerOf(context).scale(16) <= 22;
            return ContentWidth(
              maxWidth: wide ? 1100 : ContentWidth.reading,
              child: Consumer<BookProvider>(
                builder: (context, provider, _) {
                  // Until the load has begun the provider still holds the previous
                  // chapter's quiz, which would flash as this chapter's.
                  if (!_requested || provider.isQuizLoading) {
                    return const Center(child: LottieLoadingWidget.medium());
                  }

                  if (provider.quizCompleted) {
                    return _buildResultScreen(context, provider, isDark, wide);
                  }

                  final quiz = provider.currentQuiz;
                  if (quiz == null || quiz.questions.isEmpty) {
                    return Center(
                      child: Column(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Text(
                            'books.quizNotAvailable'.tr(),
                            style: TextStyle(
                              color: isDark
                                  ? Colors.white54
                                  : Theme.of(
                                      context,
                                    ).colorScheme.onSurfaceVariant,
                            ),
                          ),
                          const SizedBox(height: AppSpacing.lg),
                          OutlinedButton(
                            onPressed: _load,
                            child: Text('common.retry'.tr()),
                          ),
                        ],
                      ),
                    );
                  }

                  final question = quiz.questions[_currentQuestion];
                  return _buildQuestionView(
                    context,
                    wide,
                    question,
                    quiz,
                    isDark,
                  );
                },
              ),
            );
          },
        ),
      ),
    );
  }

  Widget _buildQuestionView(
    BuildContext context,
    bool wide,
    BookQuizQuestion question,
    BookQuiz quiz,
    bool isDark,
  ) {
    final accentColor = AppColorRoles.primary(isDark);
    final total = quiz.questions.length;
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final provider = context.read<BookProvider>();
    final title = provider.currentBook?.title;
    final prompt = Material(
      color: colors.primaryContainer,
      borderRadius: BorderRadius.circular(22),
      child: Padding(
        padding: EdgeInsets.all(wide ? 24 : 16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            if (title != null && title.isNotEmpty) ...[
              Row(
                children: [
                  Icon(
                    Icons.menu_book_rounded,
                    size: 20,
                    color: colors.onPrimaryContainer,
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      title,
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: theme.textTheme.labelLarge?.copyWith(
                        color: colors.onPrimaryContainer,
                      ),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 12),
            ],
            Text(
              question.question,
              style: theme.textTheme.titleLarge?.copyWith(
                fontSize: wide ? 23 : 18,
                fontWeight: FontWeight.bold,
                height: 1.4,
                color: colors.onPrimaryContainer,
              ),
            ),
          ],
        ),
      ),
    );
    final options = Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        for (final (i, option) in question.options.indexed)
          _OptionTile(
            option: option,
            index: i,
            selected: _selectedAnswer == i,
            answered: _answered,
            grading: _grading && _selectedAnswer == i,
            isCorrect: question.correctIndex == i,
            onTap: () => _selectAnswer(i),
            isDark: isDark,
          ),
        if (_answered && question.explanation.isNotEmpty)
          Material(
            color: colors.surfaceContainerHigh,
            borderRadius: BorderRadius.circular(14),
            child: Padding(
              padding: const EdgeInsets.all(14),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Icon(
                    Icons.info_outline_rounded,
                    color: accentColor,
                    size: 20,
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Text(
                      question.explanation,
                      style: theme.textTheme.bodyMedium?.copyWith(height: 1.5),
                    ),
                  ),
                ],
              ),
            ),
          ),
      ],
    );
    final next = Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        if (provider.completionFailed)
          Text(
            'errors.submitFailed'.tr(),
            style: TextStyle(color: colors.error),
            textAlign: TextAlign.center,
          ),
        SizedBox(
          width: double.infinity,
          child: FilledButton(
            onPressed: provider.completingQuiz
                ? null
                : () => _nextQuestion(provider),
            style: FilledButton.styleFrom(
              backgroundColor: accentColor,
              foregroundColor: Theme.of(context).colorScheme.onPrimary,
              padding: const EdgeInsets.symmetric(vertical: 14),
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(AppRadius.md),
              ),
            ),
            child: provider.completingQuiz
                ? const SizedBox.square(dimension: 20, child: AppLoader())
                : Text(
                    provider.completionFailed
                        ? 'common.retry'.tr()
                        : _currentQuestion < quiz.questions.length - 1
                        ? 'books.nextQuestion'.tr()
                        : 'books.seeResults'.tr(),
                    style: const TextStyle(fontWeight: FontWeight.w700),
                  ),
          ),
        ),
      ],
    );
    final pin =
        MediaQuery.sizeOf(context).height >= 460 &&
        MediaQuery.textScalerOf(context).scale(16) <= 24;
    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 8, 16, 16),
      child: Column(
        children: [
          Row(
            children: [
              Expanded(
                child: LinearProgressIndicator(
                  value: (_currentQuestion + (_answered ? 1 : 0)) / total,
                  minHeight: 8,
                  borderRadius: BorderRadius.circular(8),
                ),
              ),
              const SizedBox(width: 14),
              Text(
                '${_currentQuestion + 1}/$total',
                style: theme.textTheme.labelLarge,
              ),
            ],
          ),
          const SizedBox(height: 16),
          Expanded(
            child: Align(
              alignment: wide ? const Alignment(0, -.3) : Alignment.topCenter,
              child: SingleChildScrollView(
                key: ValueKey(_currentQuestion),
                child: wide
                    ? Row(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Expanded(flex: 5, child: prompt),
                          const SizedBox(width: 24),
                          Expanded(flex: 6, child: options),
                        ],
                      )
                    : Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          prompt,
                          const SizedBox(height: 16),
                          options,
                          if (_answered && !pin) ...[
                            const SizedBox(height: 12),
                            next,
                          ],
                        ],
                      ),
              ),
            ),
          ),
          if (_answered && pin) ...[
            const SizedBox(height: 12),
            Align(
              alignment: Alignment.centerRight,
              child: ConstrainedBox(
                constraints: BoxConstraints(
                  maxWidth: wide ? 568 : double.infinity,
                ),
                child: next,
              ),
            ),
          ],
        ],
      ),
    );
  }

  Widget _buildResultScreen(
    BuildContext context,
    BookProvider provider,
    bool isDark,
    bool wide,
  ) {
    final quiz = provider.currentQuiz;
    final total = quiz?.questions.length ?? 0;
    final score = provider.quizScore;
    final pct = total > 0 ? score / total : 0.0;

    final resultIcon = pct >= 0.8
        ? Icons.celebration_rounded
        : pct >= 0.6
        ? Icons.thumb_up_rounded
        : Icons.menu_book_rounded;
    final resultIconColor = pct >= 0.8
        ? AppColors.warning
        : pct >= 0.6
        ? context.status.success
        : AppColorRoles.primary(isDark);
    final msg = pct >= 0.8
        ? 'books.quizExcellent'.tr()
        : pct >= 0.6
        ? 'books.quizGood'.tr()
        : 'books.quizKeepReading'.tr();

    final xpEarned = provider.quizXpAwarded ?? 0;
    final accentColor = AppColorRoles.primary(isDark);
    final summary = Material(
      color: Theme.of(context).colorScheme.surfaceContainerLow,
      borderRadius: BorderRadius.circular(22),
      child: Padding(
        padding: const EdgeInsets.all(20),
        child: Column(
          children: [
            Icon(resultIcon, size: 56, color: resultIconColor),
            const SizedBox(height: AppSpacing.lg),
            Text(
              msg,
              style: Theme.of(context).textTheme.headlineSmall?.copyWith(
                fontWeight: FontWeight.w800,
                color: isDark
                    ? AppColors.onGradient
                    : Theme.of(context).colorScheme.onSurface,
              ),
            ),
            const SizedBox(height: AppSpacing.sm),
            Text(
              'books.quizScore'.tr(
                namedArgs: {'score': '$score', 'total': '$total'},
              ),
              style: Theme.of(context).textTheme.bodyLarge?.copyWith(
                color: isDark
                    ? Colors.white60
                    : Theme.of(context).colorScheme.onSurfaceVariant,
              ),
            ),
            const SizedBox(height: AppSpacing.xl),
            if (xpEarned > 0)
              Container(
                padding: const EdgeInsets.symmetric(
                  horizontal: 20,
                  vertical: AppSpacing.md,
                ),
                decoration: BoxDecoration(
                  color: accentColor.withValues(alpha: 0.1),
                  borderRadius: BorderRadius.circular(AppRadius.lg),
                  border: Border.all(color: accentColor.withValues(alpha: 0.3)),
                ),
                child: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Icon(Icons.bolt_rounded, color: accentColor),
                    const SizedBox(width: 6),
                    Flexible(
                      child: Text(
                        'games.xpEarned'.tr(namedArgs: {'xp': '$xpEarned'}),
                        style: Theme.of(context).textTheme.bodyLarge?.copyWith(
                          color: accentColor,
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            const SizedBox(height: 20),
            SizedBox(
              width: double.infinity,
              child: FilledButton(
                onPressed: () => Navigator.pop(context),
                style: FilledButton.styleFrom(
                  backgroundColor: accentColor,
                  foregroundColor: Theme.of(context).colorScheme.onPrimary,
                  padding: const EdgeInsets.symmetric(vertical: 14),
                  shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(AppRadius.md),
                  ),
                ),
                child: Text(
                  'books.backToBook'.tr(),
                  style: const TextStyle(fontWeight: FontWeight.w700),
                ),
              ),
            ),
          ],
        ),
      ),
    );
    final review = Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        if (quiz != null)
          for (final (i, q) in quiz.questions.indexed)
            if (q.isGraded && q.correctIndex < q.options.length)
              Padding(
                padding: const EdgeInsets.only(bottom: 12),
                child: Material(
                  color: Theme.of(context).colorScheme.surface,
                  borderRadius: BorderRadius.circular(16),
                  child: Padding(
                    padding: const EdgeInsets.all(16),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          '${i + 1}. ${q.question}',
                          style: Theme.of(context).textTheme.titleSmall
                              ?.copyWith(fontWeight: FontWeight.bold),
                        ),
                        const SizedBox(height: 8),
                        if (provider.gradedAnswer(i) case final selected?
                            when selected != q.correctIndex &&
                                selected >= 0 &&
                                selected < q.options.length)
                          _answerLine(context, q.options[selected], false),
                        _answerLine(context, q.options[q.correctIndex], true),
                        if (q.explanation.isNotEmpty) ...[
                          const SizedBox(height: 8),
                          Text(q.explanation),
                        ],
                      ],
                    ),
                  ),
                ),
              ),
      ],
    );
    return SingleChildScrollView(
      padding: const EdgeInsets.all(16),
      child: wide
          ? Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Expanded(flex: 4, child: summary),
                const SizedBox(width: 20),
                Expanded(flex: 6, child: review),
              ],
            )
          : Column(children: [summary, const SizedBox(height: 16), review]),
    );
  }

  Widget _answerLine(BuildContext context, String answer, bool correct) => Row(
    children: [
      Icon(
        correct ? Icons.check_circle_rounded : Icons.cancel_rounded,
        color: correct
            ? context.status.success
            : Theme.of(context).colorScheme.error,
        size: 18,
      ),
      const SizedBox(width: 8),
      Expanded(child: Text(answer)),
    ],
  );
}

class _OptionTile extends StatelessWidget {
  final String option;
  final int index;
  final bool selected;
  final bool answered;

  /// This answer was sent and its result has not come back.
  final bool grading;
  final bool isCorrect;
  final VoidCallback onTap;
  final bool isDark;

  const _OptionTile({
    required this.option,
    required this.index,
    required this.selected,
    required this.answered,
    required this.grading,
    required this.isCorrect,
    required this.onTap,
    required this.isDark,
  });

  @override
  Widget build(BuildContext context) {
    final accentColor = AppColorRoles.primary(isDark);
    final bool showGreen = answered && isCorrect;
    final bool showRed = answered && selected && !isCorrect;

    Color borderColor;
    Color bgColor;
    Color textColor;

    if (showGreen) {
      borderColor = context.status.success;
      bgColor = context.status.success.withValues(alpha: 0.12);
      textColor = context.status.success;
    } else if (showRed) {
      borderColor = Theme.of(context).colorScheme.error;
      bgColor = Colors.red.withValues(alpha: 0.1);
      textColor = Theme.of(context).colorScheme.error;
    } else if (selected) {
      borderColor = accentColor;
      bgColor = accentColor.withValues(alpha: 0.08);
      textColor = isDark
          ? AppColors.onGradient
          : Theme.of(context).colorScheme.onSurface;
    } else {
      borderColor = isDark ? Colors.white24 : AppColors.grey300;
      bgColor = isDark ? AppColors.surfaceDarkElevated : AppColors.onGradient;
      textColor = isDark
          ? AppColors.onGradient
          : Theme.of(context).colorScheme.onSurface;
    }

    return InkWell(
      onTap: answered ? null : onTap,
      child: AnimatedContainer(
        duration: const Duration(milliseconds: 180),
        margin: const EdgeInsets.only(bottom: 10),
        padding: const EdgeInsets.symmetric(
          horizontal: AppSpacing.lg,
          vertical: 13,
        ),
        decoration: BoxDecoration(
          color: bgColor,
          borderRadius: BorderRadius.circular(AppRadius.md),
          border: Border.all(color: borderColor, width: 1.5),
        ),
        child: Row(
          children: [
            // Option label (A, B, C, D)
            Container(
              width: 26,
              height: 26,
              decoration: BoxDecoration(
                color: showGreen
                    ? context.status.success
                    : showRed
                    ? Theme.of(context).colorScheme.error
                    : selected
                    ? accentColor
                    : (isDark ? Colors.white12 : AppColors.grey200),
                shape: BoxShape.circle,
              ),
              child: Center(
                child: grading
                    ? AppLoader(size: 20)
                    : Text(
                        String.fromCharCode(65 + index), // A, B, C, D
                        style: Theme.of(context).textTheme.bodySmall?.copyWith(
                          fontWeight: FontWeight.w700,
                          color: showGreen
                              ? context.status.onSuccess
                              : showRed
                              ? Theme.of(context).colorScheme.onError
                              : selected
                              ? Theme.of(context).colorScheme.onPrimary
                              : (isDark
                                    ? Colors.white60
                                    : Theme.of(
                                        context,
                                      ).colorScheme.onSurfaceVariant),
                        ),
                      ),
              ),
            ),
            const SizedBox(width: AppSpacing.md),
            Expanded(
              child: Text(
                option,
                style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                  height: 1.4,
                  fontWeight: (showGreen || showRed)
                      ? FontWeight.w600
                      : FontWeight.normal,
                  color: textColor,
                ),
              ),
            ),
            if (showGreen)
              Icon(
                Icons.check_circle_rounded,
                color: context.status.success,
                size: 20,
              ),
            if (showRed)
              Icon(
                Icons.cancel_rounded,
                color: Theme.of(context).colorScheme.error,
                size: 20,
              ),
          ],
        ),
      ),
    );
  }
}
