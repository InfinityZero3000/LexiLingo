import 'package:lexilingo_app/core/fx/engagement_cue.dart';
import 'package:lexilingo_app/core/widgets/app_icon_tile.dart';
import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';

import 'package:lexilingo_app/features/vocabulary/domain/entities/review_session_entity.dart';
import 'package:lexilingo_app/features/progress/presentation/providers/streak_provider.dart';
import 'package:lexilingo_app/features/progress/presentation/widgets/streak_milestone_overlay.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';

/// Session Complete Screen (Presentation Layer)
/// Shows review session results with celebration animation
/// Clean Code: Single responsibility - display session results
class SessionCompleteScreen extends StatefulWidget {
  final ReviewSessionEntity session;

  /// Only a quiz has an answer key. Other sessions can mix self-ratings
  /// and speaking practice, so a percentage would be misleading.
  final bool isQuiz;
  final bool completedDeck;

  const SessionCompleteScreen({
    super.key,
    required this.session,
    this.isQuiz = false,
    this.completedDeck = false,
  });

  @override
  State<SessionCompleteScreen> createState() => _SessionCompleteScreenState();
}

class _SessionCompleteScreenState extends State<SessionCompleteScreen> {
  final _milestones = GlobalKey<FxMilestoneScopeState>();
  String? _sessionId;
  String? _eventId;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _startSession();
  }

  @override
  void didUpdateWidget(SessionCompleteScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    _startSession();
  }

  void _startSession() {
    final id = 'session:${widget.session.startedAt.microsecondsSinceEpoch}';
    if (_sessionId == id) return;
    _sessionId = id;
    final bucket = PageStorage.maybeOf(context);
    _eventId = bucket?.readState(context, identifier: id) == true ? null : id;
    if (_eventId == null) return;
    bucket?.writeState(context, true, identifier: id);
    WidgetsBinding.instance.addPostFrameCallback((_) async {
      if (!mounted || _sessionId != id) return;
      final streakProvider = context.read<StreakProvider>();
      await streakProvider.updateStreak();
      if (!mounted || _sessionId != id) return;
      if (ModalRoute.isCurrentOf(context) != false &&
          streakProvider.milestoneJustReached) {
        await StreakMilestoneOverlay.show(
          context,
          scope: _milestones.currentState,
          streakDays: streakProvider.currentStreak,
          onDismiss: streakProvider.clearMilestone,
        );
      }
    });
  }

  @override
  Widget build(BuildContext context) {
    final session = widget.session;
    final fullDeck =
        widget.completedDeck && session.isCompleted && session.totalCards > 0;
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    return Scaffold(
      body: FxMilestoneScope(
        key: _milestones,
        child: SafeArea(
          child: LayoutBuilder(
            builder: (context, box) {
              final wide =
                  box.maxWidth >= 920 &&
                  box.maxHeight >= 440 &&
                  MediaQuery.textScalerOf(context).scale(16) <= 22;
              final maxWidth = wide ? 1040.0 : ContentWidth.reading;
              final celebration = FxCelebrationStage(
                eventId: _eventId,
                animateInitial: true,
                duration: fullDeck && !FxPolicy.isLite
                    ? EngagementCue.deck.duration
                    : null,
                artBuilder: fullDeck && !FxPolicy.isLite
                    ? EngagementCue.deck.art
                    : null,
                intensity: fullDeck && !FxPolicy.isLite
                    ? FxIntensity.grand
                    : FxIntensity.standard,
                hero: Stack(
                  alignment: Alignment.bottomRight,
                  children: [
                    Image.asset(
                      widget.isQuiz
                          ? 'assets/badges/quiz-champion.png'
                          : 'assets/badges/review-keeper.png',
                      width: wide ? 164 : 108,
                      height: wide ? 164 : 108,
                      excludeFromSemantics: true,
                    ),
                    CircleAvatar(
                      radius: 19,
                      backgroundColor: colors.surface,
                      child: Icon(
                        fullDeck ? Icons.style_rounded : Icons.check_rounded,
                        color: context.status.success,
                      ),
                    ),
                  ],
                ),
                body: Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    const SizedBox(height: 16),
                    Text(
                      'flashcard.sessionCompleteTitle'.tr(),
                      textAlign: TextAlign.center,
                      style: theme.textTheme.headlineSmall?.copyWith(
                        fontWeight: FontWeight.w800,
                      ),
                    ),
                    const SizedBox(height: 10),
                    Text(
                      widget.isQuiz
                          ? _getMotivationalMessage(session.accuracy)
                          : 'flashcard.greatJobMotivation'.tr(),
                      style: theme.textTheme.bodyLarge?.copyWith(
                        color: colors.onSurfaceVariant,
                      ),
                      textAlign: TextAlign.center,
                    ),
                  ],
                ),
              );
              return ContentWidth(
                maxWidth: maxWidth,
                child: Center(
                  child: SingleChildScrollView(
                    padding: EdgeInsets.all(wide ? 32 : 16),
                    child: LayoutBuilder(
                      builder: (context, area) {
                        // Keep the same stage and animated counters mounted across a resize.
                        final width = wide
                            ? (area.maxWidth - 36) / 2
                            : area.maxWidth;
                        return Flex(
                          direction: wide ? Axis.horizontal : Axis.vertical,
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            SizedBox(
                              width: width,
                              child: Material(
                                color: colors.primaryContainer.withValues(
                                  alpha: .55,
                                ),
                                borderRadius: BorderRadius.circular(26),
                                child: Padding(
                                  padding: EdgeInsets.symmetric(
                                    horizontal: 18,
                                    vertical: wide ? 42 : 18,
                                  ),
                                  child: celebration,
                                ),
                              ),
                            ),
                            SizedBox(
                              width: wide ? 36 : 0,
                              height: wide ? 0 : 16,
                            ),
                            SizedBox(
                              width: width,
                              child: Column(
                                mainAxisSize: MainAxisSize.min,
                                crossAxisAlignment: CrossAxisAlignment.stretch,
                                children: [
                                  ReviewSessionStats(
                                    session: session,
                                    isQuiz: widget.isQuiz,
                                    eventId: _eventId,
                                  ),
                                  const SizedBox(height: 18),
                                  FilledButton(
                                    onPressed: () =>
                                        Navigator.of(context).pop(),
                                    style: FilledButton.styleFrom(
                                      padding: const EdgeInsets.all(16),
                                    ),
                                    child: Text('common.done'.tr()),
                                  ),
                                ],
                              ),
                            ),
                          ],
                        );
                      },
                    ),
                  ),
                ),
              );
            },
          ),
        ),
      ),
    );
  }

  String _getMotivationalMessage(double accuracy) {
    if (accuracy >= 90) {
      return 'flashcard.excellentMotivation'.tr();
    } else if (accuracy >= 70) {
      return 'flashcard.greatJobMotivation'.tr();
    } else if (accuracy >= 50) {
      return 'flashcard.goodEffortMotivation'.tr();
    } else {
      return 'flashcard.keepPracticingMotivation'.tr();
    }
  }
}

/// Statistics for the completed session, independent of celebration effects.
class ReviewSessionStats extends StatelessWidget {
  const ReviewSessionStats({
    super.key,
    required this.session,
    required this.isQuiz,
    this.eventId,
  });

  final ReviewSessionEntity session;
  final String? eventId;
  final bool isQuiz;

  @override
  Widget build(BuildContext context) {
    final duration = session.completedAt?.difference(session.startedAt);
    return Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        _StatCard(
          eventId: eventId,
          icon: Icons.assignment_turned_in,
          label: 'flashcard.wordsReviewed'.tr(),
          countTo: session.reviewedCards,
          color: Theme.of(context).colorScheme.primary,
        ),
        const SizedBox(height: 12),
        if (isQuiz) ...[
          _StatCard(
            eventId: eventId,
            icon: Icons.check_circle,
            label: 'flashcard.correctAnswers'.tr(),
            countTo: session.correctCount,
            subtitle: 'flashcard.accuracySubtitle'.tr(
              namedArgs: {'percent': session.accuracy.toStringAsFixed(1)},
            ),
            color: context.status.success,
          ),
          const SizedBox(height: 12),
        ],
        _StatCard(
          eventId: eventId,
          icon: Icons.star,
          label: 'flashcard.xpEarned'.tr(),
          countTo: session.totalXpEarned,
          countPrefix: '+',
          color: context.status.warning,
        ),
        if (duration != null) ...[
          const SizedBox(height: 12),
          _StatCard(
            eventId: eventId,
            icon: Icons.timer,
            label: 'flashcard.timeSpent'.tr(),
            value: _formatDuration(duration),
            color: Theme.of(context).colorScheme.onSurfaceVariant,
          ),
        ],
      ],
    );
  }

  String _formatDuration(Duration duration) {
    final minutes = duration.isNegative ? 0 : duration.inMinutes;
    final seconds = duration.isNegative ? 0 : duration.inSeconds % 60;
    return '${minutes}m ${seconds}s';
  }
}

class _StatCard extends StatelessWidget {
  final IconData icon;
  final String label;
  final String? value;
  final int? countTo;
  final String countPrefix;
  final String? subtitle;
  final Color color;

  final String? eventId;
  const _StatCard({
    required this.eventId,
    required this.icon,
    required this.label,
    this.value,
    this.countTo,
    this.countPrefix = '',
    this.subtitle,
    required this.color,
  }) : assert(
         value != null || countTo != null,
         'Provide either a static value or a countTo target.',
       );

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
      decoration: BoxDecoration(
        color: Theme.of(context).brightness == Brightness.dark
            ? AppColors.surfaceDarkMuted
            : Colors.white,
        borderRadius: BorderRadius.circular(AppRadius.lg),
        boxShadow: [
          BoxShadow(
            color: Colors.black.withValues(alpha: 0.05),
            blurRadius: 10,
            offset: const Offset(0, 4),
          ),
        ],
      ),
      child: Row(
        children: [
          AppIconTile(icon: icon, color: color, size: 44),
          const SizedBox(width: 16),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  label,
                  style: Theme.of(context).textTheme.bodyMedium!.copyWith(
                    color: Theme.of(context).colorScheme.onSurfaceVariant,
                  ),
                ),
                const SizedBox(height: 4),
                if (countTo != null)
                  FxCount(
                    value: countTo,
                    eventId: eventId,
                    animateInitial: true,
                    session: true,
                    semanticLabel: '$countPrefix$countTo',
                    builder: (_, count) => Text(
                      '$countPrefix$count',
                      style: Theme.of(context).textTheme.headlineSmall!
                          .copyWith(fontWeight: FontWeight.bold, color: color),
                    ),
                  )
                else
                  Text(
                    value!,
                    style: Theme.of(context).textTheme.headlineSmall!.copyWith(
                      fontWeight: FontWeight.bold,
                      color: color,
                    ),
                  ),
                if (subtitle != null) ...[
                  const SizedBox(height: 2),
                  Text(
                    subtitle!,
                    style: Theme.of(context).textTheme.bodySmall!.copyWith(
                      color: Theme.of(
                        context,
                      ).colorScheme.onSurfaceVariant.withValues(alpha: 0.7),
                    ),
                  ),
                ],
              ],
            ),
          ),
        ],
      ),
    );
  }
}
