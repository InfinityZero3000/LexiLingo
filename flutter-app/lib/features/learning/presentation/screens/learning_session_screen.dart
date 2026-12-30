import 'dart:async';

import 'package:lexilingo_app/core/widgets/app_loader.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/item_activation.dart';
import '../widgets/learning_motion.dart';
import '../../domain/entities/course_roadmap.dart';
import 'package:lexilingo_app/core/widgets/learning_progress_motion.dart';
import 'package:lexilingo_app/core/widgets/quick_save_long_press.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/xp_boost_chip.dart';
import 'package:lexilingo_app/features/notifications/presentation/widgets/push_permission_card.dart';
import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:lexilingo_app/core/l10n/locale_keys.g.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/core/navigation/deferred_screens.dart';
import 'package:lexilingo_app/core/services/purchases_service.dart';
import 'package:lexilingo_app/core/services/sound_service.dart';
import 'package:lexilingo_app/core/widgets/widgets.dart';
import '../../domain/entities/lesson_complete.dart';
import '../../domain/entities/lesson_entity.dart';
import '../providers/learning_provider.dart';
import '../../../course/presentation/providers/course_provider.dart';
import '../widgets/quiz_widget.dart';
import '../widgets/lesson_hearts_row.dart';
import '../widgets/out_of_hearts_sheet.dart';
import '../widgets/lesson_hint.dart';
import '../widgets/lesson_review_list.dart';
import '../widgets/productive_feedback_card.dart';
import '../../../gamification/presentation/providers/gamification_provider.dart';
import '../widgets/lesson_content_widget.dart';
import '../widgets/premium_exercise_widgets.dart';
import '../../../voice/presentation/widgets/tts_speed_selector.dart';
import '../../../progress/presentation/providers/streak_provider.dart';
import '../../../progress/presentation/widgets/streak_milestone_overlay.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';

/// Learning Session Screen
/// Handles the lesson learning flow with interactive exercises
class LearningSessionScreen extends StatefulWidget {
  final bool newlyEnrolled;
  final String lessonId;
  final String courseId;

  const LearningSessionScreen({
    super.key,
    this.newlyEnrolled = false,
    required this.lessonId,
    required this.courseId,
  });

  @override
  State<LearningSessionScreen> createState() => _LearningSessionScreenState();
}

class _LearningSessionScreenState extends State<LearningSessionScreen> {
  bool _wasAnswered = false;
  double? _initialPercent;
  CourseRoadmap? _initialRoadmap;
  LearningCue? _reward;
  String? _welcomeAttempt;
  String? _feedbackId;
  LearningCue? _feedback;
  int? _lastLives;
  final _milestones = GlobalKey<FxMilestoneScopeState>();
  bool _wasCompleted = false;
  LearningProvider? _provider;
  bool _heartsSheetOpen = false;
  int _seenHeartsPrompts = 0;
  int _seenSubmitFailures = 0;
  String? _recordedAttempt;
  String? _celebrationEvent;
  LessonComplete? _appliedResult;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      final provider = _provider = context.read<LearningProvider>();
      final detail = context.read<CourseProvider?>()?.courseDetail;
      if (detail?.id == widget.courseId) _initialPercent = detail?.userProgress;
      _initialRoadmap = provider.courseRoadmap;
      LearningCue.warm(context, [
        if (widget.newlyEnrolled) LearningCue.enrolled,
        LearningCue.correct,
        LearningCue.lost,
        LearningCue.five,
        LearningCue.ten,
        LearningCue.lesson,
        LearningCue.perfect,
        LearningCue.unit,
        LearningCue.course,
      ]);
      provider.startLesson(widget.courseId, widget.lessonId);
      provider.addListener(_onProviderChange);
    });
  }

  @override
  void dispose() {
    _provider?.removeListener(_onProviderChange);
    super.dispose();
  }

  Future<void> _showHeartsSheet() async {
    ItemActivation.warm(context, ['heart_refill']);
    if (_heartsSheetOpen || !mounted) return;
    _heartsSheetOpen = true;
    try {
      final learning = context.read<LearningProvider>();
      final gamification = context.read<GamificationProvider>();
      try {
        await gamification.prepareHeartRefill();
      } catch (_) {}
      if (!mounted) return;
      final attemptId = learning.currentAttempt?.attemptId;
      final choice = await showOutOfHeartsSheet(
        context,
        refillPrice: gamification.heartRefillItem?.priceGems,
        ownedRefills: gamification.ownedHeartRefills,
        gems: gamification.gems,
        onRefill: () async {
          final ok = await gamification.refillLessonHearts(
            lessonAttemptId: attemptId,
          );
          if (ok && learning.currentAttempt?.attemptId == attemptId) {
            learning.heartsRefilled();
          }
          return ok;
        },
        onGoPremium: PurchasesService.instance.availability.value
            ? () async =>
                  await Navigator.of(context).push<bool>(
                    MaterialPageRoute(
                      builder: (_) => DeferredScreens.paywallScreen(),
                    ),
                  ) ??
                  false
            : null,
      );
      if (!mounted) return;
      switch (choice) {
        case OutOfHeartsChoice.refilled:
          if (learning.currentAttempt?.attemptId == attemptId) {
            ItemActivation.show(context, 'heart_refill');
          }
          if (learning.isCurrentAnswered) learning.nextExercise();
        case OutOfHeartsChoice.premium:
          if (learning.currentAttempt?.attemptId == attemptId) {
            learning.heartsUnlocked();
          }
          if (learning.isCurrentAnswered) learning.nextExercise();
        case OutOfHeartsChoice.restart:
          await learning.restartLesson();
        case OutOfHeartsChoice.leave:
          Navigator.of(context).pop();
        case null:
          break;
      }
    } finally {
      _heartsSheetOpen = false;
    }
  }

  Future<void> _onHintTap() async {
    final learning = context.read<LearningProvider>();
    final outcome = await learning.requestHint();
    if (!mounted) return;
    switch (outcome) {
      case HintOutcome.shown:
        HapticFeedback.lightImpact();
      case HintOutcome.noHintsLeft:
        await _showHintsSheet();
      case HintOutcome.failed:
        AppNotifier.error('lesson.hintFailed'.tr());
    }
  }

  /// Out of hints: offer an owned Hint Pack, or buying one, then show the
  /// hint the learner asked for.
  Future<void> _showHintsSheet() async {
    ItemActivation.warm(context, ['hint_pack']);
    final learning = context.read<LearningProvider>();
    final gamification = context.read<GamificationProvider>();
    try {
      await gamification.prepareHeartRefill(); // shop, wallet and inventory
    } catch (_) {}
    if (!mounted) return;
    final attemptId = learning.currentAttempt?.attemptId;
    var packEffects = const <String, dynamic>{};
    final added = await showOutOfHintsSheet(
      context,
      ownedPacks: gamification.ownedHintPacks,
      packPrice: gamification.hintPackItem?.priceGems,
      gems: gamification.gems,
      onRefill: () async {
        packEffects = gamification.hintPackEffects;
        final left = await gamification.refillLessonHints(
          lessonAttemptId: attemptId,
        );
        if (left == null) return false;
        if (learning.currentAttempt?.attemptId == attemptId) {
          learning.hintsRefilled(left);
        }
        return true;
      },
    );
    if (added && mounted && learning.currentAttempt?.attemptId == attemptId) {
      ItemActivation.show(context, 'hint_pack', packEffects);
      await _onHintTap();
    }
  }

  bool _blockedByHearts(LearningProvider provider) {
    if (!provider.isOutOfHearts || provider.isLastExercise) return false;
    _showHeartsSheet();
    return true;
  }

  Future<void> _close() async {
    final provider = _provider;
    final saved =
        provider != null &&
        _ownsLesson(provider) &&
        provider.isCompleted &&
        !provider.isCompleting &&
        !provider.completionFailed;
    // The lesson is over and its result is in: nothing to warn about.
    if (saved) return Navigator.of(context).pop(true);
    final shouldExit = await _showExitDialog(context);
    if (shouldExit == true && mounted) Navigator.of(context).pop();
  }

  bool _ownsLesson(LearningProvider provider) =>
      provider == _provider &&
      provider.currentAttempt?.lessonId == widget.lessonId;

  void _onProviderChange() {
    final provider = context.read<LearningProvider>();

    if (provider.currentAttempt != null && !_ownsLesson(provider)) return;
    if (provider.outOfHeartsPromptCount != _seenHeartsPrompts) {
      _seenHeartsPrompts = provider.outOfHeartsPromptCount;
      WidgetsBinding.instance.addPostFrameCallback((_) => _showHeartsSheet());
    }

    if (provider.submitFailureCount != _seenSubmitFailures) {
      _seenSubmitFailures = provider.submitFailureCount;
      AppNotifier.error('errors.submitFailed'.tr());
    }

    if (widget.newlyEnrolled && !provider.isLoading && _ownsLesson(provider)) {
      _welcomeAttempt ??= provider.currentAttempt?.attemptId;
    }
    final result = provider.lessonResult;
    if (result != null &&
        result.attemptId != provider.currentAttempt?.attemptId) {
      return;
    }
    final courseProgress = result?.courseProgress;
    if (courseProgress != null && !identical(result, _appliedResult)) {
      _appliedResult = result;
      context.read<CourseProvider>().applyCourseProgress(
        widget.courseId,
        courseProgress,
      );
    }

    if (!provider.isCompleted) {
      if (_wasCompleted) {
        _initialPercent = _appliedResult?.courseProgress ?? _initialPercent;
        _initialRoadmap = provider.courseRoadmap;
      }
      _wasCompleted = false;
      _recordedAttempt = null;
    }

    // Lesson just completed
    if (!_wasCompleted && provider.isCompleted) {
      _wasCompleted = true;
      SoundService.instance.playComplete();
      return;
    }

    // Answer just submitted (isCurrentAnswered flipped from false → true)
    final answer = provider.currentAnswerResponse;
    final nowAnswered = provider.isCurrentAnswered && answer != null;
    final previousLives = _lastLives;
    _lastLives = provider.livesRemaining;
    if (!nowAnswered) {
      _feedback = null;
      _feedbackId = null;
    }
    if (!_wasAnswered && nowAnswered) {
      final correct = answer.isCorrect;
      _feedbackId = answer.questionAttemptId;
      final last = provider.isLastExercise;
      _feedback = correct
          ? switch (last ? 0 : provider.confirmedRun) {
              5 => LearningCue.five,
              10 => LearningCue.ten,
              _ => LearningCue.correct,
            }
          : previousLives != null && provider.livesRemaining < previousLives
          ? LearningCue.lost
          : null;
      if (correct) {
        SoundService.instance.playCorrect();
      } else {
        SoundService.instance.playWrong();
      }
    }

    // Reset tracking when moving to the next exercise
    if (_wasAnswered && !nowAnswered) {
      _wasCompleted = false;
    }
    _wasAnswered = nowAnswered;
  }

  @override
  Widget build(BuildContext context) {
    return PopScope(
      canPop: false,
      onPopInvokedWithResult: (didPop, result) async {
        if (!didPop) await _close();
      },
      child: Scaffold(
        appBar: AppBar(
          title: Text('lesson.sessionTitle'.tr()),
          leading: IconButton(icon: const Icon(Icons.close), onPressed: _close),
          actions: [
            // TTS Speed Control Button
            const TtsSpeedButton(),
            Consumer<LearningProvider>(
              builder: (context, provider, child) {
                if (!_ownsLesson(provider) || provider.currentLesson == null) {
                  return const SizedBox.shrink();
                }
                return Padding(
                  padding: const EdgeInsets.all(AppSpacing.sm),
                  child: Center(
                    child: Text(
                      '${(provider.currentExerciseIndex + 1).clamp(1, provider.totalExercises)}/${provider.totalExercises}',
                      style: Theme.of(context).textTheme.bodyLarge!.copyWith(
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                  ),
                );
              },
            ),
          ],
        ),
        body: ContentWidth(
          maxWidth: ContentWidth.reading,
          child: Consumer<LearningProvider>(
            builder: (context, provider, child) {
              if (_provider == null ||
                  provider.isLoading ||
                  (provider.currentLesson != null && !_ownsLesson(provider))) {
                return LoadingScreen(message: 'lesson.loadingLesson'.tr());
              }

              if (provider.error != null) {
                return _buildErrorState(context, provider);
              }

              if (provider.currentLesson == null) {
                return Center(child: Text('lesson.noLessonData'.tr()));
              }

              // Show completion screen
              if (provider.isCompleted) {
                return _buildCompletionScreen(context, provider);
              }

              final attempt = provider.currentAttempt?.attemptId;
              final welcome =
                  _welcomeAttempt != null &&
                  attempt == _welcomeAttempt &&
                  provider.currentExerciseIndex == 0 &&
                  !provider.isCurrentAnswered;
              final showFeedback =
                  _feedbackId != null &&
                  _feedbackId ==
                      provider.currentAnswerResponse?.questionAttemptId;
              // Show current exercise
              return Column(
                children: [
                  // Progress bar (thick, rounded — matches template)
                  Padding(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 20,
                      vertical: 10,
                    ),
                    child: Row(
                      children: [
                        Expanded(
                          child: SizedBox(
                            height: 44,
                            child: Stack(
                              alignment: Alignment.center,
                              clipBehavior: Clip.none,
                              children: [
                                Center(
                                  child: ClipRRect(
                                    borderRadius: BorderRadius.circular(
                                      AppRadius.pill,
                                    ),
                                    child: LearningProgressMotion(
                                      scopeId: (
                                        widget.lessonId,
                                        provider.currentAttempt?.attemptId,
                                      ),
                                      value: provider.progress,
                                      builder: (context, fraction) =>
                                          LinearProgressIndicator(
                                            value: fraction,
                                            minHeight: 10,
                                            backgroundColor: Theme.of(context)
                                                .colorScheme
                                                .surfaceContainerHighest,
                                            valueColor:
                                                AlwaysStoppedAnimation<Color>(
                                                  AppColorRoles.primary(
                                                    Theme.of(
                                                          context,
                                                        ).brightness ==
                                                        Brightness.dark,
                                                  ),
                                                ),
                                          ),
                                    ),
                                  ),
                                ),
                                if (welcome ||
                                    (showFeedback && _feedback != null))
                                  InlineCue(
                                    welcome ? LearningCue.enrolled : _feedback!,
                                    key: ValueKey((attempt, _feedbackId)),
                                    size: 64,
                                  ),
                              ],
                            ),
                          ),
                        ),
                        const SizedBox(width: AppSpacing.md),
                        LessonHeartsRow(
                          lives: provider.livesRemaining,
                          unlimited: provider.unlimitedHearts,
                        ),
                        const SizedBox(width: AppSpacing.sm),
                        SizedBox(
                          width: 2 * kMinTapTarget,
                          child: Visibility(
                            maintainSize: true,
                            maintainAnimation: true,
                            maintainState: true,
                            visible: provider.canRequestHint,
                            child: LessonHintButton(
                              remaining: provider.hintsRemaining,
                              loading: provider.isRequestingHint,
                              used: provider.currentHint != null,
                              onPressed: _onHintTap,
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),

                  AnimatedSize(
                    alignment: Alignment.topCenter,
                    clipBehavior: Clip.hardEdge,
                    duration: MediaQuery.disableAnimationsOf(context)
                        ? Duration.zero
                        : const Duration(milliseconds: 200),
                    curve: Curves.easeOut,
                    child: ConstrainedBox(
                      constraints: BoxConstraints(
                        maxHeight: MediaQuery.sizeOf(context).height * 0.3,
                      ),
                      child: SingleChildScrollView(
                        primary: false,
                        child: Column(
                          children: [
                            const XpBoostChip(),
                            _buildPhaseIndicator(
                              context,
                              provider.currentExercise?.phase,
                            ),
                            if (provider.currentExerciseIndex == 0)
                              _buildOutcomeBanner(
                                context,
                                provider.currentLesson?.outcome,
                              ),
                            if (provider.currentHint?.text case final text?
                                when !provider.isCurrentAnswered)
                              LessonHintBanner(
                                key: ValueKey(
                                  'hint-${provider.currentExercise?.id}',
                                ),
                                text: text,
                              ),
                          ],
                        ),
                      ),
                    ),
                  ),

                  // Content
                  Expanded(
                    child: LessonHintScope(
                      struck: provider.currentHint?.strikesOptions == true
                          ? provider.currentHint!.eliminated.toSet()
                          : const {},
                      child: QuickSaveLongPress(
                        key: ValueKey(provider.currentExercise?.id),
                        sourceType: 'course_lesson',
                        sourceReference: provider.currentExercise?.id,
                        contextSentence: provider.currentExercise?.question,
                        child: FxNudge(
                          eventId:
                              showFeedback && provider.isCurrentCorrect == false
                              ? _feedbackId
                              : null,
                          child: _buildExerciseContent(context, provider),
                        ),
                      ),
                    ),
                  ),

                  // Action buttons
                  ValueListenableBuilder(
                    valueListenable: provider.answersSent,
                    builder: (context, _, _) =>
                        _buildActionButtons(context, provider),
                  ),
                ],
              );
            },
          ),
        ),
      ),
    );
  }

  Widget _buildErrorState(BuildContext context, LearningProvider provider) {
    final theme = Theme.of(context);
    final locked = provider.isLessonLocked;
    final contentGap = provider.isContentUnavailable;
    final terminal = locked || contentGap;

    return Center(
      child: SingleChildScrollView(
        padding: const EdgeInsets.symmetric(
          horizontal: AppSpacing.xxl,
          vertical: AppSpacing.xl,
        ),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Container(
              width: 96,
              height: 96,
              decoration: BoxDecoration(
                shape: BoxShape.circle,
                color: terminal
                    ? theme.colorScheme.secondaryContainer
                    : theme.colorScheme.errorContainer,
              ),
              child: Icon(
                locked
                    ? Icons.lock_outline_rounded
                    : contentGap
                    ? Icons.hourglass_empty_rounded
                    : Icons.error_outline_rounded,
                size: 44,
                color: terminal
                    ? theme.colorScheme.onSecondaryContainer
                    : theme.colorScheme.onErrorContainer,
              ),
            ),
            const SizedBox(height: 24),
            Text(
              locked
                  ? 'lesson.lockedTitle'.tr()
                  : contentGap
                  ? 'lesson.contentUnavailableTitle'.tr()
                  : 'common.error'.tr(),
              textAlign: TextAlign.center,
              style: theme.textTheme.titleLarge?.copyWith(
                fontWeight: FontWeight.w700,
              ),
            ),
            const SizedBox(height: 8),
            Text(
              locked
                  ? 'lesson.lockedMessage'.tr()
                  : contentGap
                  ? 'lesson.contentUnavailableMessage'.tr()
                  : provider.error!,
              textAlign: TextAlign.center,
              style: theme.textTheme.bodyMedium?.copyWith(
                color: theme.colorScheme.onSurfaceVariant,
                height: 1.5,
              ),
            ),
            const SizedBox(height: 28),
            if (terminal)
              FilledButton(
                onPressed: () => Navigator.of(context).pop(),
                child: Text('common.back'.tr()),
              )
            else ...[
              FilledButton(
                onPressed: () =>
                    provider.startLesson(widget.courseId, widget.lessonId),
                child: Text('common.retry'.tr()),
              ),
              const SizedBox(height: 8),
              TextButton(
                onPressed: () => Navigator.of(context).pop(),
                child: Text('common.back'.tr()),
              ),
            ],
          ],
        ),
      ),
    );
  }

  Widget _buildPhaseIndicator(BuildContext context, String? phase) {
    final key = switch (phase) {
      'pre_task' => 'lesson.phasePreTask',
      'task_cycle' => 'lesson.phaseTaskCycle',
      'language_focus' => 'lesson.phaseLanguageFocus',
      _ => null,
    };
    if (key == null) return const SizedBox.shrink();

    final colorScheme = Theme.of(context).colorScheme;
    return Padding(
      padding: const EdgeInsets.fromLTRB(20, 0, 20, 10),
      child: Align(
        alignment: Alignment.centerLeft,
        child: Semantics(
          label: key.tr(),
          child: Container(
            padding: const EdgeInsets.symmetric(
              horizontal: AppSpacing.md,
              vertical: 6,
            ),
            decoration: BoxDecoration(
              color: colorScheme.secondaryContainer,
              borderRadius: BorderRadius.circular(AppRadius.pill),
            ),
            child: Text(
              key.tr(),
              style: Theme.of(context).textTheme.labelMedium?.copyWith(
                color: colorScheme.onSecondaryContainer,
                fontWeight: FontWeight.w700,
              ),
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildOutcomeBanner(BuildContext context, String? outcome) {
    if (outcome == null || outcome.trim().isEmpty) {
      return const SizedBox.shrink();
    }
    final colorScheme = Theme.of(context).colorScheme;
    return Padding(
      padding: const EdgeInsets.fromLTRB(20, 0, 20, AppSpacing.md),
      child: Container(
        width: double.infinity,
        padding: const EdgeInsets.all(AppSpacing.md),
        decoration: BoxDecoration(
          color: colorScheme.primaryContainer,
          borderRadius: BorderRadius.circular(AppRadius.md),
        ),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Icon(
              Icons.flag_rounded,
              size: 20,
              color: colorScheme.onPrimaryContainer,
            ),
            const SizedBox(width: 10),
            Expanded(
              child: Text(
                outcome,
                style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                  color: colorScheme.onPrimaryContainer,
                  height: 1.4,
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildExerciseContent(
    BuildContext context,
    LearningProvider provider,
  ) {
    final exercise = provider.currentExercise;

    if (exercise == null) {
      return Center(child: Text('lesson.noExerciseAvailable'.tr()));
    }

    final uiType = exercise.uiType;
    if (uiType != null) {
      switch (uiType) {
        case 'arrange_the_sentence':
          return ArrangeSentenceWidget(
            key: ValueKey(exercise.id),
            exercise: exercise,
            onAnswer: (answer) => provider.submitAnswer(answer),
            onInputChanged: provider.updateDraftAnswer,
            isAnswered: provider.isCurrentAnswered,
            userAnswer:
                provider.currentUserAnswer ?? provider.currentDraftAnswer,
            isCorrect: provider.isCurrentCorrect,
          );
        case 'categorization':
          return CategorizationWidget(
            key: ValueKey(exercise.id),
            exercise: exercise,
            onAnswer: (answer) => provider.submitAnswer(answer),
            onInputChanged: provider.updateDraftAnswer,
            isAnswered: provider.isCurrentAnswered,
            userAnswer:
                provider.currentUserAnswer ?? provider.currentDraftAnswer,
            isCorrect: provider.isCurrentCorrect,
          );
        case 'cognitive_fluidity':
          return CognitiveFluidityWidget(
            key: ValueKey(exercise.id),
            exercise: exercise,
            onAnswer: (answer) => provider.submitAnswer(answer),
            onInputChanged: provider.updateDraftAnswer,
            isAnswered: provider.isCurrentAnswered,
            userAnswer:
                provider.currentUserAnswer ?? provider.currentDraftAnswer,
            isCorrect: provider.isCurrentCorrect,
          );
        case 'collocation_choice':
          return CollocationChoiceWidget(
            key: ValueKey(exercise.id),
            exercise: exercise,
            onAnswer: (answer) => provider.submitAnswer(answer),
            isAnswered: provider.isCurrentAnswered,
            userAnswer: provider.currentUserAnswer,
            isCorrect: provider.isCurrentCorrect,
          );
        case 'dialogue_completion':
          return DialogueCompletionWidget(
            key: ValueKey(exercise.id),
            exercise: exercise,
            onAnswer: (answer) => provider.submitAnswer(answer),
            onInputChanged: provider.updateDraftAnswer,
            isAnswered: provider.isCurrentAnswered,
            userAnswer:
                provider.currentUserAnswer ?? provider.currentDraftAnswer,
            isCorrect: provider.isCurrentCorrect,
          );
        case 'dictation':
          return DictationWidget(
            key: ValueKey(exercise.id),
            exercise: exercise,
            onAnswer: (answer) => provider.submitAnswer(answer),
            isAnswered: provider.isCurrentAnswered,
            userAnswer: provider.currentUserAnswer,
            isCorrect: provider.isCurrentCorrect,
          );
        case 'fill_in_the_blank':
          return FillBlankWidget(
            key: ValueKey(exercise.id),
            exercise: exercise,
            onAnswer: (answer) => provider.submitAnswer(answer),
            isAnswered: provider.isCurrentAnswered,
            userAnswer: provider.currentUserAnswer,
            isCorrect: provider.isCurrentCorrect,
          );
        case 'grammar_correction':
          return GrammarCorrectionWidget(
            key: ValueKey(exercise.id),
            exercise: exercise,
            onAnswer: (answer) => provider.submitAnswer(answer),
            isAnswered: provider.isCurrentAnswered,
            userAnswer: provider.currentUserAnswer,
            isCorrect: provider.isCurrentCorrect,
          );
        case 'image_based_choice':
          return ImageBasedChoiceWidget(
            key: ValueKey(exercise.id),
            exercise: exercise,
            onAnswer: (answer) => provider.submitAnswer(answer),
            isAnswered: provider.isCurrentAnswered,
            userAnswer: provider.currentUserAnswer,
            isCorrect: provider.isCurrentCorrect,
          );
        case 'listen_and_choose':
          return ListeningChoiceWidget(
            key: ValueKey(exercise.id),
            exercise: exercise,
            onAnswer: (answer) => provider.submitAnswer(answer),
            isAnswered: provider.isCurrentAnswered,
            userAnswer: provider.currentUserAnswer,
            isCorrect: provider.isCurrentCorrect,
          );
        case 'match_word_to_meaning':
          return MatchWordMeaningWidget(
            key: ValueKey(exercise.id),
            exercise: exercise,
            onAnswer: (answer) => provider.submitAnswer(answer),
            onInputChanged: provider.updateDraftAnswer,
            isAnswered: provider.isCurrentAnswered,
            userAnswer:
                provider.currentUserAnswer ?? provider.currentDraftAnswer,
            isCorrect: provider.isCurrentCorrect,
          );
        case 'multiple_choice':
          return MultipleChoiceWidget(
            key: ValueKey(exercise.id),
            exercise: exercise,
            onAnswer: (answer) => provider.submitAnswer(answer),
            isAnswered: provider.isCurrentAnswered,
            userAnswer: provider.currentUserAnswer,
            isCorrect: provider.isCurrentCorrect,
          );
        case 'pronunciation_practice':
          return PronunciationPracticeWidget(
            key: ValueKey(exercise.id),
            exercise: exercise,
            onAnswer: (answer) => provider.submitAnswer(answer),
            onInputChanged: provider.updateDraftAnswer,
            onAudio: provider.rememberSpokenAudio,
            isAnswered: provider.isCurrentAnswered,
            userAnswer: provider.currentUserAnswer,
            isCorrect: provider.isCurrentCorrect,
          );
        case 'reading_comprehension':
          return ReadingComprehensionWidget(
            key: ValueKey(exercise.id),
            exercise: exercise,
            onAnswer: (answer) => provider.submitAnswer(answer),
            isAnswered: provider.isCurrentAnswered,
            userAnswer: provider.currentUserAnswer,
            isCorrect: provider.isCurrentCorrect,
          );
        case 'short_writing_answer':
          return ShortWritingAnswerWidget(
            key: ValueKey(exercise.id),
            exercise: exercise,
            onAnswer: (answer) => provider.submitAnswer(answer),
            onInputChanged: provider.updateTypedDraft,
            isAnswered: provider.isCurrentAnswered,
            userAnswer:
                provider.currentUserAnswer ?? provider.currentDraftAnswer,
            isCorrect: provider.isCurrentCorrect,
          );
        case 'speaking_repeat':
          return SpeakingRepeatWidget(
            key: ValueKey(exercise.id),
            exercise: exercise,
            onAnswer: (answer) => provider.submitAnswer(answer),
            onInputChanged: provider.updateDraftAnswer,
            onAudio: provider.rememberSpokenAudio,
            isAnswered: provider.isCurrentAnswered,
            userAnswer: provider.currentUserAnswer,
            isCorrect: provider.isCurrentCorrect,
          );
        case 'translation_choice':
          return TranslationChoiceWidget(
            key: ValueKey(exercise.id),
            exercise: exercise,
            onAnswer: (answer) => provider.submitAnswer(answer),
            isAnswered: provider.isCurrentAnswered,
            userAnswer: provider.currentUserAnswer,
            isCorrect: provider.isCurrentCorrect,
          );
        case 'true_or_false':
          return TrueOrFalseWidget(
            key: ValueKey(exercise.id),
            exercise: exercise,
            onAnswer: (answer) => provider.submitAnswer(answer),
            isAnswered: provider.isCurrentAnswered,
            userAnswer: provider.currentUserAnswer,
            isCorrect: provider.isCurrentCorrect,
          );
        case 'vocabulary_flashcard':
          return VocabularyFlashcardWidget(
            key: ValueKey(exercise.id),
            exercise: exercise,
            onAnswer: (answer) => provider.submitAnswer(answer),
            isAnswered: provider.isCurrentAnswered,
            userAnswer: provider.currentUserAnswer,
            isCorrect: provider.isCurrentCorrect,
          );
      }
    }

    switch (exercise.type) {
      case ExerciseType.multipleChoice:
      case ExerciseType.trueFalse:
        final quiz = QuizWidget(
          key: ValueKey(exercise.id),
          exercise: exercise,
          onAnswer: (answer) => provider.submitAnswer(answer),
          isAnswered: provider.isCurrentAnswered,
          userAnswer: provider.currentUserAnswer,
          isCorrect: provider.isCurrentCorrect,
        );

        // Fade only the incoming choice card, never retain a second player
        // or text field while the question changes.
        final instant =
            provider.currentExerciseIndex == 0 ||
            exercise.audioUrl != null ||
            FxPolicy.reduced(context) ||
            FxPolicy.isLite;
        return TweenAnimationBuilder<double>(
          key: ValueKey(exercise.id),
          tween: Tween(begin: instant ? 1.0 : .75, end: 1),
          duration: instant ? Duration.zero : const Duration(milliseconds: 150),
          builder: (_, opacity, child) =>
              Opacity(opacity: opacity, child: child),
          child: quiz,
        );
      case ExerciseType.fillInBlank:
      case ExerciseType.translate:
        return LessonContentWidget(
          key: ValueKey(exercise.id),
          exercise: exercise,
          onSubmit: (answer) => provider.submitAnswer(answer),
          isAnswered: provider.isCurrentAnswered,
          isCorrect: provider.isCurrentCorrect,
        );

      // Skip below moves on; the server counts an unanswered question as
      // not correct.
      case ExerciseType.unknown:
        return Center(
          child: Padding(
            padding: const EdgeInsets.all(AppSpacing.lg),
            child: Text(
              'lesson.updateAppToAnswer'.tr(),
              textAlign: TextAlign.center,
              style: Theme.of(context).textTheme.bodyLarge,
            ),
          ),
        );

      default:
        return Center(
          child: Text(
            'lesson.exerciseTypeNotImplemented'.tr(
              namedArgs: {'type': exercise.type.name},
            ),
          ),
        );
    }
  }

  Widget _buildActionButtons(BuildContext context, LearningProvider provider) {
    final grading = provider.isGradingCurrent;
    final answered = provider.isCurrentAnswered && !grading;
    final correct = provider.isCurrentCorrect ?? false;
    final canCheckDraft = provider.hasCurrentDraftAnswer && !grading;
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;
    final primaryColor = AppColorRoles.primary(isDark);
    final disabledColor = theme.colorScheme.surfaceContainerHighest;
    final actionForeground = canCheckDraft && !answered
        ? AppColors.textInverted
        : AppColorRoles.textMuted(isDark);

    // Button colour: correct=green, wrong=orange, not answered=primary blue
    final checkColor = answered
        ? (correct ? context.status.success : context.status.warning)
        : primaryColor;
    final checkForeground = answered
        ? (correct ? context.status.onSuccess : context.status.onWarning)
        : actionForeground;

    return Container(
      decoration: BoxDecoration(
        color: Theme.of(context).scaffoldBackgroundColor,
        border: Border(
          top: BorderSide(
            color: theme.dividerColor,
            width: AppBorderWidth.hairline,
          ),
        ),
      ),
      child: SafeArea(
        top: false,
        child: Padding(
          padding: const EdgeInsets.fromLTRB(20, AppSpacing.md, 20, 20),
          child: Row(
            children: [
              // Skip — always visible, outlined pill
              Expanded(
                child: OutlinedButton(
                  // Moving on now could finish the lesson without this answer.
                  onPressed: grading
                      ? null
                      : () {
                          if (!_blockedByHearts(provider)) {
                            provider.skipExercise();
                          }
                        },
                  style: OutlinedButton.styleFrom(
                    foregroundColor: primaryColor,
                    side: BorderSide(
                      color: primaryColor,
                      width: AppBorderWidth.regular,
                    ),
                    shape: RoundedRectangleBorder(
                      borderRadius: AppRadius.mdAll,
                    ),
                    padding: const EdgeInsets.symmetric(vertical: 15),
                  ),
                  child: Text('common.skip'.tr()),
                ),
              ),
              const SizedBox(width: 12),
              // Check / Continue — filled pill
              Expanded(
                flex: 2,
                child: ElevatedButton.icon(
                  onPressed: answered
                      ? () {
                          if (!_blockedByHearts(provider)) {
                            provider.nextExercise();
                          }
                        }
                      : canCheckDraft
                      ? () => provider.submitCurrentDraftAnswer()
                      : null,
                  icon: Icon(
                    answered
                        ? (correct
                              ? Icons.check_circle_outline
                              : Icons.arrow_forward_rounded)
                        : Icons.check_circle_outline,
                    size: 20,
                    color: checkForeground,
                  ),
                  label: Text(
                    answered
                        ? 'lesson.continueButton'.tr()
                        : 'lesson.checkAnswer'.tr(),
                    style: Theme.of(context).textTheme.bodyLarge!.copyWith(
                      fontWeight: FontWeight.w700,
                      color: checkForeground,
                    ),
                  ),
                  style: ElevatedButton.styleFrom(
                    backgroundColor: checkColor,
                    disabledBackgroundColor: disabledColor,
                    disabledForegroundColor: AppColorRoles.textMuted(isDark),
                    foregroundColor: checkForeground,
                    elevation: answered ? 2 : 0,
                    shape: RoundedRectangleBorder(
                      borderRadius: AppRadius.mdAll,
                    ),
                    padding: const EdgeInsets.symmetric(vertical: 15),
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  void _recordCompletion(
    LearningProvider provider,
    String attemptId,
    String? eventId,
  ) {
    bool stillCurrent() =>
        _ownsLesson(provider) &&
        provider.currentAttempt?.attemptId == attemptId &&
        provider.lessonResult?.attemptId == attemptId;

    WidgetsBinding.instance.addPostFrameCallback((_) async {
      if (!mounted || !stillCurrent()) return;
      if (eventId != null) {
        PageStorage.maybeOf(
          context,
        )?.writeState(context, true, identifier: eventId);
      }
      final streakProvider = context.read<StreakProvider>();
      await streakProvider.updateStreak();
      if (!mounted || !stillCurrent()) return;
      if (streakProvider.milestoneJustReached) {
        await StreakMilestoneOverlay.show(
          context,
          scope: _milestones.currentState,
          streakDays: streakProvider.currentStreak,
          onDismiss: streakProvider.clearMilestone,
        );
      }
    });
  }

  Widget _buildCompletionScreen(
    BuildContext context,
    LearningProvider provider,
  ) {
    final reviewItems = provider.reviewItems;
    final saving = provider.isCompleting;
    final response = provider.lessonResult;
    final result = response?.attemptId == provider.currentAttempt?.attemptId
        ? response
        : null;
    final score = result?.correctAnswers ?? provider.score;
    final total = result?.totalQuestions ?? provider.totalExercises;
    final percentage =
        result?.finalScore.toInt() ??
        (total == 0 ? 0 : (score / total * 100).toInt());
    final passMark = result?.passThreshold ?? kDefaultLessonPassMark;
    final passed = result?.passed ?? percentage >= passMark;
    final excellent = passed && percentage >= kDefaultLessonPassMark;
    // A resumed attempt has answers this session never saw: no score of our own.
    final pending = result == null && (saving || provider.isResumedAttempt);

    final attemptId = result?.attemptId;
    final eventId = !pending && passed && attemptId != null
        ? '$attemptId:complete'
        : null;
    if (attemptId != null && _recordedAttempt != attemptId) {
      _recordedAttempt = attemptId;
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) unawaited(provider.loadProductiveFeedback());
      });
      _reward = completionCue(
        result,
        attemptId: attemptId,
        previousPercent: _initialPercent,
        unitCompleted: newlyFinishedUnit(
          _initialRoadmap,
          provider.courseRoadmap,
          widget.courseId,
          widget.lessonId,
        ),
      );
      final seen =
          eventId != null &&
          PageStorage.maybeOf(
                context,
              )?.readState(context, identifier: eventId) ==
              true;
      _celebrationEvent = seen ? null : eventId;
      if (!seen) _recordCompletion(provider, attemptId, eventId);
    }

    return FxMilestoneScope(
      key: _milestones,
      child: LayoutBuilder(
        builder: (context, constraints) => SingleChildScrollView(
          padding: const EdgeInsets.all(AppSpacing.xl),
          child: ConstrainedBox(
            constraints: BoxConstraints(
              minHeight: constraints.maxHeight - AppSpacing.xl * 2,
            ),
            child: Column(
              mainAxisAlignment: MainAxisAlignment.center,
              children: [
                FxCelebrationStage(
                  eventId: eventId == _celebrationEvent ? eventId : null,
                  animateInitial: true,
                  duration: _reward?.duration,
                  artBuilder: (clock, fallback) {
                    final cue = _reward;
                    if (cue == null || FxPolicy.isLite) return fallback;
                    return GestureDetector(
                      behavior: HitTestBehavior.opaque,
                      excludeFromSemantics: true,
                      onTap: () => setState(() => _celebrationEvent = null),
                      child: CueArt(cue, clock, size: 140, fallback: fallback),
                    );
                  },
                  hero: Stack(
                    alignment: Alignment.center,
                    children: [
                      Container(
                        width: 140,
                        height: 140,
                        decoration: BoxDecoration(
                          color:
                              (!passed || excellent
                                      ? context.status.warning
                                      : context.status.success)
                                  .withValues(alpha: 0.2),
                          shape: BoxShape.circle,
                          boxShadow: [
                            BoxShadow(
                              color:
                                  (!passed || excellent
                                          ? context.status.warning
                                          : context.status.success)
                                      .withValues(alpha: 0.3),
                              blurRadius: 20,
                              spreadRadius: 10,
                            ),
                          ],
                        ),
                      ),
                      if (pending && !saving)
                        Icon(
                          Icons.cloud_off_rounded,
                          color: context.status.warning,
                          size: 72,
                        )
                      else if (pending)
                        const SizedBox(
                          width: 56,
                          height: 56,
                          child: AppLoader(),
                        )
                      else if (!passed)
                        Icon(
                          Icons.replay_rounded,
                          color: context.status.warning,
                          size: 72,
                        )
                      else
                        Icon(
                          excellent
                              ? Icons.emoji_events_rounded
                              : Icons.check_rounded,
                          color: excellent
                              ? context.status.warning
                              : context.status.success,
                          size: AppSpacing.xl * 3,
                        ),
                    ],
                  ),
                  body: Column(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      const SizedBox(height: AppSpacing.xxl),
                      if (pending)
                        const SizedBox.shrink()
                      else if (!passed)
                        Text(
                          'lesson.notPassedTitle'.tr(),
                          textAlign: TextAlign.center,
                          style: Theme.of(context).textTheme.headlineMedium
                              ?.copyWith(fontWeight: FontWeight.bold),
                        )
                      else
                        Row(
                          mainAxisAlignment: MainAxisAlignment.center,
                          children: [
                            Icon(
                              excellent
                                  ? Icons.celebration
                                  : Icons.auto_awesome,
                              color: excellent
                                  ? context.status.warning
                                  : AppColors.purple,
                              size: 28,
                            ),
                            const SizedBox(width: 8),
                            Flexible(
                              child: Text(
                                excellent
                                    ? 'lesson.excellent'.tr()
                                    : 'lesson.wellDone'.tr(),
                                textAlign: TextAlign.center,
                                style: Theme.of(context)
                                    .textTheme
                                    .headlineMedium
                                    ?.copyWith(fontWeight: FontWeight.bold),
                              ),
                            ),
                            const SizedBox(width: 8),
                            Icon(
                              excellent
                                  ? Icons.celebration
                                  : Icons.auto_awesome,
                              color: excellent
                                  ? context.status.warning
                                  : AppColors.purple,
                              size: 28,
                            ),
                          ],
                        ),
                      const SizedBox(height: 12),
                      if (!provider.isResumedAttempt || result != null)
                        Text(
                          textAlign: TextAlign.center,
                          'lesson.scoreSummary'.tr(
                            namedArgs: {
                              'score': '$score',
                              'total': '$total',
                              'percentage': '$percentage',
                            },
                          ),
                          style: Theme.of(context).textTheme.titleLarge
                              ?.copyWith(
                                color: AppColorRoles.textSecondary(
                                  Theme.of(context).brightness ==
                                      Brightness.dark,
                                ),
                              ),
                        ),
                      if (!passed && !pending) ...[
                        const SizedBox(height: 4),
                        Text(
                          'lesson.passMarkHint'.tr(
                            namedArgs: {'passMark': '$passMark'},
                          ),
                          textAlign: TextAlign.center,
                          style: Theme.of(context).textTheme.bodyLarge
                              ?.copyWith(
                                color: Theme.of(
                                  context,
                                ).colorScheme.onSurfaceVariant,
                              ),
                        ),
                      ],
                    ],
                  ),
                ),

                const SizedBox(height: 32),

                if (provider.completionFailed) ...[
                  Text(
                    'lesson.resultNotSavedTitle'.tr(),
                    textAlign: TextAlign.center,
                    style: Theme.of(context).textTheme.titleMedium?.copyWith(
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                  const SizedBox(height: 4),
                  Text(
                    'lesson.resultNotSavedMessage'.tr(),
                    textAlign: TextAlign.center,
                    style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                      color: Theme.of(context).colorScheme.onSurfaceVariant,
                    ),
                  ),
                  const SizedBox(height: 12),
                  OutlinedButton.icon(
                    onPressed: saving ? null : provider.retryCompletion,
                    icon: const Icon(Icons.refresh_rounded),
                    label: Text('common.retry'.tr()),
                  ),
                ] else if ((result?.totalXpEarned ?? 0) > 0)
                  Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: AppSpacing.xl,
                      vertical: AppSpacing.md,
                    ),
                    decoration: BoxDecoration(
                      gradient: LinearGradient(
                        colors: [context.status.warning, AppColors.orange],
                      ),
                      borderRadius: BorderRadius.circular(AppRadius.xl),
                      boxShadow: [
                        BoxShadow(
                          color: context.status.warning.withValues(alpha: 0.4),
                          blurRadius: 20,
                          spreadRadius: 2,
                        ),
                      ],
                    ),
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Icon(
                          Icons.stars,
                          color: AppColors.surfaceLight,
                          size: 28,
                        ),
                        const SizedBox(width: 8),
                        Text(
                          '+${result!.totalXpEarned} XP',
                          style: Theme.of(context).textTheme.headlineSmall!
                              .copyWith(
                                fontWeight: FontWeight.bold,
                                color: AppColors.surfaceLight,
                              ),
                        ),
                      ],
                    ),
                  ),

                if ((result?.unitGemsAwarded ?? 0) > 0) ...[
                  const SizedBox(height: AppSpacing.md),
                  Semantics(
                    liveRegion: true,
                    child: Text(
                      'unitRewards.earned'.tr(
                        namedArgs: {'count': '${result!.unitGemsAwarded}'},
                      ),
                      textAlign: TextAlign.center,
                      style: Theme.of(context).textTheme.titleMedium,
                    ),
                  ),
                ],
                const SizedBox(height: 24),
                if (provider.productiveFeedback.isNotEmpty) ...[
                  ProductiveFeedbackNotes(items: provider.productiveFeedback),
                  const SizedBox(height: AppSpacing.md),
                ],
                if (reviewItems.isNotEmpty) ...[
                  LessonReviewList(items: reviewItems),
                  const SizedBox(height: AppSpacing.xl),
                ],
                const PushPermissionCard(),
                const SizedBox(height: 24),

                // Action buttons
                if (!passed) ...[
                  SizedBox(
                    width: double.infinity,
                    child: ElevatedButton.icon(
                      onPressed: saving ? null : provider.restartLesson,
                      icon: const Icon(Icons.replay_rounded),
                      style: ElevatedButton.styleFrom(
                        padding: const EdgeInsets.symmetric(
                          vertical: AppSpacing.lg,
                        ),
                        shape: RoundedRectangleBorder(
                          borderRadius: AppRadius.mdAll,
                        ),
                      ),
                      label: Text(
                        'lesson.practiceAgain'.tr(),
                        style: const TextStyle(
                          fontSize: 18,
                          fontWeight: FontWeight.bold,
                        ),
                      ),
                    ),
                  ),
                  const SizedBox(height: 12),
                  SizedBox(
                    width: double.infinity,
                    child: OutlinedButton(
                      onPressed: saving
                          ? null
                          : () => Navigator.pop(context, true),
                      style: OutlinedButton.styleFrom(
                        padding: const EdgeInsets.symmetric(
                          vertical: AppSpacing.lg,
                        ),
                        shape: RoundedRectangleBorder(
                          borderRadius: AppRadius.mdAll,
                        ),
                      ),
                      child: Text(
                        'lesson.continueButton'.tr(),
                        style: const TextStyle(fontSize: 18),
                      ),
                    ),
                  ),
                ] else if (result?.nextLessonUnlocked != null) ...[
                  SizedBox(
                    width: double.infinity,
                    child: ElevatedButton.icon(
                      onPressed: saving
                          ? null
                          : () => Navigator.pushReplacement(
                              context,
                              MaterialPageRoute(
                                builder: (_) => LearningSessionScreen(
                                  lessonId: result!.nextLessonUnlocked!,
                                  courseId: widget.courseId,
                                ),
                              ),
                            ),
                      icon: const Icon(Icons.arrow_forward),
                      style: ElevatedButton.styleFrom(
                        padding: const EdgeInsets.symmetric(
                          vertical: AppSpacing.lg,
                        ),
                        backgroundColor: context.status.success,
                        foregroundColor: context.status.onSuccess,
                        shape: RoundedRectangleBorder(
                          borderRadius: AppRadius.mdAll,
                        ),
                      ),
                      label: Text(
                        LocaleKeys.lesson_nextLesson.tr(),
                        style: const TextStyle(
                          fontSize: 18,
                          fontWeight: FontWeight.bold,
                        ),
                      ),
                    ),
                  ),
                  const SizedBox(height: 12),
                  SizedBox(
                    width: double.infinity,
                    child: OutlinedButton(
                      onPressed: saving
                          ? null
                          : () => Navigator.pop(context, true),
                      style: OutlinedButton.styleFrom(
                        padding: const EdgeInsets.symmetric(
                          vertical: AppSpacing.lg,
                        ),
                        shape: RoundedRectangleBorder(
                          borderRadius: AppRadius.mdAll,
                        ),
                      ),
                      child: Text(
                        'lesson.continueButton'.tr(),
                        style: const TextStyle(fontSize: 18),
                      ),
                    ),
                  ),
                ] else
                  SizedBox(
                    width: double.infinity,
                    child: ElevatedButton(
                      onPressed: saving
                          ? null
                          : () => Navigator.pop(context, true),
                      style: ElevatedButton.styleFrom(
                        padding: const EdgeInsets.symmetric(
                          vertical: AppSpacing.lg,
                        ),
                        backgroundColor: context.status.success,
                        foregroundColor: context.status.onSuccess,
                        shape: RoundedRectangleBorder(
                          borderRadius: AppRadius.mdAll,
                        ),
                      ),
                      child: Text(
                        'lesson.continueButton'.tr(),
                        style: TextStyle(
                          fontSize: 18,
                          fontWeight: FontWeight.bold,
                        ),
                      ),
                    ),
                  ),

                const SizedBox(height: 12),

                if (passed && percentage < kDefaultLessonPassMark)
                  SizedBox(
                    width: double.infinity,
                    child: OutlinedButton(
                      onPressed: saving ? null : provider.restartLesson,
                      style: OutlinedButton.styleFrom(
                        padding: const EdgeInsets.symmetric(
                          vertical: AppSpacing.lg,
                        ),
                        shape: RoundedRectangleBorder(
                          borderRadius: AppRadius.mdAll,
                        ),
                      ),
                      child: Text(
                        'lesson.practiceAgain'.tr(),
                        style: TextStyle(fontSize: 18),
                      ),
                    ),
                  ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Future<bool?> _showExitDialog(BuildContext context) {
    return showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text('lesson.exitLessonTitle'.tr()),
        content: Text('lesson.exitLessonMessage'.tr()),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: Text('common.cancel'.tr()),
          ),
          TextButton(
            onPressed: () => Navigator.pop(context, true),
            style: TextButton.styleFrom(
              foregroundColor: Theme.of(context).colorScheme.error,
            ),
            child: Text('lesson.exit'.tr()),
          ),
        ],
      ),
    );
  }
}
