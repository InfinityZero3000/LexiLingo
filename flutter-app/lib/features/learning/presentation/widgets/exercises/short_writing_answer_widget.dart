import 'package:flutter/material.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:lexilingo_app/features/learning/domain/entities/lesson_entity.dart';
import 'package:lexilingo_app/features/learning/presentation/widgets/exercises/exercise_palette.dart';
import 'package:lexilingo_app/features/learning/presentation/widgets/exercises/exercise_chrome.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';

// ═══════════════════════════════════════════════════════════════
// 16. Short Writing Answer
// ═══════════════════════════════════════════════════════════════
/// Writing prompts sometimes name the word to use as a gap ("…what you usually
/// eat for {blank}."); the learner saw the literal token, so it reads as a line.
String writingPrompt(String question) => showGaps(question);

class ShortWritingAnswerWidget extends StatefulWidget {
  final Exercise exercise;
  final Function(String) onAnswer;
  final ValueChanged<String>? onInputChanged;
  final bool isAnswered;
  final String? userAnswer;
  final bool? isCorrect;

  const ShortWritingAnswerWidget({
    super.key,
    required this.exercise,
    required this.onAnswer,
    this.onInputChanged,
    required this.isAnswered,
    this.userAnswer,
    this.isCorrect,
  });

  @override
  State<ShortWritingAnswerWidget> createState() =>
      _ShortWritingAnswerWidgetState();
}

class _ShortWritingAnswerWidgetState extends State<ShortWritingAnswerWidget> {
  // Starts from the saved draft, so a rebuilt field shows what Check will send.
  late final _ctrl = TextEditingController(text: widget.userAnswer ?? '');

  @override
  void didUpdateWidget(ShortWritingAnswerWidget oldWidget) {
    super.didUpdateWidget(oldWidget);
    final saved = widget.userAnswer;
    if (saved != null && saved != oldWidget.userAnswer && saved != _ctrl.text) {
      _ctrl.text = saved;
    }
  }

  @override
  void dispose() {
    _ctrl.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final colors = ExercisePalette.of(context);
    final theme = Theme.of(context);
    final onPrimary = theme.colorScheme.onPrimary;
    final question = writingPrompt(widget.exercise.question);
    final parts = splitAroundQuote(question);

    return SingleChildScrollView(
      padding: const EdgeInsets.fromLTRB(20, AppSpacing.xl, 20, AppSpacing.lg),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              Container(
                width: 36,
                height: 36,
                decoration: BoxDecoration(
                  color: colors.surface,
                  borderRadius: BorderRadius.circular(AppRadius.md),
                ),
                child: Icon(
                  Icons.edit_note_rounded,
                  size: 20,
                  color: colors.primary,
                ),
              ),
              const SizedBox(width: 10),
              Flexible(
                child: Text(
                  'lesson.exercise.shortWritingTitle'.tr(),
                  style: Theme.of(context).textTheme.bodySmall!.copyWith(
                    fontWeight: FontWeight.w700,
                    color: colors.primary,
                    letterSpacing: 1.2,
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 12),
          // Question with highlighted word
          RichText(
            text: TextSpan(
              style: Theme.of(context).textTheme.titleLarge!.copyWith(
                fontWeight: FontWeight.w800,
                color: colors.textPrimary,
                height: 1.3,
              ),
              children: [
                // Rebuilt around the quoted phrase, keeping the question's own
                // punctuation: cutting the phrase out and appending a full
                // stop left the original one behind ("English: . "...".").
                if (parts == null)
                  TextSpan(text: question)
                else ...[
                  TextSpan(text: parts.before),
                  TextSpan(
                    text: '"${parts.quoted}"',
                    style: TextStyle(color: colors.primary),
                  ),
                  TextSpan(text: parts.after),
                ],
              ],
            ),
          ),
          const SizedBox(height: 20),
          // Text area
          TextField(
            controller: _ctrl,
            onChanged: widget.onInputChanged,
            enabled: !widget.isAnswered,
            maxLines: 4,
            // A locked field would draw the answer in the disabled grey, as
            // faint as the hint it replaced.
            style: Theme.of(
              context,
            ).textTheme.bodyLarge!.copyWith(color: colors.textPrimary),
            decoration: InputDecoration(
              hintText: 'lesson.exercise.shortWritingHint'.tr(),
              hintStyle: Theme.of(
                context,
              ).textTheme.bodyMedium!.copyWith(color: colors.textMuted),
              filled: true,
              fillColor: colors.card,
              border: OutlineInputBorder(
                borderRadius: BorderRadius.circular(AppRadius.lg),
                borderSide: BorderSide(color: colors.border),
              ),
              enabledBorder: OutlineInputBorder(
                borderRadius: BorderRadius.circular(AppRadius.lg),
                borderSide: BorderSide(
                  color: colors.border,
                  width: AppBorderWidth.regular,
                ),
              ),
              focusedBorder: OutlineInputBorder(
                borderRadius: BorderRadius.circular(AppRadius.lg),
                borderSide: BorderSide(
                  color: colors.primary,
                  width: AppBorderWidth.regular,
                ),
              ),
            ),
          ),
          const SizedBox(height: 12),
          if (!widget.isAnswered && widget.onInputChanged == null)
            ElevatedButton(
              onPressed: () {
                if (_ctrl.text.trim().isNotEmpty) {
                  widget.onAnswer(_ctrl.text.trim());
                }
              },
              style: ElevatedButton.styleFrom(
                backgroundColor: colors.primary,
                foregroundColor: onPrimary,
                shape: RoundedRectangleBorder(borderRadius: AppRadius.mdAll),
                padding: const EdgeInsets.symmetric(vertical: 15),
              ),
              child: Text(
                'lesson.checkAnswer'.tr(),
                style: theme.textTheme.bodyLarge!.copyWith(
                  fontWeight: FontWeight.w600,
                  color: theme.brightness == Brightness.dark ? onPrimary : null,
                ),
              ),
            ),
          if (widget.isAnswered) ...[
            const SizedBox(height: 16),
            ExerciseExplanationCard(
              explanation: widget.exercise.explanation,
              isCorrect: widget.isCorrect ?? false,
              correctAnswer: widget.exercise.correctAnswer,
            ),
          ],
        ],
      ),
    );
  }
}
