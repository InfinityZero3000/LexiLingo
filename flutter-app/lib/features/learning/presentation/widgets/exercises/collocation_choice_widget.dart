import 'package:flutter/material.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:lexilingo_app/features/learning/domain/entities/lesson_entity.dart';
import 'package:lexilingo_app/features/learning/presentation/widgets/exercises/exercise_palette.dart';
import 'package:lexilingo_app/features/learning/presentation/widgets/exercises/exercise_chrome.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';

// ═══════════════════════════════════════════════════════════════
// 7. Collocation Choice
// ═══════════════════════════════════════════════════════════════
class CollocationChoiceWidget extends StatelessWidget {
  final Exercise exercise;
  final Function(String) onAnswer;
  final bool isAnswered;
  final String? userAnswer;
  final bool? isCorrect;

  const CollocationChoiceWidget({
    super.key,
    required this.exercise,
    required this.onAnswer,
    required this.isAnswered,
    this.userAnswer,
    this.isCorrect,
  });

  @override
  Widget build(BuildContext context) {
    final colors = ExercisePalette.of(context);
    final options = exercise.options ?? [];
    final mainWord = extractQuotedWord(exercise.question).trim();
    final parts = mainWord.split(RegExp(r'_{3,}|\{blank\}'));
    final isPhrase = parts.length > 1 || mainWord.contains(RegExp(r'\s'));
    final text = Theme.of(context).textTheme;
    final instruction = 'lesson.exercise.collocationInstruction'.tr();

    return SingleChildScrollView(
      padding: const EdgeInsets.fromLTRB(
        AppSpacing.lg,
        AppSpacing.xl,
        AppSpacing.lg,
        AppSpacing.lg,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(
            isPhrase
                ? instruction
                : mainWord.isEmpty
                ? exercise.question
                : 'lesson.exercise.collocationPrompt'.tr(
                    namedArgs: {'word': mainWord},
                  ),
            style: text.titleLarge?.copyWith(
              fontWeight: FontWeight.w800,
              color: colors.textPrimary,
            ),
          ),
          if (!isPhrase) ...[
            const SizedBox(height: AppSpacing.sm),
            Text(
              instruction,
              style: text.bodyMedium?.copyWith(color: colors.textSecondary),
            ),
          ],
          const SizedBox(height: AppSpacing.lg),
          if (mainWord.isNotEmpty) ...[
            Container(
              padding: const EdgeInsets.all(AppSpacing.lg),
              decoration: BoxDecoration(
                color: colors.surface,
                borderRadius: BorderRadius.circular(AppRadius.lg),
                border: Border.all(
                  color: colors.primary.withValues(alpha: 0.3),
                ),
              ),
              child: Column(
                children: [
                  Text(
                    isPhrase
                        ? 'lesson.exercise.contextLabel'.tr()
                        : 'lesson.exercise.mainVerb'.tr(),
                    style: text.labelLarge?.copyWith(
                      fontWeight: FontWeight.w700,
                      color: colors.primary,
                      letterSpacing: 1.2,
                    ),
                  ),
                  const SizedBox(height: AppSpacing.sm),
                  if (isPhrase)
                    Text.rich(
                      TextSpan(
                        children: [
                          for (final (index, part) in parts.indexed) ...[
                            if (index > 0)
                              TextSpan(
                                text: kGapText,
                                style: TextStyle(
                                  color: colors.primary,
                                  backgroundColor: colors.primary.withValues(
                                    alpha: 0.14,
                                  ),
                                  fontWeight: FontWeight.w800,
                                ),
                              ),
                            TextSpan(text: part),
                          ],
                        ],
                      ),
                      textAlign: TextAlign.center,
                      style: text.titleMedium?.copyWith(
                        color: colors.textPrimary,
                      ),
                    )
                  else
                    Text(
                      mainWord,
                      textAlign: TextAlign.center,
                      style: text.titleLarge?.copyWith(
                        fontWeight: FontWeight.w800,
                        color: colors.primary,
                      ),
                    ),
                ],
              ),
            ),
            const SizedBox(height: AppSpacing.xl),
          ],
          ...options.map((opt) {
            final sel = userAnswer == opt;
            final corr = exercise.correctAnswer == opt;
            return Padding(
              padding: const EdgeInsets.only(bottom: AppSpacing.md),
              child: ExerciseOptionCard(
                text: opt,
                showRadio: true,
                isSelected: sel,
                isCorrect: corr,
                isAnswered: isAnswered,
                onTap: () => onAnswer(opt),
              ),
            );
          }),
          if (isAnswered) ...[
            const SizedBox(height: AppSpacing.lg),
            ExerciseExplanationCard(
              explanation: exercise.explanation,
              isCorrect: isCorrect ?? false,
              correctAnswer: exercise.correctAnswer,
            ),
          ],
        ],
      ),
    );
  }
}
