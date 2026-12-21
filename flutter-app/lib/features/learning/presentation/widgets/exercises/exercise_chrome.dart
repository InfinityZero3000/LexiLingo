import 'dart:math';

import 'package:flutter/material.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:lexilingo_app/features/learning/domain/entities/lesson_entity.dart';
import 'package:lexilingo_app/features/voice/presentation/widgets/speak_button.dart';
import 'package:lexilingo_app/features/learning/presentation/widgets/exercises/exercise_palette.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/features/learning/presentation/widgets/lesson_hint.dart';

/// Small pill label (e.g. "MULTIPLE CHOICE")
class ExerciseBadge extends StatelessWidget {
  final String label;
  final IconData? icon;
  const ExerciseBadge(this.label, {super.key, this.icon});

  @override
  Widget build(BuildContext context) {
    final colors = ExercisePalette.of(context);
    return Container(
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.md,
        vertical: 5,
      ),
      decoration: BoxDecoration(
        color: colors.surface,
        borderRadius: BorderRadius.circular(AppRadius.pill),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          if (icon != null) ...[
            Icon(icon, size: 13, color: colors.primary),
            const SizedBox(width: 5),
          ],
          Flexible(
            child: Text(
              label,
              style: Theme.of(context).textTheme.labelSmall!.copyWith(
                fontWeight: FontWeight.w700,
                color: colors.primary,
                letterSpacing: 1.1,
              ),
            ),
          ),
        ],
      ),
    );
  }
}

/// Rounded option card (pill or rect)
class ExerciseOptionCard extends StatelessWidget {
  final String text;
  final String? label; // letter or number shown on left/right
  final bool labelOnRight;
  final bool showRadio; // radio circle on right
  final bool isSelected;
  final bool isCorrect; // only meaningful when isAnswered
  final bool isAnswered;
  final VoidCallback? onTap;
  final double radius;

  const ExerciseOptionCard({
    super.key,
    required this.text,
    this.label,
    this.labelOnRight = false,
    this.showRadio = false,
    required this.isSelected,
    required this.isCorrect,
    required this.isAnswered,
    this.onTap,
    this.radius = 16,
  });

  @override
  Widget build(BuildContext context) {
    final colors = ExercisePalette.of(context);
    Color bg = colors.card;
    Color fg = colors.textPrimary;

    final status = context.status;
    final scheme = Theme.of(context).colorScheme;
    // A lesson hint struck this option out: dimmed, crossed and untappable
    // until the answer is revealed.
    final struck = !isAnswered && LessonHintScope.isStruck(context, text);
    final tap = isAnswered || struck ? null : onTap;
    final revealCorrect = isAnswered && isCorrect;
    final revealWrong = isAnswered && isSelected && !isCorrect;
    if (revealCorrect) {
      bg = status.success;
      fg = status.onSuccess;
    } else if (revealWrong) {
      bg = scheme.error;
      fg = scheme.onError;
    } else if (!isAnswered && isSelected) {
      bg = colors.primary;
      fg = scheme.onPrimary;
    }

    final labelWidget = label == null
        ? null
        : Container(
            width: 30,
            height: 30,
            decoration: BoxDecoration(
              border: Border.all(
                color: isSelected ? fg.withValues(alpha: 0.5) : colors.border,
                width: AppBorderWidth.regular,
              ),
              borderRadius: BorderRadius.circular(AppRadius.sm),
            ),
            alignment: Alignment.center,
            child: Text(
              label!,
              style: Theme.of(context).textTheme.bodySmall!.copyWith(
                fontWeight: FontWeight.w700,
                color: isSelected ? fg : colors.textSecondary,
              ),
            ),
          );

    return Semantics(
      button: true,
      enabled: tap != null,
      selected: isSelected,
      label: text,
      excludeSemantics: true,
      onTap: tap,
      child: GestureDetector(
        onTap: tap,
        child: AnimatedOpacity(
          opacity: struck ? 0.38 : 1,
          duration: const Duration(milliseconds: 250),
          child: AnimatedContainer(
            duration: const Duration(milliseconds: 180),
            constraints: const BoxConstraints(minHeight: 52),
            padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 15),
            decoration: BoxDecoration(
              color: bg,
              borderRadius: BorderRadius.circular(radius),
              boxShadow: isAnswered
                  ? []
                  : [
                      BoxShadow(
                        color: colors.shadow,
                        blurRadius: 8,
                        offset: const Offset(0, 3),
                      ),
                    ],
            ),
            child: Row(
              children: [
                if (!labelOnRight && labelWidget != null) ...[
                  labelWidget,
                  const SizedBox(width: 14),
                ],
                Expanded(
                  child: Text(
                    text,
                    style: Theme.of(context).textTheme.bodyLarge!.copyWith(
                      fontWeight: FontWeight.w600,
                      color: fg,
                      decoration: struck ? TextDecoration.lineThrough : null,
                    ),
                  ),
                ),
                if (labelOnRight && labelWidget != null) ...[
                  const SizedBox(width: 14),
                  labelWidget,
                ],
                if (showRadio) ...[
                  const SizedBox(width: 10),
                  Icon(
                    isSelected
                        ? Icons.radio_button_checked
                        : Icons.radio_button_off,
                    size: 22,
                    color: isSelected ? fg : colors.border,
                  ),
                ],
                if (revealCorrect || revealWrong)
                  Padding(
                    padding: const EdgeInsets.only(left: AppSpacing.sm),
                    child: Icon(
                      isCorrect
                          ? Icons.check_circle_outline
                          : Icons.cancel_outlined,
                      size: 20,
                      color: fg,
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

/// Explanation panel shown after answering
class ExerciseExplanationCard extends StatelessWidget {
  final String? explanation;
  final bool isCorrect;
  final String? correctAnswer;
  final bool pairAnswer;

  const ExerciseExplanationCard({
    super.key,
    this.explanation,
    required this.isCorrect,
    this.correctAnswer,
    this.pairAnswer = false,
  });

  @override
  Widget build(BuildContext context) {
    final hasExplanation = explanation != null && explanation!.isNotEmpty;
    // Always surface the right answer on a miss — these are practice
    // exercises, not graded tests, so the learner needs it to self-correct.
    final showCorrectAnswer =
        !isCorrect && correctAnswer != null && correctAnswer!.isNotEmpty;
    if (!hasExplanation && !showCorrectAnswer) return const SizedBox.shrink();

    // The bright kCorrect / kError greens and reds are for fills and icons; as
    // text on their own 8% tint they measured 2.1:1. The container tokens are
    // the pair built to be read together.
    final status = context.status;
    final scheme = Theme.of(context).colorScheme;
    final bg = isCorrect ? status.successContainer : scheme.errorContainer;
    final fg = isCorrect ? status.onSuccessContainer : scheme.onErrorContainer;

    return _ScrollIntoView(
      child: AnimatedContainer(
        duration: const Duration(milliseconds: 300),
        padding: const EdgeInsets.all(AppSpacing.lg),
        decoration: BoxDecoration(
          color: bg,
          borderRadius: BorderRadius.circular(AppRadius.lg),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            if (hasExplanation)
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Icon(
                    isCorrect ? Icons.check_circle : Icons.info_outline,
                    color: fg,
                    size: 20,
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Text(
                      explanation!,
                      style: Theme.of(context).textTheme.bodyMedium!.copyWith(
                        color: fg,
                        fontWeight: FontWeight.w500,
                        height: 1.5,
                      ),
                    ),
                  ),
                ],
              ),
            if (showCorrectAnswer) ...[
              if (hasExplanation) const SizedBox(height: 10),
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Icon(Icons.lightbulb_outline, color: fg, size: 20),
                  const SizedBox(width: 10),
                  Expanded(
                    child: pairAnswer
                        ? Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                'lesson.exercise.correctAnswerLabel'.tr(),
                                style: Theme.of(context).textTheme.bodyMedium!
                                    .copyWith(
                                      color: fg,
                                      fontWeight: FontWeight.w700,
                                    ),
                              ),
                              const SizedBox(height: 8),
                              PairAnswerChips(
                                pairs: parsePairAnswer(correctAnswer!),
                              ),
                            ],
                          )
                        : Text(
                            '${'lesson.exercise.correctAnswerLabel'.tr()}: $correctAnswer',
                            style: Theme.of(context).textTheme.bodyMedium!
                                .copyWith(
                                  color: fg,
                                  fontWeight: FontWeight.w600,
                                  height: 1.5,
                                ),
                          ),
                  ),
                ],
              ),
            ],
          ],
        ),
      ),
    );
  }
}

/// Brings its child into view once, when it first appears: after an answer the
/// explanation lands below the fold on a phone with long options, behind the
/// action bar, and the learner had to scroll to find out why they were wrong.
class _ScrollIntoView extends StatefulWidget {
  const _ScrollIntoView({required this.child});

  final Widget child;

  @override
  State<_ScrollIntoView> createState() => _ScrollIntoViewState();
}

class _ScrollIntoViewState extends State<_ScrollIntoView> {
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      final still = MediaQuery.maybeOf(context)?.disableAnimations ?? false;
      Scrollable.ensureVisible(
        context,
        duration: still ? Duration.zero : const Duration(milliseconds: 250),
        curve: Curves.easeOut,
        alignmentPolicy: ScrollPositionAlignmentPolicy.keepVisibleAtEnd,
      );
    });
  }

  @override
  Widget build(BuildContext context) => widget.child;
}

/// Circular blue button that plays TTS audio
class CircleAudioButton extends StatelessWidget {
  final String text;
  final String? audioUrl;
  final double size;
  const CircleAudioButton({
    super.key,
    required this.text,
    this.audioUrl,
    this.size = 56,
  });

  @override
  Widget build(BuildContext context) {
    final colors = ExercisePalette.of(context);
    return Container(
      width: size,
      height: size,
      decoration: BoxDecoration(color: colors.primary, shape: BoxShape.circle),
      alignment: Alignment.center,
      child: SpeakIconButton(
        text: text,
        audioUrl: audioUrl,
        size: size * 0.45,
        color: Theme.of(context).colorScheme.onPrimary,
      ),
    );
  }
}

/// A single-quoted span, not an apostrophe inside a word: "a model essay's
/// introduction: '…'" used to yield "s introduction: ", and "didn't" cut the
/// sentence short.
final RegExp _singleQuoted = RegExp(
  r"(?<![A-Za-z])'((?:[^']|(?<=[A-Za-z])'(?=[A-Za-z]))+?)'(?![A-Za-z])",
);

/// A gap the widget does not turn into an input, shown as a line instead of the
/// raw "{blank}" token.
String showGaps(String text) => text.replaceAll('{blank}', kGapText);

/// The one way a gap is written as text. Its length is fixed on purpose: a run of
/// underscores reads as "one per letter", and the answer is never that long for
/// every question.
const String kGapText = '(…)';

/// The one blank drawn inside a sentence: a fixed-width line that says nothing
/// about the length of the answer. Every exercise template uses it.
class ExerciseBlankLine extends StatelessWidget {
  const ExerciseBlankLine({super.key, required this.color});

  final Color color;

  @override
  Widget build(BuildContext context) {
    return Container(
      key: const Key('exercise-blank-line'),
      margin: const EdgeInsets.symmetric(horizontal: 6),
      width: 72,
      height: 28,
      decoration: BoxDecoration(
        border: Border(
          bottom: BorderSide(color: color, width: AppBorderWidth.regular),
        ),
      ),
    );
  }
}

/// The first quoted phrase and the text around it, so a question can be shown
/// with the phrase highlighted and its own punctuation left where it was.
/// Single quotes are tried before double, like [extractQuotedWord].
({String before, String quoted, String after})? splitAroundQuote(String text) {
  for (final pattern in [_singleQuoted, RegExp('"([^"]+)"')]) {
    final match = pattern.firstMatch(text);
    if (match != null) {
      return (
        before: text.substring(0, match.start),
        quoted: match.group(1)!,
        after: text.substring(match.end),
      );
    }
  }
  return null;
}

/// The sentence a speaking exercise is graded against. The question is only the
/// instruction around it ("Repeat: '…'"), which must not be read aloud.
String speakingTarget(Exercise exercise) => exercise.correctAnswer.isNotEmpty
    ? exercise.correctAnswer
    : exercise.question;

/// Extract first quoted word from text — tries single then double quotes
String extractQuotedWord(String text) {
  final s = _singleQuoted.firstMatch(text);
  if (s != null) return s.group(1)!;
  final d = RegExp('"([^"]+)"').firstMatch(text);
  if (d != null) return d.group(1)!;
  return '';
}

/// Parses the pair-exercise storage format ("key1:value1, key2:value2")
/// into word → match. Used by matching/categorization widgets both to grade
/// each pair individually and to render the answer as chips instead of raw
/// punctuation.
Map<String, String> parsePairAnswer(String raw) {
  final map = <String, String>{};
  for (final part in raw.split(',')) {
    final trimmed = part.trim();
    final sep = trimmed.indexOf(':');
    if (sep == -1) continue;
    map[trimmed.substring(0, sep).trim()] = trimmed.substring(sep + 1).trim();
  }
  return map;
}

/// A matched-pair reveal rendered as chips ("word → meaning") rather than
/// the raw "word:meaning, word:meaning" storage string, which reads like code.
class PairAnswerChips extends StatelessWidget {
  final Map<String, String> pairs;
  const PairAnswerChips({super.key, required this.pairs});

  @override
  Widget build(BuildContext context) {
    if (pairs.isEmpty) return const SizedBox.shrink();
    return Wrap(
      spacing: 8,
      runSpacing: 8,
      children: pairs.entries
          .map(
            (e) => Container(
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
              decoration: BoxDecoration(
                color: kCorrect.withValues(alpha: 0.1),
                borderRadius: BorderRadius.circular(AppRadius.pill),
              ),
              child: Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Text(
                    e.key,
                    style: Theme.of(context).textTheme.bodyMedium!.copyWith(
                      fontWeight: FontWeight.w700,
                      color: kCorrect,
                    ),
                  ),
                  const Padding(
                    padding: EdgeInsets.symmetric(horizontal: 6),
                    child: Icon(
                      Icons.arrow_forward_rounded,
                      size: 13,
                      color: kCorrect,
                    ),
                  ),
                  Text(
                    e.value,
                    style: Theme.of(context).textTheme.bodyMedium!.copyWith(
                      fontWeight: FontWeight.w700,
                      color: kCorrect,
                    ),
                  ),
                ],
              ),
            ),
          )
          .toList(),
    );
  }
}

/// Body of an exercise that must stay usable on a small screen: scrolls when
/// the content is taller than the space, and centres it vertically when there
/// is room to spare (a fixed Column with Spacers overflowed instead).
class ExerciseScrollBody extends StatelessWidget {
  final List<Widget> children;
  const ExerciseScrollBody({super.key, required this.children});

  static const _padding = EdgeInsets.fromLTRB(
    20,
    AppSpacing.xl,
    20,
    AppSpacing.lg,
  );

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, box) => SingleChildScrollView(
        padding: _padding,
        child: ConstrainedBox(
          constraints: BoxConstraints(
            minHeight: max(0, box.maxHeight - _padding.vertical),
          ),
          child: Column(
            mainAxisAlignment: MainAxisAlignment.center,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: children,
          ),
        ),
      ),
    );
  }
}
