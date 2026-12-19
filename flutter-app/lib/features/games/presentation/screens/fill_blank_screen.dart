import 'package:lexilingo_app/core/ui/app_notifier.dart';
import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'dart:async';
import 'dart:math' show max;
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
import 'package:lexilingo_app/features/games/presentation/widgets/answer_option_fx.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/game_load_state.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/game_powerup_tray.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/game_progress_bar.dart';

/// Fill in the Blank game screen.
///
/// Shows a sentence with a missing word and 4 answer options in a 2×2 grid.
/// 15-second countdown per question with grammar tip feedback.
class FillBlankScreen extends StatefulWidget {
  const FillBlankScreen({super.key});

  @override
  State<FillBlankScreen> createState() => _FillBlankScreenState();
}

class _FillBlankScreenState extends State<FillBlankScreen> {
  Timer? _timer;
  int _questionIndex = 0;
  int _timeLeft = 15;
  int _maxTimeForQuestion = 15;
  int _freezeLeft = 0;
  int _correctCount = 0;
  int _consecutiveCorrect = 0;
  int? _selectedIndex;
  bool _answered = false;
  bool _gameLoaded = false;
  bool _isFinishing = false;
  bool _powerUpPending = false;
  AnswerVerdict? _verdict;
  final _scroll = ScrollController();
  final Map<String, String> _submittedAnswers = {};

  /// The server's verdicts: questions arrive without their answers.
  final Map<String, GameAttempt> _graded = {};
  bool _grading = false;

  /// Set once the verdict is revealed; drives the option effects.
  Object? _revealId;
  final Set<int> _eliminatedIndices = {};
  bool _luckyCloverActive = false;
  bool _luckyCloverRescue = false;
  final List<String> _rescuedIds = [];
  int _scoreMultiplier = 1;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      context.read<GamesProvider>().loadFillBlank().then((_) {
        if (mounted) _startQuestion();
      });
    });
  }

  @override
  void dispose() {
    _timer?.cancel();
    _scroll.dispose();
    super.dispose();
  }

  void _startQuestion() {
    _fx.reset();
    final provider = context.read<GamesProvider>();
    final game = provider.fillBlank;
    if (game == null) return;
    final seconds = game.timerSecondsPerQuestion;
    setState(() {
      _gameLoaded = true;
      _timeLeft = seconds;
      _maxTimeForQuestion = _timeLeft;
      _freezeLeft = 0;
      _selectedIndex = null;
      _answered = false;
      _verdict = null;
      _revealId = null;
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
      // Nothing counts down behind a sheet, a dialog or another page.
      if (ModalRoute.of(context)?.isCurrent == false) return;
      if (_powerUpPending || _grading) return;
      if (_fx.pausesCountdown) return;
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

  String _answerOf(FillBlankQuestion q) =>
      _graded[q.id]?.reveal['correct_answer'] as String? ?? '';

  /// Records a miss with the server and shows the answer it sends back.
  Future<void> _resolveOnServer(FillBlankQuestion q, String sessionId) async {
    final result = await context.read<GamesProvider>().resolveItem(
      sessionId,
      q.id,
    );
    if (result != null && mounted) setState(() => _graded[q.id] = result);
  }

  bool _onPowerUpUsed(String itemType, Map<String, dynamic> effects) {
    if (_answered || _isFinishing) return false;
    final game = context.read<GamesProvider>().fillBlank;
    if (game == null) return false;
    final q = game.questions[_questionIndex];
    switch (itemType) {
      case ShopItemEntity.effectTimeFreeze:
        final seconds = (effects['seconds'] as num?)?.toInt() ?? 10;
        setState(() => _freezeLeft += seconds);
        break;
      case ShopItemEntity.effectExtraTime:
        final seconds = (effects['seconds'] as num?)?.toInt() ?? 20;
        setState(() {
          _timeLeft += seconds;
          _maxTimeForQuestion = max(_maxTimeForQuestion, _timeLeft);
        });
        break;
      case ShopItemEntity.effectSkipToken:
        _timer?.cancel();
        _submittedAnswers[q.id] = '';
        _rescuedIds.add(q.id);
        setState(() {
          _answered = true;
          _consecutiveCorrect = 0;
          _verdict = AnswerVerdict.skipped;
        });
        final skipped = GameAttempt.fromSkip(effects);
        if (skipped != null) {
          _graded[q.id] = skipped;
        } else {
          unawaited(_resolveOnServer(q, game.sessionId));
        }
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
    final game = context.read<GamesProvider>().fillBlank!;
    final q = game.questions[_questionIndex];
    _submittedAnswers[q.id] = '';
    setState(() {
      _answered = true;
      _consecutiveCorrect = 0;
      _verdict = AnswerVerdict.timeout;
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
    final game = provider.fillBlank!;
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
    // A reply for a question no longer on screen must not land on this one.
    if (questionIndex != _questionIndex) {
      setState(() => _grading = false);
      return;
    }
    if (result == null) {
      setState(() {
        _grading = false;
        _selectedIndex = null;
      });
      AppNotifier.error('errors.submitFailed'.tr());
      return;
    }
    _timer?.cancel();
    _graded[q.id] = result;
    final correct = result.correct;
    // A short beat, then the verdict and its sound land together.
    final landed = await beatBeforeReveal(
      correct: correct,
      stillCurrent: () => mounted && questionIndex == _questionIndex,
    );
    if (!landed) return;
    if (!correct && _luckyCloverActive) {
      _fx.expire(ShopItemEntity.effectLuckyClover);
      if (result.raw['rescued'] == true || _luckyCloverRescue) {
        _rescuedIds.add(q.id);
      }
      _luckyCloverActive = false;
      _luckyCloverRescue = false;
    }
    _submittedAnswers[q.id] = q.options[index];
    if (correct) _correctCount++;
    _consecutiveCorrect = correct ? _consecutiveCorrect + 1 : 0;
    setState(() {
      _grading = false;
      _selectedIndex = index;
      _answered = true;
      _verdict = correct ? AnswerVerdict.correct : AnswerVerdict.wrong;
      _revealId = '${game.sessionId}:$questionIndex';
    });
    _revealFeedback();
  }

  void _nextQuestion() {
    if (!mounted || _isFinishing || !_answered) return;
    final game = context.read<GamesProvider>().fillBlank;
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
    final game = provider.fillBlank;
    if (game != null) {
      await provider.completeGame(
        gameType: GameType.fillBlank,
        sessionId: game.sessionId,
        score: _correctCount * _scoreMultiplier,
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
    final game = provider.fillBlank!;
    final xpResult = await provider.completeGame(
      gameType: GameType.fillBlank,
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
            gameType: GameType.fillBlank,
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

  Widget _optionCard(FillBlankQuestion q, int i) {
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final eliminated = _eliminatedIndices.contains(i);
    final disabled =
        _answered || _grading || _isFinishing || _powerUpPending || eliminated;
    Color? accent;
    IconData? icon;
    if (eliminated) {
      icon = Icons.close_rounded;
    } else if (_answered && q.options[i] == _answerOf(q)) {
      accent = theme.brightness == Brightness.dark
          ? AppColors.greenSuccessBright
          : AppColors.greenSuccess;
      icon = Icons.check_circle_outline;
    } else if (_selectedIndex == i) {
      accent = _answered ? colors.error : colors.primary;
      if (_answered) icon = Icons.cancel_outlined;
    }
    final foreground = eliminated
        ? colors.onSurfaceVariant
        : accent ?? colors.onSurface;
    final background = eliminated
        ? colors.surfaceContainerHighest
        : Color.alphaBlend(
            accent?.withValues(alpha: 0.1) ?? Colors.transparent,
            colors.surfaceContainerLow,
          );

    final isAnswer = _answered && q.options[i] == _answerOf(q);
    return AnswerOptionFx(
      eventId: _answered ? _revealId : null,
      isCorrect: isAnswer,
      isWrongPick: _answered && !isAnswer && _selectedIndex == i,
      child: Material(
        color: background,
        clipBehavior: Clip.antiAlias,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(AppRadius.md),
          side: BorderSide(color: accent ?? colors.outlineVariant),
        ),
        child: InkWell(
          onTap: disabled ? null : () => _selectAnswer(i),
          child: Padding(
            padding: const EdgeInsets.symmetric(
              horizontal: AppSpacing.md,
              vertical: AppSpacing.xs,
            ),
            child: Row(
              children: [
                if (icon != null) ...[
                  Icon(icon, color: foreground, size: 18),
                  const SizedBox(width: AppSpacing.xs),
                ],
                Expanded(
                  child: Text(
                    q.options[i],
                    textAlign: TextAlign.center,
                    style: theme.textTheme.bodyMedium?.copyWith(
                      fontWeight: FontWeight.w600,
                      color: foreground,
                      decoration: eliminated
                          ? TextDecoration.lineThrough
                          : null,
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
          final game = provider.fillBlank;
          if (provider.error != null) {
            return GameLoadState(
              message: 'games.loadFailed'.tr(),
              onRetry: () async {
                await provider.loadFillBlank();
                if (mounted) _startQuestion();
              },
            );
          }
          if (game == null || game.questions.isEmpty) {
            return GameLoadState(
              message: 'games.emptyGame'.tr(),
              onRetry: () async {
                await provider.loadFillBlank();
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
          final theme = Theme.of(context);
          final colors = theme.colorScheme;
          final frozenColor = theme.brightness == Brightness.dark
              ? const Color(0xFF22D3EE)
              : const Color(0xFF0891B2);
          final timerColor = _freezeLeft > 0
              ? frozenColor
              : _timeLeft <= 5
              ? AppColors.errorBright
              : null;
          // One elimination per question: the server names two wrong options.
          final canRevealWrongOptions =
              _eliminatedIndices.isEmpty && q.options.length > 2;

          return Scaffold(
            appBar: AppBar(
              backgroundColor: Theme.of(context).colorScheme.surface,
              elevation: 0,
              title: Text(
                'fillBlank.questionProgress'.tr(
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
                    child: GameTimerPill(
                      key: _fx.clock,
                      timeLeft: _timeLeft,
                      total: _maxTimeForQuestion,
                      frozen: _freezeLeft > 0,
                      freezeLeft: _freezeLeft,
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
                      // Progress bar
                      GameProgressBar(
                        value: _questionIndex / game.questions.length,
                      ),
                      Padding(
                        padding: const EdgeInsets.symmetric(
                          horizontal: AppSpacing.lg,
                          vertical: AppSpacing.sm,
                        ),
                        child: GamePowerUpTray(
                          feedback: _fx,
                          availableTypes: gamePowerUpsFor(GameType.fillBlank),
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
                            if (_luckyCloverActive)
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
                      ),
                      if (_scoreMultiplier > 1)
                        Padding(
                          padding: const EdgeInsets.only(bottom: AppSpacing.sm),
                          child: ActivePowerUpBadge(
                            key: _fx.multiplier,
                            itemType: ShopItemEntity.effectScoreMultiplier,
                            label: 'games.fx.xpMultiplier'.tr(
                              namedArgs: {'multiplier': '$_scoreMultiplier'},
                            ),
                          ),
                        ),
                      if (_luckyCloverActive)
                        Padding(
                          padding: EdgeInsets.only(bottom: AppSpacing.sm),
                          child: ActivePowerUpBadge(
                            key: _fx.protection,
                            itemType: ShopItemEntity.effectLuckyClover,
                            label: 'games.luckyCloverActive'.tr(),
                          ),
                        ),
                      GameProgressBar(
                        value: _timeLeft / _maxTimeForQuestion,
                        height: 8,
                        color: timerColor,
                      ),
                      Expanded(
                        child: SingleChildScrollView(
                          controller: _scroll,
                          padding: const EdgeInsets.all(AppSpacing.lg),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              // Question sentence
                              Container(
                                key: _fx.answer,
                                width: double.infinity,
                                padding: const EdgeInsets.all(AppSpacing.lg),
                                decoration: BoxDecoration(
                                  color: colors.surfaceContainerLow,
                                  borderRadius: BorderRadius.circular(
                                    AppRadius.lg,
                                  ),
                                  border: Border.all(
                                    color: colors.outlineVariant,
                                  ),
                                ),
                                child: Text(
                                  q.sentence,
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
                              const SizedBox(height: 20),
                              // Options grid
                              Builder(
                                builder: (context) {
                                  final scale =
                                      MediaQuery.textScalerOf(
                                        context,
                                      ).scale(14) /
                                      14;
                                  final single = scale > 1.6;
                                  return GridView(
                                    physics:
                                        const NeverScrollableScrollPhysics(),
                                    shrinkWrap: true,
                                    // A fixed height: a ratio made the cells
                                    // grow with the window.
                                    gridDelegate:
                                        SliverGridDelegateWithFixedCrossAxisCount(
                                          crossAxisCount: single ? 1 : 2,
                                          mainAxisSpacing: 12,
                                          crossAxisSpacing: 12,
                                          mainAxisExtent:
                                              (single ? 56.0 : 72.0) *
                                              scale.clamp(1.0, 2.6),
                                        ),
                                    children: List.generate(
                                      q.options.length,
                                      (i) => _optionCard(q, i),
                                    ),
                                  );
                                },
                              ),
                              if (_verdict != null) ...[
                                const SizedBox(height: AppSpacing.lg),
                                if (_verdict == AnswerVerdict.wrong &&
                                    _rescuedIds.contains(q.id))
                                  Padding(
                                    padding: const EdgeInsets.only(
                                      bottom: AppSpacing.sm,
                                    ),
                                    child: ActivePowerUpBadge(
                                      itemType:
                                          ShopItemEntity.effectLuckyClover,
                                      label: 'games.cloverSaved'.tr(),
                                    ),
                                  ),
                                AnswerFeedbackPanel(
                                  eventId: '${game.sessionId}:$_questionIndex',
                                  consecutiveCorrect: _consecutiveCorrect,
                                  verdict: _verdict!,
                                  chosen: _selectedIndex == null
                                      ? ''
                                      : q.options[_selectedIndex!],
                                  correctAnswer: _answerOf(q),
                                  completedText: q.sentence.replaceFirst(
                                    RegExp(r'_{2,}'),
                                    _answerOf(q),
                                  ),
                                  explanation:
                                      _graded[q.id]?.reveal['explanation']
                                          as String? ??
                                      '',
                                  ruleTip:
                                      _graded[q.id]?.reveal['grammar_tip']
                                          as String? ??
                                      '',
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
                ],
              ),
            ),
          );
        },
      ),
    );
  }
}
