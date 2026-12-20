import 'package:lexilingo_app/core/fx/engagement_cue.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/core/widgets/widgets.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/providers/flashcard_provider.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/review_session_entity.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/widgets/flashcard_widget.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/widgets/review_deck.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/widgets/review_quality_buttons.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/widgets/session_header.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/screens/session_complete_screen.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/screens/vocabulary_speaking_practice_screen.dart';
import 'package:lexilingo_app/features/voice/presentation/widgets/tts_speed_selector.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';

/// Flashcard Review Screen (Presentation Layer)
/// Interactive flashcard review with animations
/// Clean Code: Single responsibility - handles review UI only
class FlashcardReviewScreen extends StatefulWidget {
  const FlashcardReviewScreen({super.key});

  @override
  State<FlashcardReviewScreen> createState() => _FlashcardReviewScreenState();
}

class _FlashcardReviewScreenState extends State<FlashcardReviewScreen>
    with SingleTickerProviderStateMixin {
  late AnimationController _slideController;
  ReviewQuality? _selected;
  bool get _submitting => _selected != null;
  bool get _static => FxPolicy.reduced(context) || FxPolicy.isLite;
  DateTime? _finishing;
  bool _showingSummary = false;

  @override
  void initState() {
    super.initState();
    _slideController = AnimationController(
      duration: const Duration(milliseconds: 320),
      vsync: this,
    );

    // Start review session
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      final provider = context.read<FlashcardProvider>();
      if (!provider.hasSession) {
        provider.startReviewSession();
      }
    });
  }

  @override
  void dispose() {
    _slideController.dispose();
    super.dispose();
  }

  Future<void> _handleReview(ReviewQuality quality) async {
    // The buttons only lock once the provider is loading, which is after the
    // card has flown out; a second tap in that window rated the card twice.
    final provider = context.read<FlashcardProvider>();
    final session = provider.currentSession;
    if (_submitting ||
        !provider.isCardFlipped ||
        session?.currentCard == null) {
      return;
    }
    final epoch = provider.resetEpoch;
    if (session!.remainingCards == 1) EngagementCue.deck.warm(context);
    setState(() => _selected = quality);
    try {
      if (!_static) await _slideController.forward(from: 0).orCancel;
      if (!mounted ||
          provider.isStale(epoch) ||
          session.startedAt != provider.currentSession?.startedAt ||
          session.currentCard != provider.currentSession?.currentCard ||
          ModalRoute.of(context)?.isActive == false) {
        return;
      }
      await provider.submitReview(quality);
      if (mounted &&
          !provider.isStale(epoch) &&
          provider.currentSession?.startedAt == session.startedAt) {
        _finishing = session.startedAt;
      }
    } on TickerCanceled {
      // Disposed during the exit.
    } finally {
      if (mounted) {
        _slideController.reset();
        setState(() => _selected = null);
      }
    }
  }

  void _finish(FlashcardProvider provider, ReviewSessionEntity session) {
    if (!mounted ||
        _showingSummary ||
        ModalRoute.isCurrentOf(context) == false ||
        provider.currentSession?.startedAt != session.startedAt) {
      return;
    }
    _showingSummary = true;
    if (provider.unsavedCount > 0) {
      AppNotifier.warning(
        'flashcard.unsavedResults'.tr(
          namedArgs: {'count': '${provider.unsavedCount}'},
        ),
      );
    }
    final deck = provider.completedDeck;
    Navigator.of(context).pushReplacement(
      MaterialPageRoute(
        builder: (_) =>
            SessionCompleteScreen(session: session, completedDeck: deck),
      ),
    );
  }

  Future<void> _openSpeakingPractice() async {
    if (_submitting) return;
    final provider = context.read<FlashcardProvider>();
    final session = provider.currentSession;
    await Navigator.of(context).push<void>(
      MaterialPageRoute(
        builder: (_) => ChangeNotifierProvider.value(
          value: provider,
          child: const VocabularySpeakingPracticeScreen(returnToDeck: true),
        ),
      ),
    );
    // A speaking review can complete the same deck. This route owns the summary.
    if (mounted &&
        ModalRoute.isCurrentOf(context) == true &&
        session?.startedAt == provider.currentSession?.startedAt &&
        provider.currentSession?.isCompleted == true) {
      setState(() => _finishing = session?.startedAt);
    }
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
          onPressed: () {
            _showExitDialog(context);
          },
        ),
        title: Text(
          'flashcard.reviewSessionTitle'.tr(),
          style: TextStyle(fontSize: 18, fontWeight: FontWeight.w600),
        ),
        centerTitle: true,
        actions: [
          IconButton(
            tooltip: 'lesson.exercise.speakingTitle'.tr(),
            icon: const Icon(Icons.mic_none_rounded),
            onPressed: _openSpeakingPractice,
          ),
          // TTS Speed Control Button
          const TtsSpeedButton(),
          const SizedBox(width: 8),
        ],
      ),
      body: ContentWidth(
        maxWidth: ContentWidth.reading,
        child: Consumer<FlashcardProvider>(
          builder: (context, provider, child) {
            // Loading state
            if (provider.isLoading && !provider.hasSession) {
              return LoadingScreen(message: 'flashcard.loadingVocabulary'.tr());
            }

            // Error state
            if (provider.errorMessage != null) {
              return Center(
                child: Padding(
                  padding: const EdgeInsets.all(AppSpacing.xl),
                  child: Column(
                    mainAxisAlignment: MainAxisAlignment.center,
                    children: [
                      const Icon(
                        Icons.error_outline,
                        size: 64,
                        color: AppColors.orange,
                      ),
                      const SizedBox(height: 16),
                      Text(
                        provider.errorMessage!,
                        textAlign: TextAlign.center,
                        style: Theme.of(context).textTheme.bodyLarge!,
                      ),
                      const SizedBox(height: 24),
                      ElevatedButton(
                        onPressed: () {
                          provider.clearError();
                          provider.startReviewSession();
                        },
                        child: Text('flashcard.tryAgain'.tr()),
                      ),
                    ],
                  ),
                ),
              );
            }

            if (provider.nothingDue) {
              final theme = Theme.of(context);
              return Center(
                child: Padding(
                  padding: const EdgeInsets.all(AppSpacing.xl),
                  child: Column(
                    mainAxisAlignment: MainAxisAlignment.center,
                    children: [
                      Icon(
                        Icons.check_circle_outline_rounded,
                        size: 64,
                        color: theme.colorScheme.primary,
                      ),
                      const SizedBox(height: 16),
                      Text(
                        'flashcard.nothingDueTitle'.tr(),
                        textAlign: TextAlign.center,
                        style: theme.textTheme.titleLarge?.copyWith(
                          fontWeight: FontWeight.w800,
                        ),
                      ),
                      const SizedBox(height: 8),
                      Text(
                        'flashcard.nothingDueBody'.tr(),
                        textAlign: TextAlign.center,
                        style: theme.textTheme.bodyMedium,
                      ),
                      const SizedBox(height: 24),
                      FilledButton(
                        onPressed: () => Navigator.of(context).maybePop(),
                        child: Text('flashcard.nothingDueAction'.tr()),
                      ),
                    ],
                  ),
                ),
              );
            }

            // No session
            if (!provider.hasSession) {
              return Center(
                child: Text('flashcard.noReviewSessionAvailable'.tr()),
              );
            }

            final session = provider.currentSession!;
            final currentCard = session.currentCard;

            if (currentCard == null) {
              if (!session.isCompleted) {
                // Loaded cards exhausted while background preload is still running
                return const Center(
                  child: CircularProgressIndicator(strokeWidth: 3),
                );
              }
              // A dialog can cover the route while the final save settles.
              // Resume only when this screen owns navigation again.
              if (!_submitting &&
                  !provider.isSaving &&
                  !_showingSummary &&
                  session.startedAt == _finishing &&
                  ModalRoute.isCurrentOf(context) != false) {
                WidgetsBinding.instance.addPostFrameCallback(
                  (_) => _finish(provider, session),
                );
              }
              return Center(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    const CircularProgressIndicator(strokeWidth: 3),
                    const SizedBox(height: AppSpacing.md),
                    Text(
                      'flashcard.savingResults'.tr(),
                      style: Theme.of(context).textTheme.bodyMedium,
                    ),
                  ],
                ),
              );
            }

            final card = Padding(
              padding: const EdgeInsets.symmetric(horizontal: 28, vertical: 12),
              child: ReviewDeck(
                behind: session.remainingCards - 1,
                exit: _slideController,
                child: FlashcardWidget(
                  key: ValueKey((
                    session.startedAt,
                    currentCard.userVocabulary.id,
                  )),
                  card: currentCard,
                  isFlipped: provider.isCardFlipped,
                  onTap: () {
                    if (!_submitting) provider.flipCard();
                  },
                ),
              ),
            );
            final buttons = ReviewQualityButtons(
              onQualitySelected: _handleReview,
              selected: _selected,
              isLoading: provider.isLoading || _submitting,
            );
            final ratings = Visibility(
              visible: provider.isCardFlipped,
              maintainSize: true,
              maintainAnimation: true,
              maintainState: true,
              child: _static
                  ? buttons
                  : AnimatedSlide(
                      offset: provider.isCardFlipped
                          ? Offset.zero
                          : const Offset(0, .12),
                      duration: const Duration(milliseconds: 210),
                      curve: Curves.easeOutCubic,
                      child: AnimatedOpacity(
                        opacity: provider.isCardFlipped ? 1 : 0,
                        duration: const Duration(milliseconds: 160),
                        child: buttons,
                      ),
                    ),
            );
            return SafeArea(
              child: LayoutBuilder(
                builder: (context, box) {
                  final compact =
                      box.maxHeight < 540 ||
                      MediaQuery.textScalerOf(context).scale(16) > 20;
                  final header = SessionHeader(session: session);
                  if (compact) {
                    return Column(
                      children: [
                        header,
                        Expanded(
                          child: SingleChildScrollView(
                            key: ValueKey((
                              session.startedAt,
                              session.reviewedCards,
                            )),
                            child: Column(
                              children: [
                                SizedBox(
                                  height:
                                      box.maxHeight.clamp(260.0, 390.0) * .8,
                                  child: card,
                                ),
                                ratings,
                              ],
                            ),
                          ),
                        ),
                      ],
                    );
                  }
                  return Column(
                    children: [
                      header,
                      Expanded(
                        child: Align(
                          alignment: const Alignment(0, -.15),
                          child: card,
                        ),
                      ),
                      ratings,
                    ],
                  );
                },
              ),
            );
          },
        ),
      ),
    );
  }

  void _showExitDialog(BuildContext context) {
    showDialog(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: Text('flashcard.exitReviewTitle'.tr()),
        content: Text('flashcard.exitReviewMessage'.tr()),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(dialogContext).pop(),
            child: Text('common.cancel'.tr()),
          ),
          TextButton(
            onPressed: () {
              final provider = context.read<FlashcardProvider>();
              provider.endSession();
              Navigator.of(dialogContext).pop(); // Close dialog
              Navigator.of(context).pop(); // Close screen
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
