import 'package:lexilingo_app/core/widgets/app_icon_tile.dart';
import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:confetti/confetti.dart';
import 'package:lottie/lottie.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/widgets/widgets.dart';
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

  const SessionCompleteScreen({
    super.key,
    required this.session,
    this.isQuiz = false,
  });

  @override
  State<SessionCompleteScreen> createState() => _SessionCompleteScreenState();
}

class _SessionCompleteScreenState extends State<SessionCompleteScreen> {
  late ConfettiController _confettiController;

  @override
  void initState() {
    super.initState();
    _confettiController = ConfettiController(
      duration: const Duration(seconds: 3),
    );

    // Start confetti animation
    Future.delayed(const Duration(milliseconds: 500), () {
      if (mounted) _confettiController.play();
    });

    // Update streak after review session complete, then show milestone if reached
    WidgetsBinding.instance.addPostFrameCallback((_) async {
      if (!mounted) return;
      final streakProvider = context.read<StreakProvider>();
      await streakProvider.updateStreak();
      if (!mounted) return;
      if (streakProvider.milestoneJustReached) {
        await StreakMilestoneOverlay.show(
          context,
          streakDays: streakProvider.currentStreak,
          onDismiss: streakProvider.clearMilestone,
        );
      }
    });
  }

  @override
  void dispose() {
    _confettiController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final session = widget.session;


    return Scaffold(
      backgroundColor: Theme.of(context).scaffoldBackgroundColor,
      body: ContentWidth(
        maxWidth: ContentWidth.reading,
        child: Stack(
          children: [
            // Lottie confetti animation (background)
            Positioned.fill(
              child: IgnorePointer(
                child: Lottie.asset(
                  'animation/Confetti.json',
                  fit: BoxFit.cover,
                  repeat: false,
                  renderCache: RenderCache.raster,
                ),
              ),
            ),

            // Confetti widget (additional particles)
            Align(
              alignment: Alignment.topCenter,
              child: ConfettiWidget(
                confettiController: _confettiController,
                blastDirectionality: BlastDirectionality.explosive,
                emissionFrequency: 0.05,
                numberOfParticles: 20,
                gravity: 0.3,
                colors: [
                  Theme.of(context).colorScheme.primary,
                  context.status.warning,
                  context.status.success,
                  Theme.of(context).colorScheme.error,
                  AppColors.purple,
                ],
              ),
            ),

            // Content
            SafeArea(
              child: Padding(
                padding: const EdgeInsets.all(AppSpacing.xl),
                child: Column(
                  children: [
                    Expanded(
                      child: SingleChildScrollView(
                        child: Column(
                          children: [
                            const SizedBox(height: 16),

                            // Success icon
                            Container(
                              width: 88,
                              height: 88,
                              decoration: BoxDecoration(
                                color: context.status.success.withValues(alpha: 0.2),
                                shape: BoxShape.circle,
                              ),
                              child: Center(
                                child: AnimatedCheckmark(
                                  color: context.status.success,
                                  size: 52,
                                ),
                              ),
                            ),

                            const SizedBox(height: 20),

                            // Title
                            Text(
                              'flashcard.sessionCompleteTitle'.tr(),
                              style: Theme.of(context).textTheme.headlineLarge!
                                  .copyWith(fontWeight: FontWeight.bold),
                              textAlign: TextAlign.center,
                            ),

                            const SizedBox(height: 16),

                            // Motivational message
                            Text(
                              widget.isQuiz
                                  ? _getMotivationalMessage(session.accuracy)
                                  : 'flashcard.greatJobMotivation'.tr(),
                              style: TextStyle(
                                fontSize: 18,
                                color: Theme.of(context).colorScheme.onSurfaceVariant,
                              ),
                              textAlign: TextAlign.center,
                            ),

                            const SizedBox(height: 24),

                            ReviewSessionStats(
                              session: session,
                              isQuiz: widget.isQuiz,
                            ),
                          ],
                        ),
                      ),
                    ),
                    const SizedBox(height: 16),

                    // Action buttons
                    Row(
                      children: [
                        Expanded(
                          child: OutlinedButton(
                            onPressed: () {
                              Navigator.of(context).pop();
                            },
                            style: OutlinedButton.styleFrom(
                              padding: const EdgeInsets.symmetric(
                                vertical: AppSpacing.lg,
                              ),
                              shape: RoundedRectangleBorder(
                                borderRadius: BorderRadius.circular(
                                  AppRadius.md,
                                ),
                              ),
                            ),
                            child: Text('flashcard.backToLibrary'.tr()),
                          ),
                        ),
                        const SizedBox(width: 16),
                        Expanded(
                          child: ElevatedButton(
                            onPressed: () {
                              Navigator.of(context).pop();
                              // Navigate to review again
                            },
                            style: ElevatedButton.styleFrom(
                              padding: const EdgeInsets.symmetric(
                                vertical: AppSpacing.lg,
                              ),
                              shape: RoundedRectangleBorder(
                                borderRadius: BorderRadius.circular(
                                  AppRadius.md,
                                ),
                              ),
                            ),
                            child: Text('flashcard.reviewMore'.tr()),
                          ),
                        ),
                      ],
                    ),
                  ],
                ),
              ),
            ),
          ],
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
  });

  final ReviewSessionEntity session;
  final bool isQuiz;

  @override
  Widget build(BuildContext context) {
    final duration = session.completedAt?.difference(session.startedAt);
    return StaggeredList(
      itemDelay: const Duration(milliseconds: 90),
      children: [
        _StatCard(
          icon: Icons.assignment_turned_in,
          label: 'flashcard.wordsReviewed'.tr(),
          countTo: session.reviewedCards,
          color: Theme.of(context).colorScheme.primary,
        ),
        const SizedBox(height: 16),
        if (isQuiz) ...[
          _StatCard(
            icon: Icons.check_circle,
            label: 'flashcard.correctAnswers'.tr(),
            countTo: session.correctCount,
            subtitle: 'flashcard.accuracySubtitle'.tr(
              namedArgs: {
                'percent': session.accuracy.toStringAsFixed(1),
              },
            ),
            color: context.status.success,
          ),
          const SizedBox(height: 16),
        ],
        _StatCard(
          icon: Icons.star,
          label: 'flashcard.xpEarned'.tr(),
          countTo: session.totalXpEarned,
          countPrefix: '+',
          color: context.status.warning,
        ),
        if (duration != null) ...[
          const SizedBox(height: 16),
          _StatCard(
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
    final minutes = duration.inMinutes;
    final seconds = duration.inSeconds % 60;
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

  const _StatCard({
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
      padding: const EdgeInsets.all(20),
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
          AppIconTile(icon: icon, color: color, size: 56),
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
                  TweenAnimationBuilder<int>(
                    tween: IntTween(begin: 0, end: countTo),
                    duration: const Duration(milliseconds: 900),
                    curve: Curves.easeOutCubic,
                    builder: (_, count, __) => Text(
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
