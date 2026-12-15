import 'package:lexilingo_app/core/ui/app_notifier.dart';
import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'dart:async';
import 'package:confetti/confetti.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/widgets/lottie_loading_widget.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/shop_item.dart';
import 'package:lexilingo_app/features/games/domain/entities/game_entities.dart';
import 'package:lexilingo_app/features/games/domain/game_powerups.dart';
import 'package:lexilingo_app/features/games/presentation/providers/games_provider.dart';
import 'package:lexilingo_app/features/games/presentation/screens/game_result_screen.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/answer_feedback.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/game_load_state.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/game_powerup_tray.dart';

/// Grammar Quiz game screen.
///
/// Similar to Fill in the Blank but shows the grammar topic, uses a 12-second
/// timer, and provides adaptive grammar mastery feedback.
class GrammarQuizScreen extends StatefulWidget {
  const GrammarQuizScreen({super.key});

  @override
  State<GrammarQuizScreen> createState() => _GrammarQuizScreenState();
}

class _GrammarQuizScreenState extends State<GrammarQuizScreen> {
  late ConfettiController _confettiController;
  Timer? _timer;
  int _questionIndex = 0;
  int _timeLeft = 12;
  int _freezeLeft = 0;
  int _correctCount = 0;
  int? _selectedIndex;
  bool _answered = false;
  bool _gameLoaded = false;
  bool _isFinishing = false;
  bool _powerUpPending = false;
  AnswerVerdict? _verdict;
  String? _masteryNote;
  final _scroll = ScrollController();
  final Map<String, String> _submittedAnswers = {};

  /// The server's verdicts: the quiz arrives without its answers.
  final Map<String, GameAttempt> _graded = {};
  bool _grading = false;
  final Set<int> _eliminatedIndices = {};
  bool _luckyCloverActive = false;
  bool _luckyCloverRescue = false;
  final List<String> _rescuedIds = [];
  int _scoreMultiplier = 1;

  // Per-topic correct tracking for mastery message
  final Map<String, int> _topicCorrect = {};
  final Map<String, int> _topicTotal = {};

  @override
  void initState() {
    super.initState();
    _confettiController = ConfettiController(
      duration: const Duration(seconds: 2),
    );
    WidgetsBinding.instance.addPostFrameCallback((_) {
      context.read<GamesProvider>().loadGrammarQuiz().then((_) {
        if (mounted) _startQuestion();
      });
    });
  }

  @override
  void dispose() {
    _timer?.cancel();
    _confettiController.dispose();
    _scroll.dispose();
    super.dispose();
  }

  void _startQuestion() {
    _fx.reset();
    final game = context.read<GamesProvider>().grammarQuiz;
    if (game == null) return;
    setState(() {
      _gameLoaded = true;
      _timeLeft = game.timerSecondsPerQuestion;
      _freezeLeft = 0;
      _selectedIndex = null;
      _answered = false;
      _verdict = null;
      _masteryNote = null;
      _eliminatedIndices.clear();
    });
    if (_scroll.hasClients) _scroll.jumpTo(0);
    _timer?.cancel();
    _timer = Timer.periodic(const Duration(seconds: 1), (t) {
      if (!mounted) {
        t.cancel();
        return;
      }
      // The clock waits while an answer is being graded.
      if (_powerUpPending || _grading) return;
      if (_freezeLeft > 0) {
        setState(() => _freezeLeft--);
        if (_freezeLeft == 0) _fx.expire(ShopItemEntity.effectTimeFreeze);
        return;
      }
      setState(() => _timeLeft--);
      if (_timeLeft <= 0) {
        t.cancel();
        _handleTimeout();
      }
    });
  }

  String _answerOf(GrammarQuizQuestion q) =>
      _graded[q.id]?.reveal['correct_answer'] as String? ?? '';
  String _explanationOf(GrammarQuizQuestion q) =>
      _graded[q.id]?.reveal['explanation'] as String? ?? '';

  /// Records a miss with the server and shows the answer it sends back.
  Future<void> _resolveOnServer(GrammarQuizQuestion q, String sessionId) async {
    final result = await context.read<GamesProvider>().resolveItem(
      sessionId,
      q.id,
    );
    if (result != null && mounted) setState(() => _graded[q.id] = result);
  }

  bool _onPowerUpUsed(String itemType, Map<String, dynamic> effects) {
    if (_answered || _isFinishing) return false;
    final game = context.read<GamesProvider>().grammarQuiz;
    if (game == null) return false;
    final q = game.questions[_questionIndex];
    switch (itemType) {
      case ShopItemEntity.effectTimeFreeze:
        final seconds = (effects['seconds'] as num?)?.toInt() ?? 10;
        setState(() => _freezeLeft += seconds);
        break;
      case ShopItemEntity.effectExtraTime:
        final seconds = (effects['seconds'] as num?)?.toInt() ?? 20;
        setState(() => _timeLeft += seconds);
        break;
      case ShopItemEntity.effectSkipToken:
        _timer?.cancel();
        _submittedAnswers[q.id] = '';
        _rescuedIds.add(q.id);
        _recordTopic(q.topic, false);
        setState(() {
          _answered = true;
          _verdict = AnswerVerdict.skipped;
          _masteryNote = _buildMasteryMessage(q.topic);
        });
        unawaited(_resolveOnServer(q, game.sessionId));
        _revealFeedback();
        break;
      case ShopItemEntity.effectRevealHint:
        // The server knows which options are wrong and names two.
        final eliminate = (effects['eliminate'] as List? ?? const [])
            .map((e) => '$e')
            .toSet();
        if (!q.options.any(eliminate.contains)) return false;
        setState(() {
          for (final (i, option) in q.options.indexed) {
            if (eliminate.contains(option)) _eliminatedIndices.add(i);
          }
        });
        break;
      case ShopItemEntity.effectLuckyClover:
        setState(() {
          _luckyCloverRescue = effects['rescue'] == true;
          _luckyCloverActive = true;
        });
        break;
      case ShopItemEntity.effectScoreMultiplier:
        final multiplier = (effects['multiplier'] as num?)?.toInt() ?? 2;
        setState(() => _scoreMultiplier = multiplier);
        break;
      default:
        return false;
    }
    return true;
  }

  void _handleTimeout() {
    if (_answered || _grading) return;
    final game = context.read<GamesProvider>().grammarQuiz!;
    final q = game.questions[_questionIndex];
    _submittedAnswers[q.id] = '';
    _recordTopic(q.topic, false);
    setState(() {
      _answered = true;
      _verdict = AnswerVerdict.timeout;
      _masteryNote = _buildMasteryMessage(q.topic);
    });
    unawaited(_resolveOnServer(q, game.sessionId));
    _revealFeedback();
  }

  void _revealFeedback() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted || !_scroll.hasClients) return;
      _scroll.animateTo(
        _scroll.position.maxScrollExtent,
        duration: const Duration(milliseconds: 300),
        curve: Curves.easeOut,
      );
    });
  }

  Future<void> _selectAnswer(int index) async {
    if (_answered ||
        _grading ||
        _isFinishing ||
        _powerUpPending ||
        _eliminatedIndices.contains(index)) {
      return;
    }
    final provider = context.read<GamesProvider>();
    final game = provider.grammarQuiz!;
    final q = game.questions[_questionIndex];
    final questionIndex = _questionIndex;
    setState(() {
      _grading = true;
      _selectedIndex = index;
    });
    final result = await provider.attemptItem(
      game.sessionId,
      q.id,
      q.options[index],
    );
    if (!mounted) return;
    setState(() => _grading = false);
    // A reply for a question no longer on screen must not land on this one.
    if (questionIndex != _questionIndex) return;
    if (result == null) {
      setState(() => _selectedIndex = null);
      AppNotifier.error('errors.submitFailed'.tr());
      return;
    }
    _timer?.cancel();
    _graded[q.id] = result;
    final correct = result.correct;
    if (!correct && _luckyCloverActive) {
      _fx.expire(ShopItemEntity.effectLuckyClover);
      if (_luckyCloverRescue) _rescuedIds.add(q.id);
      _luckyCloverActive = false;
      _luckyCloverRescue = false;
    }
    _submittedAnswers[q.id] = q.options[index];
    if (correct) _correctCount++;
    _recordTopic(q.topic, correct);
    final masteryMsg = _buildMasteryMessage(q.topic);
    setState(() {
      _selectedIndex = index;
      _answered = true;
      _verdict = correct ? AnswerVerdict.correct : AnswerVerdict.wrong;
      _masteryNote = masteryMsg;
    });
    _revealFeedback();
  }

  void _recordTopic(String topic, bool correct) {
    _topicTotal[topic] = (_topicTotal[topic] ?? 0) + 1;
    if (correct) _topicCorrect[topic] = (_topicCorrect[topic] ?? 0) + 1;
  }

  String _buildMasteryMessage(String topic) {
    final total = _topicTotal[topic] ?? 0;
    final correct = _topicCorrect[topic] ?? 0;
    if (total < 3) return '';
    final pct = correct / total * 100;
    if (pct >= 80) {
      return 'grammarQuiz.greatMastery'.tr(
        namedArgs: {'topic': _formatTopic(topic)},
      );
    }
    if (pct >= 50) {
      return 'grammarQuiz.keepPracticing'.tr(
        namedArgs: {'topic': _formatTopic(topic)},
      );
    }
    return 'grammarQuiz.reviewConcepts'.tr(
      namedArgs: {'topic': _formatTopic(topic)},
    );
  }

  String _formatTopic(String t) => t
      .replaceAll('_', ' ')
      .split(' ')
      .map((w) {
        if (w.isEmpty) return w;
        return w[0].toUpperCase() + w.substring(1);
      })
      .join(' ');

  void _nextQuestion() {
    if (!mounted || _isFinishing || !_answered) return;
    final game = context.read<GamesProvider>().grammarQuiz;
    if (game == null) return;
    if (_questionIndex + 1 >= game.questions.length) {
      _finishGame();
      return;
    }
    setState(() => _questionIndex++);
    _startQuestion();
  }

  Future<void> _abandonGame() async {
    if (_isFinishing || _powerUpPending) return;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text('games.exitTitle'.tr()),
        content: Text('games.exitXpByQuestions'.tr()),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx, false),
            child: Text('games.keepPlaying'.tr()),
          ),
          TextButton(
            onPressed: () => Navigator.pop(ctx, true),
            child: Text('games.exit'.tr()),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted || _isFinishing || _powerUpPending) {
      return;
    }
    _isFinishing = true;
    _timer?.cancel();
    final provider = context.read<GamesProvider>();
    final game = provider.grammarQuiz;
    if (game != null) {
      await provider.completeGame(
        gameType: GameType.grammarQuiz,
        sessionId: game.sessionId,
        score: _correctCount,
        totalQuestions: game.questions.length,
        correctAnswers: _correctCount,
        rescuedIds: _rescuedIds,
        answers: [
          for (final q in game.questions)
            {'id': q.id, 'answer': _submittedAnswers[q.id] ?? ''},
        ],
      );
    }
    if (mounted) Navigator.of(context).pop();
  }

  void _finishGame() async {
    if (_isFinishing) return;
    _isFinishing = true;
    _timer?.cancel();
    final provider = context.read<GamesProvider>();
    final game = provider.grammarQuiz!;
    // Celebrate if accuracy ≥ 60% (skill: gamification-confetti-win)
    if (game.questions.isNotEmpty &&
        _correctCount / game.questions.length >= 0.6) {
      _confettiController.play();
      await Future.delayed(const Duration(milliseconds: 1200));
    }
    if (!mounted) return;
    final xpResult = await provider.completeGame(
      gameType: GameType.grammarQuiz,
      sessionId: game.sessionId,
      score: _correctCount * _scoreMultiplier,
      totalQuestions: game.questions.length,
      correctAnswers: _correctCount,
      rescuedIds: _rescuedIds,
      answers: [
        for (final question in game.questions)
          {'id': question.id, 'answer': _submittedAnswers[question.id] ?? ''},
      ],
    );
    if (!mounted) return;
    Navigator.pushReplacement(
      context,
      MaterialPageRoute(
        builder: (_) => GameResultScreen(
          result: GameResult(
            gameType: GameType.grammarQuiz,
            cefrLevel: provider.selectedLevel,
            score: _correctCount * _scoreMultiplier,
            totalQuestions: game.questions.length,
            correctAnswers: _correctCount,
            xpEarned: xpResult?.xpAwarded ?? 0,
            durationSeconds: provider.lastGameResult?.durationSeconds ?? 0,
            xpResult: xpResult,
          ),
          xpResult: xpResult,
        ),
      ),
    );
  }

  final _fx = PowerUpEffects();

  @override
  Widget build(BuildContext context) => _fx.wrap(_buildGame(context));

  Widget _buildGame(BuildContext context) {
    return PopScope(
      canPop: false,
      onPopInvokedWithResult: (didPop, _) {
        if (!didPop) _abandonGame();
      },
      child: Consumer<GamesProvider>(
        builder: (context, provider, _) {
          if (provider.isLoading) {
            return const Scaffold(
              body: Center(child: LottieLoadingWidget.medium()),
            );
          }
          final game = provider.grammarQuiz;
          if (provider.error != null) {
            return GameLoadState(
              message: 'games.loadFailed'.tr(),
              onRetry: () async {
                await provider.loadGrammarQuiz();
                if (mounted) _startQuestion();
              },
            );
          }
          if (game == null || game.questions.isEmpty) {
            return GameLoadState(
              message: 'games.emptyGame'.tr(),
              onRetry: () async {
                await provider.loadGrammarQuiz();
                if (mounted) _startQuestion();
              },
            );
          }
          if (!_gameLoaded) {
            return const Scaffold(
              body: Center(child: LottieLoadingWidget.medium()),
            );
          }
          final q = game.questions[_questionIndex];
          // One elimination per question: the server names two wrong options.
          final canRevealWrongOptions =
              _eliminatedIndices.isEmpty && q.options.length > 2;

          return Scaffold(
            appBar: AppBar(
              backgroundColor: Theme.of(context).colorScheme.surface,
              elevation: 0,
              title: Text(
                'grammarQuiz.questionProgress'.tr(
                  namedArgs: {
                    'current': '${_questionIndex + 1}',
                    'total': '${game.questions.length}',
                  },
                ),
                style: TextStyle(
                  color: Theme.of(context).colorScheme.onSurface,
                ),
              ),
              actions: [
                Padding(
                  padding: const EdgeInsets.only(right: AppSpacing.md),
                  child: Center(
                    child: _TimerWidget(
                      key: _fx.clock,
                      timeLeft: _timeLeft,
                      total: game.timerSecondsPerQuestion,
                      frozen: _freezeLeft > 0,
                    ),
                  ),
                ),
              ],
            ),
            body: ContentWidth(
              maxWidth: ContentWidth.reading,
              child: Stack(
                children: [
                  Column(
                    children: [
                      LinearProgressIndicator(
                        value: _questionIndex / game.questions.length,
                        backgroundColor: Theme.of(
                          context,
                        ).colorScheme.surfaceContainerHighest,
                        color: AppColors.primary,
                        minHeight: 4,
                      ),
                      Expanded(
                        child: SingleChildScrollView(
                          controller: _scroll,
                          padding: const EdgeInsets.all(AppSpacing.lg),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              GamePowerUpTray(
                                feedback: _fx,
                                availableTypes: gamePowerUpsFor(
                                  GameType.grammarQuiz,
                                ),
                                gameSessionId: game.sessionId,
                                gameItemId: q.id,
                                enabled:
                                    !_answered &&
                                    !_grading &&
                                    !_isFinishing &&
                                    !_powerUpPending,
                                disabledTypes: {
                                  if (!canRevealWrongOptions)
                                    ShopItemEntity.effectRevealHint,
                                  if (_luckyCloverActive ||
                                      (_questionIndex ==
                                              game.questions.length - 1 &&
                                          !canRevealWrongOptions))
                                    ShopItemEntity.effectLuckyClover,
                                  if (_scoreMultiplier > 1)
                                    ShopItemEntity.effectScoreMultiplier,
                                },
                                onUsePendingChanged: (pending) {
                                  if (mounted) {
                                    setState(() => _powerUpPending = pending);
                                  }
                                },
                                onUse: _onPowerUpUsed,
                              ),
                              if (_scoreMultiplier > 1)
                                Padding(
                                  padding: const EdgeInsets.only(
                                    bottom: AppSpacing.sm,
                                  ),
                                  child: ActivePowerUpBadge(
                                    key: _fx.multiplier,
                                    itemType:
                                        ShopItemEntity.effectScoreMultiplier,
                                    label: 'games.fx.xpMultiplier'.tr(
                                      namedArgs: {
                                        'multiplier': '$_scoreMultiplier',
                                      },
                                    ),
                                  ),
                                ),
                              if (_luckyCloverActive)
                                Padding(
                                  padding: EdgeInsets.only(top: AppSpacing.sm),
                                  child: ActivePowerUpBadge(
                                    key: _fx.protection,
                                    itemType: ShopItemEntity.effectLuckyClover,
                                    label: 'games.luckyCloverActive'.tr(),
                                  ),
                                ),
                              const SizedBox(height: AppSpacing.md),
                              // Topic chip
                              Chip(
                                label: Text(
                                  _formatTopic(game.topic),
                                  style: Theme.of(context).textTheme.bodySmall
                                      ?.copyWith(
                                        color: AppColors.primary,
                                        fontWeight: FontWeight.bold,
                                      ),
                                ),
                                backgroundColor: AppColors.primary.withValues(
                                  alpha: 0.1,
                                ),
                                side: const BorderSide(
                                  color: AppColors.primary,
                                ),
                              ),
                              const SizedBox(height: AppSpacing.md),
                              // Timer bar
                              LinearProgressIndicator(
                                value:
                                    (_timeLeft / game.timerSecondsPerQuestion)
                                        .clamp(0.0, 1.0),
                                backgroundColor: Theme.of(
                                  context,
                                ).colorScheme.surfaceContainerHighest,
                                color: _timeLeft > 4
                                    ? AppColors.primary
                                    : AppColors.errorBright,
                                minHeight: 6,
                              ),
                              const SizedBox(height: AppSpacing.lg),
                              // Question
                              Container(
                                key: _fx.answer,
                                width: double.infinity,
                                padding: EdgeInsets.all(AppSpacing.lg),
                                decoration: BoxDecoration(
                                  color: Theme.of(context).colorScheme.surface,
                                  borderRadius: BorderRadius.circular(
                                    AppRadius.md,
                                  ),
                                  boxShadow: [
                                    BoxShadow(
                                      color: Theme.of(context)
                                          .colorScheme
                                          .shadow
                                          .withValues(alpha: 0.05),
                                      blurRadius: 6,
                                    ),
                                  ],
                                ),
                                child: Text(
                                  q.question,
                                  style: Theme.of(context).textTheme.titleMedium
                                      ?.copyWith(
                                        fontWeight: FontWeight.w600,
                                        color: Theme.of(
                                          context,
                                        ).colorScheme.onSurface,
                                        height: 1.5,
                                      ),
                                ),
                              ),
                              const SizedBox(height: AppSpacing.lg),
                              // Answer cards
                              ...List.generate(q.options.length, (i) {
                                final eliminated = _eliminatedIndices.contains(
                                  i,
                                );
                                Color bg = Theme.of(
                                  context,
                                ).colorScheme.surface;
                                Color border = Theme.of(
                                  context,
                                ).colorScheme.outlineVariant;
                                Color text = Theme.of(
                                  context,
                                ).colorScheme.onSurface;
                                IconData? icon;
                                if (_answered) {
                                  if (q.options[i] == _answerOf(q)) {
                                    bg = AppColors.greenSuccess.withValues(
                                      alpha: 0.1,
                                    );
                                    border = AppColors.greenSuccess;
                                    text = AppColors.greenSuccess;
                                    icon = Icons.check_circle_outline;
                                  } else if (i == _selectedIndex) {
                                    bg = Theme.of(
                                      context,
                                    ).colorScheme.error.withValues(alpha: 0.08);
                                    border = AppColors.errorBright;
                                    text = AppColors.errorBright;
                                    icon = Icons.cancel_outlined;
                                  }
                                } else if (_selectedIndex == i) {
                                  bg = AppColors.primary.withValues(alpha: 0.1);
                                  border = AppColors.primary;
                                  text = AppColors.primary;
                                } else if (eliminated) {
                                  bg = Theme.of(
                                    context,
                                  ).colorScheme.surfaceContainerHighest;
                                  text = Theme.of(context)
                                      .colorScheme
                                      .onSurfaceVariant
                                      .withValues(alpha: 0.4);
                                }
                                return GestureDetector(
                                  onTap: _powerUpPending || eliminated
                                      ? null
                                      : () => _selectAnswer(i),
                                  child: AnimatedContainer(
                                    duration: const Duration(milliseconds: 180),
                                    margin: const EdgeInsets.only(
                                      bottom: AppSpacing.sm,
                                    ),
                                    padding: const EdgeInsets.symmetric(
                                      horizontal: AppSpacing.lg,
                                      vertical: AppSpacing.lg,
                                    ),
                                    decoration: BoxDecoration(
                                      color: bg,
                                      borderRadius: BorderRadius.circular(
                                        AppRadius.md,
                                      ),
                                      border: Border.all(
                                        color: border,
                                        width: 1.5,
                                      ),
                                    ),
                                    child: Row(
                                      children: [
                                        if (icon != null) ...[
                                          Icon(icon, color: border, size: 18),
                                          const SizedBox(width: AppSpacing.sm),
                                        ],
                                        Expanded(
                                          child: Text(
                                            q.options[i],
                                            style: Theme.of(context)
                                                .textTheme
                                                .bodyMedium
                                                ?.copyWith(
                                                  fontWeight: FontWeight.w500,
                                                  color: text,
                                                ),
                                          ),
                                        ),
                                      ],
                                    ),
                                  ),
                                );
                              }),
                              if (_verdict != null) ...[
                                const SizedBox(height: AppSpacing.sm),
                                AnswerFeedbackPanel(
                                  verdict: _verdict!,
                                  chosen: _selectedIndex == null
                                      ? ''
                                      : q.options[_selectedIndex!],
                                  correctAnswer: _answerOf(q),
                                  explanation: _explanationOf(q),
                                  extra: _masteryNote,
                                ),
                              ],
                            ],
                          ),
                        ),
                      ),
                      if (_answered)
                        GameNextBar(
                          label: _questionIndex + 1 >= game.questions.length
                              ? 'games.answerFeedback.seeResults'.tr()
                              : 'games.answerFeedback.next'.tr(),
                          onPressed: _nextQuestion,
                        ),
                    ],
                  ),
                  // Confetti overlay (skill: gamification-confetti-win)
                  Align(
                    alignment: Alignment.topCenter,
                    child: ConfettiWidget(
                      confettiController: _confettiController,
                      blastDirectionality: BlastDirectionality.explosive,
                      numberOfParticles: 20,
                      gravity: 0.4,
                      colors: const [
                        AppColors.primary,
                        AppColors.accentYellow,
                        AppColors.greenSuccessBright,
                        AppColors.orange,
                      ],
                    ),
                  ),
                ],
              ),
            ),
          );
        },
      ),
    );
  }
}

class _TimerWidget extends StatelessWidget {
  final int timeLeft;
  final int total;
  final bool frozen;
  const _TimerWidget({
    super.key,
    required this.timeLeft,
    required this.total,
    this.frozen = false,
  });

  @override
  Widget build(BuildContext context) {
    final ratio = total > 0 ? timeLeft / total : 0.0;
    // Frozen time reads as ice, not as the urgency colour of the seconds left.
    final color = frozen
        ? AppColors.skyBlue
        : ratio > 0.5
        ? AppColors.greenSuccess
        : ratio > 0.25
        ? AppColors.orange
        : AppColors.errorBright;
    return Container(
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.sm,
        vertical: AppSpacing.xs,
      ),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.1),
        borderRadius: BorderRadius.circular(AppRadius.sm),
        border: Border.all(color: color),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          if (frozen) ...[
            Icon(Icons.ac_unit_rounded, size: 14, color: color),
            const SizedBox(width: AppSpacing.xs),
          ],
          Text(
            '${timeLeft}s',
            style: Theme.of(context).textTheme.bodyMedium?.copyWith(
              fontWeight: FontWeight.bold,
              color: color,
            ),
          ),
        ],
      ),
    );
  }
}
