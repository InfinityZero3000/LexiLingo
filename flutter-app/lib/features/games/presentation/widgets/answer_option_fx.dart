import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/core/services/sound_service.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';

/// How long the learner waits between tapping an option and seeing the verdict.
const kAnswerRevealDelay = Duration(milliseconds: 500);

/// Waits [kAnswerRevealDelay], then plays the verdict sound.
///
/// Returns false when [stillCurrent] no longer holds, so the caller must drop
/// the reveal instead of landing it on another question.
Future<bool> beatBeforeReveal({
  required bool correct,
  required bool Function() stillCurrent,
}) async {
  await Future<void>.delayed(kAnswerRevealDelay);
  if (!stillCurrent()) return false;
  final sound = SoundService.instance;
  correct ? sound.playCorrect() : sound.playWrong();
  return true;
}

/// Gives the right option a one-off celebration: a pop, a particle burst and
/// a soft green glow. Wrong picks shake instead. Everything else is inert.
class AnswerOptionFx extends StatelessWidget {
  const AnswerOptionFx({
    super.key,
    required this.child,
    required this.eventId,
    required this.isCorrect,
    this.isWrongPick = false,
  });

  final Widget child;

  /// Null until the verdict is revealed; a new id replays the effect.
  final Object? eventId;
  final bool isCorrect;
  final bool isWrongPick;

  @override
  Widget build(BuildContext context) {
    final reveal = eventId != null;
    final glow = reveal && isCorrect;
    final base = AnimatedContainer(
      duration: MediaQuery.disableAnimationsOf(context)
          ? Duration.zero
          : const Duration(milliseconds: 280),
      curve: Curves.easeOutCubic,
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(AppRadius.md),
        boxShadow: glow
            ? [
                BoxShadow(
                  color: context.status.success.withValues(alpha: .35),
                  blurRadius: AppSpacing.lg,
                  offset: const Offset(0, 2),
                ),
              ]
            : const [],
      ),
      child: child,
    );
    if (isCorrect) {
      return FxBurst(
        eventId: reveal ? eventId : null,
        animateInitial: true,
        kind: FxKind.reward,
        tone: FxTone.success,
        child: FxPop(
          eventId: reveal ? eventId : null,
          animateInitial: true,
          strength: .06,
          child: base,
        ),
      );
    }
    if (isWrongPick) {
      return FxNudge(
        eventId: reveal ? eventId : null,
        animateInitial: true,
        child: base,
      );
    }
    return base;
  }
}
