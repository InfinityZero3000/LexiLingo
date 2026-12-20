import 'package:lexilingo_app/core/fx/engagement_cue.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/providers/vocab_provider.dart';
import 'package:provider/provider.dart';

/// Only a known learning/reviewing → mastered transition plays. A new row,
/// a missing status and a different learner all start a fresh baseline.
class MasteryMark extends StatelessWidget {
  const MasteryMark({super.key, required this.wordId});

  final String wordId;

  @override
  Widget build(BuildContext context) {
    final (epoch, mastered) = context.select<VocabProvider, (int, bool?)>(
      (provider) => (provider.resetEpoch, provider.confirmedMastery(wordId)),
    );
    if (mastered == null) return const SizedBox.shrink();
    return Semantics(
      label: mastered ? 'profile.mastered'.tr() : null,
      child: FxBurst(
        duration: EngagementCue.mastered.duration,
        artBuilder: EngagementCue.mastered.art,
        key: ValueKey((epoch, wordId)),
        eventId: mastered ? wordId : null,
        kind: FxKind.micro,
        tone: FxTone.success,
        child: mastered
            ? Icon(
                Icons.verified_rounded,
                color: context.status.success,
                size: 20,
              )
            : const SizedBox.shrink(),
      ),
    );
  }
}
