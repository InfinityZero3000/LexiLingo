import 'package:flutter/material.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:lexilingo_app/features/learning/domain/entities/lesson_entity.dart';
import 'package:lexilingo_app/features/learning/presentation/widgets/exercises/exercise_palette.dart';
import 'package:lexilingo_app/features/learning/presentation/widgets/exercises/exercise_chrome.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';

// ═══════════════════════════════════════════════════════════════
// 6. Dialogue Completion
// ═══════════════════════════════════════════════════════════════
class DialogueCompletionWidget extends StatefulWidget {
  final Exercise exercise;
  final Function(String) onAnswer;
  final ValueChanged<String>? onInputChanged;
  final bool isAnswered;
  final String? userAnswer;
  final bool? isCorrect;

  const DialogueCompletionWidget({
    super.key,
    required this.exercise,
    required this.onAnswer,
    this.onInputChanged,
    required this.isAnswered,
    this.userAnswer,
    this.isCorrect,
  });

  @override
  State<DialogueCompletionWidget> createState() =>
      _DialogueCompletionWidgetState();
}

class _DialogueCompletionWidgetState extends State<DialogueCompletionWidget> {
  late final TextEditingController _controller;
  final FocusNode _focusNode = FocusNode();

  @override
  void initState() {
    super.initState();
    _controller = TextEditingController(text: widget.userAnswer ?? '');
  }

  @override
  void didUpdateWidget(covariant DialogueCompletionWidget oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.userAnswer != oldWidget.userAnswer &&
        widget.userAnswer != _controller.text) {
      _controller.text = widget.userAnswer ?? '';
      _controller.selection = TextSelection.collapsed(
        offset: _controller.text.length,
      );
    }
  }

  @override
  void dispose() {
    _controller.dispose();
    _focusNode.dispose();
    super.dispose();
  }

  // Parse "A: ... B: ..." into two lines
  (String, String) _parseDialogue() {
    final q = widget.exercise.question;
    final bIdx = q.indexOf(RegExp(r'\bB:'));
    if (bIdx == -1) return (q, '');
    return (
      q.substring(0, bIdx).replaceFirst(RegExp(r'^A:\s*'), '').trim(),
      q.substring(bIdx).replaceFirst(RegExp(r'^B:\s*'), '').trim(),
    );
  }

  @override
  Widget build(BuildContext context) {
    final colors = ExercisePalette.of(context);
    final (lineA, lineB) = _parseDialogue();
    final options = widget.exercise.options ?? [];

    return SingleChildScrollView(
      padding: const EdgeInsets.fromLTRB(20, AppSpacing.xl, 20, AppSpacing.lg),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Text(
            'lesson.exercise.dialogueCompletionTitle'.tr(),
            style: Theme.of(context).textTheme.titleMedium?.copyWith(
              fontWeight: FontWeight.w800,
              color: colors.textPrimary,
            ),
          ),
          const SizedBox(height: 24),
          // Person A bubble (left)
          Row(
            crossAxisAlignment: CrossAxisAlignment.end,
            children: [
              CircleAvatar(
                radius: 18,
                backgroundColor: colors.surface,
                child: Icon(
                  Icons.person_outline,
                  size: 20,
                  color: colors.textSecondary,
                ),
              ),
              const SizedBox(width: 10),
              Flexible(
                child: Container(
                  padding: const EdgeInsets.symmetric(
                    horizontal: AppSpacing.lg,
                    vertical: AppSpacing.md,
                  ),
                  decoration: BoxDecoration(
                    color: colors.card,
                    borderRadius: const BorderRadius.only(
                      topLeft: Radius.circular(AppRadius.xl),
                      topRight: Radius.circular(AppRadius.xl),
                      bottomRight: Radius.circular(AppRadius.xl),
                    ),
                    border: Border.all(color: colors.border),
                  ),
                  // The gap can sit in either speaker's line; rendering it
                  // only in B's left "A: {blank} B: ..." with no input at all.
                  child: lineA.contains('{blank}')
                      ? _buildBlankedLine(lineA)
                      : Text(
                          '"$lineA"',
                          style: Theme.of(context).textTheme.bodyLarge!
                              .copyWith(color: colors.textPrimary, height: 1.4),
                        ),
                ),
              ),
            ],
          ),
          // A dialogue stored without "B:" is a single line; an empty second
          // bubble read as a second gap.
          if (lineB.isNotEmpty) ...[
            const SizedBox(height: 16),
            // Person B bubble (right) with blank
            Row(
              crossAxisAlignment: CrossAxisAlignment.end,
              mainAxisAlignment: MainAxisAlignment.end,
              children: [
                Flexible(
                  child: Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: AppSpacing.lg,
                      vertical: AppSpacing.md,
                    ),
                    decoration: BoxDecoration(
                      color: colors.surface,
                      borderRadius: const BorderRadius.only(
                        topLeft: Radius.circular(AppRadius.xl),
                        topRight: Radius.circular(AppRadius.xl),
                        bottomLeft: Radius.circular(AppRadius.xl),
                      ),
                    ),
                    child: lineB.contains('{blank}')
                        ? _buildBlankedLine(lineB)
                        : Text(
                            lineB,
                            style: Theme.of(context).textTheme.bodyLarge!
                                .copyWith(
                                  color: colors.primary,
                                  fontWeight: FontWeight.w600,
                                ),
                          ),
                  ),
                ),
                const SizedBox(width: 10),
                CircleAvatar(
                  radius: 18,
                  backgroundColor: colors.primary,
                  child: Icon(
                    Icons.person,
                    size: 20,
                    color: Theme.of(context).colorScheme.onPrimary,
                  ),
                ),
              ],
            ),
          ],
          const SizedBox(height: 28),
          ...options.map((opt) {
            final sel = widget.userAnswer == opt;
            final corr = widget.exercise.correctAnswer == opt;
            return Padding(
              padding: const EdgeInsets.only(bottom: AppSpacing.md),
              child: ExerciseOptionCard(
                text: opt,
                isSelected: sel,
                isCorrect: corr,
                isAnswered: widget.isAnswered,
                onTap: () => widget.onAnswer(opt),
                radius: 16,
              ),
            );
          }),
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

  Widget _buildBlankedLine(String line) {
    final colors = ExercisePalette.of(context);
    final scheme = Theme.of(context).colorScheme;
    final parts = line.split('{blank}');
    return Wrap(
      crossAxisAlignment: WrapCrossAlignment.center,
      children: [
        Text(
          parts[0],
          style: Theme.of(context).textTheme.bodyLarge!.copyWith(
            fontWeight: FontWeight.w600,
            color: colors.textPrimary,
          ),
        ),
        Container(
          margin: const EdgeInsets.symmetric(horizontal: AppSpacing.xs),
          width: 84,
          height: 36,
          decoration: BoxDecoration(
            color: widget.isAnswered ? colors.primary : scheme.surface,
            borderRadius: BorderRadius.circular(AppRadius.sm),
            border: Border.all(
              color: colors.primary,
              width: AppBorderWidth.regular,
            ),
          ),
          child: TextField(
            key: const Key('dialogue-blank-input'),
            controller: _controller,
            focusNode: _focusNode,
            enabled: !widget.isAnswered,
            textAlign: TextAlign.center,
            textInputAction: TextInputAction.done,
            onChanged: widget.onInputChanged,
            onSubmitted: (value) {
              if (widget.onInputChanged == null && value.trim().isNotEmpty) {
                widget.onAnswer(value.trim());
              }
            },
            style: Theme.of(context).textTheme.bodyLarge!.copyWith(
              fontWeight: FontWeight.w700,
              color: widget.isAnswered ? scheme.onPrimary : colors.textPrimary,
            ),
            decoration: InputDecoration(
              hintText: kGapText,
              hintStyle: TextStyle(
                color: widget.isAnswered ? scheme.onPrimary : colors.primary,
                fontWeight: FontWeight.w700,
              ),
              border: InputBorder.none,
              isDense: true,
              contentPadding: EdgeInsets.symmetric(
                horizontal: 6,
                vertical: AppSpacing.sm,
              ),
            ),
          ),
        ),
        if (parts.length > 1)
          Text(
            parts[1],
            style: Theme.of(context).textTheme.bodyLarge!.copyWith(
              fontWeight: FontWeight.w600,
              color: colors.textPrimary,
            ),
          ),
      ],
    );
  }
}
