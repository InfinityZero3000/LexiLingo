import 'package:lexilingo_app/core/fx/engagement_cue.dart';
import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/widgets/widgets.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/quiz_question_entity.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/providers/quiz_provider.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/screens/session_complete_screen.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/widgets/quiz_option_card.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';

/// Quizlet-style multiple-choice review over FSRS-due words.
/// Tests each word in both directions (term ↔ meaning); results feed FSRS.
class QuizReviewScreen extends StatefulWidget {
  /// How the session is started. Defaults to FSRS-due words; deck/topic
  /// callers pass their own loader.
  final Future<void> Function(QuizProvider)? sessionStarter;

  const QuizReviewScreen({super.key, this.sessionStarter});

  @override
  State<QuizReviewScreen> createState() => _QuizReviewScreenState();
}

class _QuizReviewScreenState extends State<QuizReviewScreen> {
  bool _ready = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      final provider = context.read<QuizProvider>();
      if (!provider.hasSession && !provider.isLoading) {
        (widget.sessionStarter ?? (p) => p.startQuizSession())(provider);
      }
    });
  }

  Future<void> _handleAdvance(QuizProvider provider) async {
    if (!provider.isAnswered || provider.isComplete) return;
    final wasLast = provider.currentQuestionNumber >= provider.totalQuestions;
    if (wasLast) EngagementCue.deck.warm(context);
    provider.next();
    if (wasLast) {
      await provider.finishPending();
      if (mounted && provider.isComplete) setState(() => _ready = true);
    }
  }

  void _finish(QuizProvider provider) {
    if (!mounted ||
        !_ready ||
        !provider.isComplete ||
        ModalRoute.isCurrentOf(context) == false) {
      return;
    }
    _ready = false;
    final summary = provider.buildSummary();
    final deck = provider.completedDeck;
    Navigator.of(context).pushReplacement(
      MaterialPageRoute(
        builder: (_) => SessionCompleteScreen(
          session: summary,
          completedDeck: deck,
          isQuiz: true,
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: Theme.of(context).scaffoldBackgroundColor,
      appBar: AppBar(
        backgroundColor: Colors.transparent,
        elevation: 0,
        leading: IconButton(
          icon: const Icon(Icons.close),
          onPressed: () => _showExitDialog(context),
        ),
        title: Consumer<QuizProvider>(
          builder: (context, provider, _) {
            if (!provider.hasSession || provider.isComplete) {
              return const SizedBox.shrink();
            }
            return Text(
              '${provider.currentQuestionNumber} / ${provider.totalQuestions}',
              style: Theme.of(
                context,
              ).textTheme.bodyLarge!.copyWith(fontWeight: FontWeight.w600),
            );
          },
        ),
        centerTitle: true,
      ),
      body: SafeArea(
        child: ContentWidth(
          maxWidth: 1100,
          child: Consumer<QuizProvider>(
            builder: (context, provider, child) {
              if (provider.isLoading && !provider.hasSession) {
                return LoadingScreen(message: 'vocabQuiz.loading'.tr());
              }

              if (provider.errorMessage != null) {
                return _ErrorState(
                  message: provider.errorMessage!,
                  onRetry: () {
                    provider.clearError();
                    (widget.sessionStarter ?? (p) => p.startQuizSession())(
                      provider,
                    );
                  },
                );
              }

              final question = provider.currentQuestion;
              if (provider.isComplete) {
                if (_ready && ModalRoute.isCurrentOf(context) != false) {
                  WidgetsBinding.instance.addPostFrameCallback(
                    (_) => _finish(provider),
                  );
                }
                return Center(child: Text('flashcard.savingResults'.tr()));
              }
              if (question == null) {
                return Center(child: Text('vocabQuiz.empty'.tr()));
              }

              return _QuizBody(
                provider: provider,
                question: question,
                onAdvance: () => _handleAdvance(provider),
              );
            },
          ),
        ),
      ),
    );
  }

  void _showExitDialog(BuildContext context) {
    showDialog(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: Text('vocabQuiz.exitTitle'.tr()),
        content: Text('vocabQuiz.exitMessage'.tr()),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(dialogContext).pop(),
            child: Text('common.cancel'.tr()),
          ),
          TextButton(
            onPressed: () {
              Navigator.of(dialogContext).pop();
              Navigator.of(context).pop();
            },
            child: Text(
              'lesson.exit'.tr(),
              style: TextStyle(color: Theme.of(context).colorScheme.error),
            ),
          ),
        ],
      ),
    );
  }
}

class _QuizBody extends StatelessWidget {
  final QuizProvider provider;
  final QuizQuestionEntity question;
  final VoidCallback onAdvance;

  const _QuizBody({
    required this.provider,
    required this.question,
    required this.onAdvance,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final answered = provider.isAnswered;
    final isTerm = question.direction == QuizDirection.termToMeaning;
    final promptLabel = isTerm
        ? 'vocabQuiz.term'.tr()
        : 'vocabQuiz.definition'.tr();

    final colors = theme.colorScheme;
    final card = question.card.vocabularyItem;
    final examples = card.examples;
    final progress =
        (provider.currentQuestionNumber - (answered ? 0 : 1)) /
        provider.totalQuestions;
    return LayoutBuilder(
      builder: (context, box) {
        final scale = MediaQuery.textScalerOf(context).scale(16);
        final wide = box.maxWidth >= 940 && box.maxHeight >= 480 && scale <= 22;
        final pin = box.maxHeight >= 390 && scale <= 24;
        final feedback = _FeedbackBar(provider: provider, onAdvance: onAdvance);
        final prompt = Material(
          color: colors.primaryContainer,
          borderRadius: BorderRadius.circular(24),
          child: Padding(
            padding: EdgeInsets.all(wide ? 28 : 18),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Image.asset(
                      'assets/badges/quiz-champion.png',
                      width: wide ? 72 : 44,
                      height: wide ? 72 : 44,
                      excludeFromSemantics: true,
                    ),
                    const SizedBox(width: 12),
                    Expanded(
                      child: Text(
                        promptLabel,
                        style: theme.textTheme.labelLarge?.copyWith(
                          color: colors.onPrimaryContainer,
                          fontWeight: FontWeight.w800,
                          letterSpacing: .6,
                        ),
                      ),
                    ),
                  ],
                ),
                SizedBox(height: wide ? 24 : 12),
                Text(
                  question.prompt,
                  style: theme.textTheme.titleLarge?.copyWith(
                    fontSize: isTerm ? (wide ? 34 : 27) : 20,
                    height: 1.35,
                    fontWeight: isTerm ? FontWeight.w800 : FontWeight.w600,
                    color: colors.onPrimaryContainer,
                  ),
                ),
                if (isTerm &&
                    card.pronunciation?.trim().isNotEmpty == true) ...[
                  const SizedBox(height: 8),
                  Text(
                    card.pronunciation!.trim(),
                    style: theme.textTheme.bodyLarge?.copyWith(
                      color: colors.onPrimaryContainer,
                    ),
                  ),
                ],
                if (answered && examples.isNotEmpty) ...[
                  Divider(
                    height: 28,
                    color: colors.onPrimaryContainer.withValues(alpha: .2),
                  ),
                  Text(
                    examples.first,
                    style: theme.textTheme.bodyMedium?.copyWith(
                      color: colors.onPrimaryContainer,
                      height: 1.55,
                      fontStyle: FontStyle.italic,
                    ),
                  ),
                ],
              ],
            ),
          ),
        );
        final answers = Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              'vocabQuiz.chooseCorrect'.tr(),
              style: theme.textTheme.titleMedium?.copyWith(
                fontWeight: FontWeight.bold,
              ),
            ),
            const SizedBox(height: 8),
            ...List.generate(question.options.length, (i) {
              final option = question.options[i];
              return QuizOptionCard(
                index: i + 1,
                text: option.text,
                answered: answered,
                isCorrect: option.isCorrect,
                isSelected: provider.selectedIndex == i,
                onTap: answered ? null : () => provider.answer(i),
              );
            }),
          ],
        );
        return ContentWidth(
          maxWidth: wide ? 1100 : ContentWidth.reading,
          child: Column(
            children: [
              Padding(
                padding: const EdgeInsets.fromLTRB(18, 4, 18, 12),
                child: LinearProgressIndicator(
                  value: progress,
                  minHeight: 8,
                  borderRadius: BorderRadius.circular(12),
                  backgroundColor: colors.surfaceContainerHighest,
                  color: colors.primary,
                  semanticsLabel: 'vocabQuiz.title'.tr(),
                ),
              ),
              Expanded(
                child: SingleChildScrollView(
                  key: ObjectKey(question),
                  padding: EdgeInsets.fromLTRB(
                    16,
                    wide ? ((box.maxHeight - 500) * .4).clamp(20.0, 132.0) : 4,
                    16,
                    18,
                  ),
                  child: wide
                      ? Row(
                          crossAxisAlignment: CrossAxisAlignment.center,
                          children: [
                            Expanded(flex: 5, child: prompt),
                            const SizedBox(width: 26),
                            Expanded(flex: 6, child: answers),
                          ],
                        )
                      : Column(
                          crossAxisAlignment: CrossAxisAlignment.stretch,
                          children: [
                            prompt,
                            const SizedBox(height: 20),
                            answers,
                            if (answered && !pin) feedback,
                          ],
                        ),
                ),
              ),
              if (answered && pin) feedback,
            ],
          ),
        );
      },
    );
  }
}

class _FeedbackBar extends StatelessWidget {
  final QuizProvider provider;
  final VoidCallback onAdvance;

  const _FeedbackBar({required this.provider, required this.onAdvance});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final selected = provider.selectedIndex;
    final isCorrect =
        selected != null &&
        provider.currentQuestion!.options[selected].isCorrect;
    final color = isCorrect
        ? context.status.success
        : Theme.of(context).colorScheme.error;
    final isLast = provider.currentQuestionNumber >= provider.totalQuestions;

    return Container(
      padding: EdgeInsets.fromLTRB(20, AppSpacing.lg, 20, AppSpacing.lg),
      decoration: BoxDecoration(
        color: theme.brightness == Brightness.dark
            ? AppColors.surfaceDarkMuted
            : Colors.white,
        borderRadius: const BorderRadius.vertical(
          top: Radius.circular(AppRadius.xl),
        ),
        boxShadow: [
          BoxShadow(
            color: Colors.black.withValues(alpha: 0.05),
            blurRadius: 10,
            offset: const Offset(0, -5),
          ),
        ],
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          Row(
            children: [
              Icon(
                isCorrect ? Icons.check_circle_rounded : Icons.cancel_rounded,
                color: color,
              ),
              const SizedBox(width: 8),
              Expanded(
                child: Text(
                  isCorrect
                      ? 'vocabQuiz.correct'.tr()
                      : 'vocabQuiz.incorrect'.tr(),
                  style: Theme.of(context).textTheme.bodyLarge!.copyWith(
                    fontWeight: FontWeight.bold,
                    color: color,
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 12),
          SizedBox(
            width: double.infinity,
            child: ElevatedButton(
              onPressed: onAdvance,
              style: ElevatedButton.styleFrom(
                backgroundColor: theme.colorScheme.primary,
                foregroundColor: theme.colorScheme.onPrimary,
                padding: const EdgeInsets.symmetric(vertical: AppSpacing.lg),
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(AppRadius.md),
                ),
              ),
              child: Text(
                isLast
                    ? 'vocabQuiz.finish'.tr()
                    : 'vocabQuiz.continueLabel'.tr(),
                style: Theme.of(context).textTheme.bodyLarge!.copyWith(
                  fontWeight: FontWeight.bold,
                  color: theme.colorScheme.onPrimary,
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _ErrorState extends StatelessWidget {
  final String message;
  final VoidCallback onRetry;

  const _ErrorState({required this.message, required this.onRetry});

  @override
  Widget build(BuildContext context) {
    return Center(
      child: SingleChildScrollView(
        child: EmptyStateWidget(
          title: 'notifications.somethingWentWrong'.tr(),
          description: message,
          actionLabel: 'vocabQuiz.tryAgain'.tr(),
          onAction: onRetry,
        ),
      ),
    );
  }
}
