import 'package:lexilingo_app/core/widgets/list_sheet.dart';
import 'package:lexilingo_app/core/widgets/app_icon_tile.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/core/services/quick_save_vocabulary_service.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'package:lexilingo_app/features/games/domain/entities/game_entities.dart';
import 'package:lexilingo_app/features/games/presentation/screens/word_scramble_screen.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/answer_feedback.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/game_word_audio_button.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';

class ScrambleWordReview {
  final ScrambleWord word;
  final AnswerVerdict verdict;
  final String answer;
  final bool usedHint;

  const ScrambleWordReview({
    required this.word,
    required this.verdict,
    required this.answer,
    required this.usedHint,
  });

  AnswerFeedbackPanel buildFeedback({
    Object? eventId,
    int consecutiveCorrect = 0,
    Widget? trailing,
  }) => AnswerFeedbackPanel(
    eventId: eventId,
    consecutiveCorrect: consecutiveCorrect,
    verdict: verdict,
    chosen: answer.isEmpty ? null : answer,
    correctAnswer: [
      word.word,
      if (word.ipaPronunciation?.isNotEmpty ?? false) word.ipaPronunciation!,
    ].join('  '),
    explanation: word.definition,
    explanationLabel: 'games.answerFeedback.meaningLabel'.tr(),
    completedText: word.exampleSentence,
    extra: word.vietnameseTranslation,
    trailing: trailing,
  );
}

class WordScrambleReviewScreen extends StatefulWidget {
  final GameResult result;
  final List<ScrambleWordReview> words;
  final int timerSeconds;

  const WordScrambleReviewScreen({
    super.key,
    required this.result,
    required this.words,
    this.timerSeconds = 0,
  });

  @override
  State<WordScrambleReviewScreen> createState() =>
      _WordScrambleReviewScreenState();
}

class _WordScrambleReviewScreenState extends State<WordScrambleReviewScreen> {
  final _added = <String>{};
  final _audio = GameWordAudio();
  bool _saving = false;
  bool _saveFailed = false;

  @override
  void dispose() {
    _audio.dispose();
    super.dispose();
  }

  Future<void> _practiceMissed(List<ScrambleWordReview> missed) async {
    _audio.stop();
    final timed = widget.timerSeconds > 0
        ? await showListSheet<bool>(
            context,
            (sheetContext) => ListSheet(
              title: 'wordScramble.practiceMissed'.tr(),
              children: [
                for (final (timed, icon, label) in const [
                  (false, Icons.timer_off_outlined, 'practiceUntimed'),
                  (true, Icons.timer_outlined, 'practiceTimed'),
                ])
                  SheetTile(
                    leading: AppIconTile(
                      icon: icon,
                      color: AppColors.primary,
                      size: 44,
                    ),
                    title: 'wordScramble.$label'.tr(),
                    trailing: const Icon(Icons.chevron_right_rounded),
                    onTap: () => Navigator.pop(sheetContext, timed),
                  ),
              ],
            ),
          )
        : false;
    if (!mounted || timed == null) return;

    final correct = await Navigator.push<int>(
      context,
      MaterialPageRoute(
        builder: (_) => WordScrambleScreen(
          initialLevel: widget.result.cefrLevel,
          practiceWords: [for (final entry in missed) entry.word],
          practiceTimerSeconds: timed ? widget.timerSeconds : 0,
        ),
      ),
    );
    if (!mounted || correct == null) return;
    AppNotifier.info(
      'wordScramble.practiceResult'.tr(
        namedArgs: {'correct': '$correct', 'total': '${missed.length}'},
      ),
    );
  }

  Future<void> _addToReview(List<ScrambleWordReview> missed) async {
    if (_saving) return;
    setState(() {
      _saving = true;
      _saveFailed = false;
    });

    final service = sl<QuickSaveVocabularyService>();
    for (final entry in missed) {
      final word = entry.word;
      if (_added.contains(word.wordId)) continue;

      var isDue = false;
      try {
        final saved = await service.quickSaveWord(
          word: word.word,
          sourceType: 'word_scramble',
          sourceReference: word.wordId,
          contextSentence: word.exampleSentence,
          definition: word.definition,
          translation: word.vietnameseTranslation,
          difficultyLevel: word.cefrLevel,
          reviewNow: true,
        );
        isDue = saved.inReviewQueue;
      } catch (_) {
        // Continue saving the remaining words and leave this one retryable.
      }
      if (!mounted) return;
      setState(() {
        if (isDue) {
          _added.add(word.wordId);
        } else {
          _saveFailed = true;
        }
      });
    }
    setState(() => _saving = false);
  }

  @override
  Widget build(BuildContext context) {
    final words = widget.words;
    final result = widget.result;
    final theme = Theme.of(context);
    final missed = words
        .where((word) => word.verdict != AnswerVerdict.correct)
        .toList();
    final remaining = missed.length - _added.length;
    final skipped = words.where(
      (word) => word.verdict == AnswerVerdict.skipped,
    );
    final timedOut = words.where(
      (word) => word.verdict == AnswerVerdict.timeout,
    );
    final hinted = words.where((word) => word.usedHint);
    final assessment =
        result.accuracy >= 90 && hinted.isEmpty && result.cefrLevel != 'C2'
        ? 'wordScramble.assessmentAdvance'
        : result.accuracy >= 60
        ? 'wordScramble.assessmentPractice'
        : 'wordScramble.assessmentReview';

    return PopScope(
      canPop: !_saving,
      child: Scaffold(
        appBar: AppBar(title: Text('wordScramble.reviewTitle'.tr())),
        bottomNavigationBar: missed.isEmpty
            ? null
            : SafeArea(
                top: false,
                child: ContentWidth(
                  maxWidth: ContentWidth.reading,
                  child: Padding(
                    padding: const EdgeInsets.fromLTRB(
                      AppSpacing.lg,
                      AppSpacing.sm,
                      AppSpacing.lg,
                      AppSpacing.md,
                    ),
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        if (_saveFailed && !_saving)
                          Padding(
                            padding: const EdgeInsets.only(
                              bottom: AppSpacing.sm,
                            ),
                            child: Text(
                              'wordScramble.addReviewFailed'.tr(),
                              style: TextStyle(color: theme.colorScheme.error),
                              textAlign: TextAlign.center,
                            ),
                          ),
                        FilledButton.icon(
                          onPressed: _saving || remaining == 0
                              ? null
                              : () => _addToReview(missed),
                          icon: _saving
                              ? const SizedBox.square(
                                  dimension: 16,
                                  child: CircularProgressIndicator(
                                    strokeWidth: 2,
                                  ),
                                )
                              : Icon(
                                  remaining == 0
                                      ? Icons.check_rounded
                                      : Icons.playlist_add_rounded,
                                ),
                          label: Text(
                            (remaining == 0
                                    ? 'wordScramble.addedToReview'
                                    : 'wordScramble.addToReview')
                                .tr(
                                  namedArgs: {
                                    'count':
                                        '${remaining == 0 ? _added.length : remaining}',
                                  },
                                ),
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              ),
        body: SafeArea(
          child: ContentWidth(
            maxWidth: ContentWidth.reading,
            child: ListView(
              padding: const EdgeInsets.all(AppSpacing.lg),
              children: [
                Card(
                  margin: EdgeInsets.zero,
                  child: Padding(
                    padding: const EdgeInsets.all(AppSpacing.lg),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          'wordScramble.reviewScore'.tr(
                            namedArgs: {
                              'level': result.cefrLevel,
                              'correct': '${result.correctAnswers}',
                              'total': '${result.totalQuestions}',
                            },
                          ),
                          style: theme.textTheme.titleLarge,
                        ),
                        const SizedBox(height: AppSpacing.md),
                        Wrap(
                          spacing: AppSpacing.lg,
                          runSpacing: AppSpacing.sm,
                          children: [
                            Text(
                              'wordScramble.reviewSkipped'.tr(
                                namedArgs: {'count': '${skipped.length}'},
                              ),
                            ),
                            Text(
                              'wordScramble.reviewTimeout'.tr(
                                namedArgs: {'count': '${timedOut.length}'},
                              ),
                            ),
                            Text(
                              'wordScramble.reviewHinted'.tr(
                                namedArgs: {'count': '${hinted.length}'},
                              ),
                            ),
                          ],
                        ),
                        const SizedBox(height: AppSpacing.md),
                        Text(
                          assessment.tr(),
                          style: theme.textTheme.bodyMedium,
                        ),
                        if (missed.isNotEmpty) ...[
                          const SizedBox(height: AppSpacing.md),
                          OutlinedButton.icon(
                            onPressed: _saving
                                ? null
                                : () => _practiceMissed(missed),
                            icon: const Icon(Icons.replay_rounded),
                            label: Text('wordScramble.practiceMissed'.tr()),
                          ),
                        ],
                      ],
                    ),
                  ),
                ),
                const SizedBox(height: AppSpacing.xl),
                Text(
                  'wordScramble.reviewWords'.tr(),
                  style: theme.textTheme.titleMedium,
                ),
                const SizedBox(height: AppSpacing.md),
                for (final word in words)
                  Padding(
                    padding: const EdgeInsets.only(bottom: AppSpacing.md),
                    child: word.buildFeedback(
                      trailing: GameWordAudioButton(
                        audio: _audio,
                        word: word.word.word,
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
}
