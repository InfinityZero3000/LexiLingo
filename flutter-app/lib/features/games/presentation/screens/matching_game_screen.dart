import 'package:lexilingo_app/core/ui/app_notifier.dart';
import 'package:lexilingo_app/core/services/sound_service.dart';
import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'dart:async';
import 'dart:math' show max;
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
import 'package:lexilingo_app/features/games/presentation/widgets/game_load_state.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/game_powerup_tray.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/game_progress_bar.dart';

/// Matching Game screen.
///
/// Two columns: words (left) and definitions/matches (right).
/// Player taps a word then taps its match. Correct pairs disappear with green
/// flash; wrong pairs shake red and apply a penalty.
class MatchingGameScreen extends StatefulWidget {
  const MatchingGameScreen({super.key});

  @override
  State<MatchingGameScreen> createState() => _MatchingGameScreenState();
}

class _MatchingGameScreenState extends State<MatchingGameScreen> {
  late ConfettiController _confettiController;
  Timer? _timer;
  int _timeLeft = 45;
  int _maxTime = 45;
  int _freezeLeft = 0;
  bool _gameLoaded = false;
  String? _selectedWord; // Word column selection (pair id)
  String? _selectedMatch; // Match column selection
  Set<String> _matchedIds = {};
  Map<String, _PairState> _matchState = {};
  int _correctCount = 0;
  bool _isFinishing = false;
  bool _powerUpPending = false;
  bool _roundSolved = false;
  bool _luckyCloverActive = false;
  bool _luckyCloverRescue = false;
  // A rescue whose reply was lost: the server may hold it, so the clover stays
  // on this pair until the retry confirms it.
  String? _pendingRescueId;
  final List<String> _rescuedIds = [];
  // A rescued pair submits the learner's real pick so the server grades it
  // wrong; the clover only buys its XP.
  final Map<String, String> _rescuedPicks = {};

  /// wordId → the definition the server confirmed for it.
  final Map<String, String> _matchedTexts = {};
  bool _checking = false;
  String? _swappedWordId;
  int _scoreMultiplier = 1;

  @override
  void initState() {
    super.initState();
    _confettiController = ConfettiController(
      duration: const Duration(seconds: 2),
    );
    WidgetsBinding.instance.addPostFrameCallback((_) {
      context.read<GamesProvider>().loadMatchingGame().then((_) {
        if (mounted) _initGame();
      });
    });
  }

  @override
  void dispose() {
    _timer?.cancel();
    _confettiController.dispose();
    super.dispose();
  }

  void _initGame() {
    _fx.reset();
    final game = context.read<GamesProvider>().matching;
    if (game == null) return;
    setState(() {
      _gameLoaded = true;
      _timeLeft = game.timerSeconds;
      _maxTime = _timeLeft;
      _freezeLeft = 0;
      _matchedIds = {};
      _matchedTexts.clear();
      _rescuedIds.clear();
      _rescuedPicks.clear();
      _pendingRescueId = null;
      _matchState = {};
      _selectedWord = null;
      _selectedMatch = null;
    });
    _startTimer();
  }

  void _startTimer() {
    _timer?.cancel();
    _timer = Timer.periodic(const Duration(seconds: 1), (t) {
      if (!mounted) {
        t.cancel();
        return;
      }
      // Nothing counts down behind a sheet, a dialog or another page.
      if (ModalRoute.of(context)?.isCurrent == false) return;
      if (_powerUpPending || _checking) return;
      if (_fx.pausesCountdown) return;
      if (_freezeLeft > 0) {
        setState(() => _freezeLeft--);
        if (_freezeLeft == 0) _fx.expire(ShopItemEntity.effectTimeFreeze);
        return;
      }
      setState(() => _timeLeft--);
      if (_timeLeft <= 0) {
        t.cancel();
        _finishGame();
      }
    });
  }

  void _selectWord(String pairId) {
    if (_isFinishing ||
        _powerUpPending ||
        _roundSolved ||
        _checking ||
        _matchedIds.contains(pairId)) {
      return;
    }
    setState(() {
      _selectedWord = pairId;
      _selectedMatch = null;
    });
  }

  /// The pairing is checked on the server, which holds the answers; a miss
  /// reveals nothing and the learner may try another definition.
  Future<void> _selectMatchItem(String matchText) async {
    if (_isFinishing || _powerUpPending || _roundSolved || _checking) return;
    final wordId = _selectedWord;
    if (wordId == null || _matchState[wordId] == _PairState.wrong) return;
    final provider = context.read<GamesProvider>();
    final game = provider.matching!;
    setState(() => _checking = true);
    final result = await provider.attemptItem(
      game.sessionId,
      wordId,
      matchText,
    );
    if (!mounted) return;
    if (_isFinishing) return;
    if (result == null) {
      setState(() => _checking = false);
      AppNotifier.error('errors.submitFailed'.tr());
      return;
    }

    final correct = result.correct;
    correct
        ? SoundService.instance.playCorrect()
        : SoundService.instance.playWrong();
    final cloverFree = _pendingRescueId == null || _pendingRescueId == wordId;
    final rescued =
        result.raw['rescued'] as bool? ??
        (!correct && _luckyCloverActive && _luckyCloverRescue && cloverFree);
    // A replay can refer to a different pick than the most recent tap.
    String? confirmedText = correct
        ? result.reveal['match_text'] as String? ?? matchText
        : null;
    if (rescued) {
      // Preserve the real pick for grading. Only a confirmed definition
      // may be removed from the other column.
      _pendingRescueId = wordId;
      final resolved = result.resolved
          ? result
          : await provider.resolveItem(game.sessionId, wordId);
      if (!mounted || _isFinishing) return;
      confirmedText = resolved?.reveal['match_text'] as String?;
      if (confirmedText == null || confirmedText.trim().isEmpty) {
        setState(() => _checking = false);
        AppNotifier.error('errors.submitFailed'.tr());
        return;
      }
      if (!_rescuedIds.contains(wordId)) _rescuedIds.add(wordId);
      _rescuedPicks[wordId] = matchText;
      _pendingRescueId = null;
    }
    // The server ends a pair after three misses and sends the right match.
    final lost = !correct && !rescued && result.resolved;
    if (lost) confirmedText = result.reveal['match_text'] as String?;
    _checking = false;
    if (!correct && _luckyCloverActive && _pendingRescueId == null) {
      _fx.expire(ShopItemEntity.effectLuckyClover);
      _luckyCloverActive = false;
      _luckyCloverRescue = false;
    }

    final definition = confirmedText;
    if (definition != null && definition.trim().isNotEmpty) {
      if (correct) _correctCount++;
      setState(() {
        _matchedTexts[wordId] = definition;
        _matchedIds.add(wordId);
        _matchState[wordId] = lost ? _PairState.wrong : _PairState.correct;
        _selectedWord = null;
        _selectedMatch = null;
      });
      _finishIfAllMatched(game);
    } else {
      // Leave both columns available for a retry.
      setState(() {
        _selectedMatch = matchText;
        _matchState[wordId] = _PairState.wrong;
      });
      Future.delayed(const Duration(milliseconds: 700), () {
        if (!mounted) return;
        setState(() {
          if (_matchState[wordId] == _PairState.wrong) {
            _matchState.remove(wordId);
          }
          if (_selectedWord == wordId) {
            _selectedWord = null;
            _selectedMatch = null;
          }
        });
      });
    }
  }

  void _finishIfAllMatched(MatchingGame game) {
    if (_matchedIds.length != game.pairs.length) return;
    _roundSolved = true;
    _timer?.cancel();
    _confettiController.play();
    Future.delayed(const Duration(milliseconds: 800), _finishGame);
  }

  bool _onPowerUpUsed(String itemType, Map<String, dynamic> effects) {
    if (_isFinishing || _roundSolved) return false;
    final game = context.read<GamesProvider>().matching;
    if (game == null) return false;
    switch (itemType) {
      case ShopItemEntity.effectTimeFreeze:
        final seconds = (effects['seconds'] as num?)?.toInt() ?? 10;
        setState(() => _freezeLeft += seconds);
        break;
      case ShopItemEntity.effectExtraTime:
        final seconds = (effects['seconds'] as num?)?.toInt() ?? 20;
        setState(() {
          _timeLeft += seconds;
          _maxTime = max(_maxTime, _timeLeft);
        });
        break;
      case ShopItemEntity.effectPairSwap:
        // The server picked the pair, and has already counted it right.
        final pair = effects['pair'] as Map?;
        final wordId = pair?['word_id'] as String?;
        if (wordId == null ||
            _matchedIds.contains(wordId) ||
            !game.pairs.any((p) => p.wordId == wordId)) {
          return false;
        }
        _correctCount++;
        setState(() {
          _swappedWordId = wordId;
          _matchedTexts[wordId] = '${pair!['match_text']}';
          _matchedIds.add(wordId);
          _matchState[wordId] = _PairState.correct;
          if (_selectedWord == wordId) {
            _selectedWord = null;
            _selectedMatch = null;
          }
        });
        Future.delayed(const Duration(milliseconds: 1400), () {
          if (mounted && _swappedWordId == wordId) {
            setState(() => _swappedWordId = null);
          }
        });
        _finishIfAllMatched(game);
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

  Future<void> _abandonGame() async {
    if (_isFinishing || _powerUpPending || _checking || _roundSolved) return;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text('games.exitTitle'.tr()),
        content: Text('games.exitXpByPairs'.tr()),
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
    if (confirmed != true ||
        !mounted ||
        _isFinishing ||
        _powerUpPending ||
        _checking ||
        _roundSolved) {
      return;
    }
    _isFinishing = true;
    _timer?.cancel();
    final provider = context.read<GamesProvider>();
    final game = provider.matching;
    if (game != null) {
      await provider.completeGame(
        gameType: GameType.matching,
        sessionId: game.sessionId,
        score: _correctCount * _scoreMultiplier,
        totalQuestions: game.pairs.length,
        correctAnswers: _correctCount,
        rescuedIds: _rescuedIds,
        answers: [
          for (final pair in game.pairs)
            {
              'id': pair.wordId,
              'answer':
                  _rescuedPicks[pair.wordId] ??
                  _matchedTexts[pair.wordId] ??
                  '',
            },
        ],
      );
    }
    if (mounted) Navigator.of(context).pop();
  }

  void _finishGame() async {
    if (!mounted || _isFinishing) return;
    _isFinishing = true;
    _timer?.cancel();
    final provider = context.read<GamesProvider>();
    final game = provider.matching!;
    final total = game.pairs.length;

    final xpResult = await provider.completeGame(
      gameType: GameType.matching,
      sessionId: game.sessionId,
      score: _correctCount * _scoreMultiplier,
      totalQuestions: total,
      correctAnswers: _correctCount,
      rescuedIds: _rescuedIds,
      answers: [
        for (final pair in game.pairs)
          {
            'id': pair.wordId,
            'answer':
                _rescuedPicks[pair.wordId] ?? _matchedTexts[pair.wordId] ?? '',
          },
      ],
    );
    if (!mounted) return;
    Navigator.pushReplacement(
      context,
      MaterialPageRoute(
        builder: (_) => GameResultScreen(
          result: GameResult(
            gameType: GameType.matching,
            cefrLevel: provider.selectedLevel,
            score: _correctCount * _scoreMultiplier,
            totalQuestions: total,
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
          final game = provider.matching;
          if (provider.error != null) {
            return GameLoadState(
              message: 'games.loadFailed'.tr(),
              onRetry: () async {
                await provider.loadMatchingGame();
                if (mounted) _initGame();
              },
            );
          }
          if (game == null || game.pairs.isEmpty) {
            return GameLoadState(
              message: 'games.emptyGame'.tr(),
              onRetry: () async {
                await provider.loadMatchingGame();
                if (mounted) _initGame();
              },
            );
          }
          if (!_gameLoaded) {
            return const Scaffold(
              body: Center(child: LottieLoadingWidget.medium()),
            );
          }
          final remaining = game.pairs
              .where((p) => !_matchedIds.contains(p.wordId))
              .toList();

          return Scaffold(
            appBar: AppBar(
              backgroundColor: Theme.of(context).colorScheme.surface,
              elevation: 0,
              title: Text(
                'matchingGame.title'.tr(),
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
                      total: _maxTime,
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
                      GameProgressBar(
                        value: _matchedIds.length / game.pairs.length,
                        color: AppColors.greenSuccess,
                      ),
                      Padding(
                        padding: const EdgeInsets.symmetric(
                          horizontal: AppSpacing.md,
                          vertical: AppSpacing.sm,
                        ),
                        child: GamePowerUpTray(
                          feedback: _fx,
                          availableTypes: gamePowerUpsFor(GameType.matching),
                          gameSessionId: game.sessionId,
                          enabled:
                              !_checking &&
                              !_isFinishing &&
                              !_powerUpPending &&
                              !_roundSolved,
                          disabledTypes: {
                            if (_luckyCloverActive || remaining.length < 2)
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
                      if (_swappedWordId != null)
                        ActivePowerUpBadge(
                          itemType: ShopItemEntity.effectPairSwap,
                          label: 'games.fx.pair_swap'.tr(),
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
                      Padding(
                        padding: const EdgeInsets.all(AppSpacing.md),
                        child: Text(
                          'matchingGame.matchedProgress'.tr(
                            namedArgs: {
                              'matched': '${_matchedIds.length}',
                              'total': '${game.pairs.length}',
                            },
                          ),
                          key: _fx.progress,
                          style: Theme.of(context).textTheme.bodySmall
                              ?.copyWith(
                                color: Theme.of(
                                  context,
                                ).colorScheme.onSurfaceVariant,
                              ),
                        ),
                      ),
                      Expanded(
                        child: Padding(
                          padding: const EdgeInsets.symmetric(
                            horizontal: AppSpacing.md,
                          ),
                          child: Row(
                            children: [
                              // Words column
                              Expanded(
                                child: _ColumnList(
                                  items: remaining.map((p) => p.word).toList(),
                                  selectedItem: _selectedWord != null
                                      ? game.pairs
                                            .firstWhere(
                                              (p) => p.wordId == _selectedWord,
                                            )
                                            .word
                                      : null,
                                  pairStates: Map.fromEntries(
                                    remaining.map(
                                      (p) => MapEntry(
                                        p.word,
                                        _matchState[p.wordId],
                                      ),
                                    ),
                                  ),
                                  onTap: (word) {
                                    final p = game.pairs.firstWhere(
                                      (p) => p.word == word,
                                    );
                                    _selectWord(p.wordId);
                                  },
                                  label: 'matchingGame.wordsColumnLabel'.tr(),
                                ),
                              ),
                              const SizedBox(width: AppSpacing.sm),
                              // Matches column
                              Expanded(
                                child: _ColumnList(
                                  items: game.definitionsColumn
                                      .where(
                                        (m) => !_matchedTexts.containsValue(m),
                                      )
                                      .toList(),
                                  selectedItem: _selectedMatch,
                                  pairStates: const {},
                                  onTap: _selectMatchItem,
                                  label: game.variant == 'definition'
                                      ? 'matchingGame.definitionsLabel'.tr()
                                      : 'matchingGame.matchesLabel'.tr(),
                                ),
                              ),
                            ],
                          ),
                        ),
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

enum _PairState { correct, wrong }

class _ColumnList extends StatelessWidget {
  final List<String> items;
  final String? selectedItem;
  final Map<String, _PairState?> pairStates;
  final ValueChanged<String> onTap;
  final String label;

  const _ColumnList({
    required this.items,
    required this.selectedItem,
    required this.pairStates,
    required this.onTap,
    required this.label,
  });

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          label,
          style: Theme.of(context).textTheme.bodySmall?.copyWith(
            fontWeight: FontWeight.bold,
            color: Theme.of(context).colorScheme.onSurfaceVariant,
          ),
        ),
        const SizedBox(height: AppSpacing.sm),
        Expanded(
          child: ListView.builder(
            itemCount: items.length,
            itemBuilder: (_, i) {
              final item = items[i];
              final selected = selectedItem == item;
              final state = pairStates[item];
              Color bg = Theme.of(context).colorScheme.surfaceContainerLow;
              Color border = Theme.of(context).colorScheme.outlineVariant;
              if (selected) {
                bg = AppColors.primary.withValues(alpha: 0.1);
                border = AppColors.primary;
              }
              if (state == _PairState.correct) {
                bg = AppColors.greenSuccess.withValues(alpha: 0.15);
                border = AppColors.greenSuccess;
              }
              if (state == _PairState.wrong) {
                bg = Theme.of(context).colorScheme.error.withValues(alpha: 0.1);
                border = AppColors.errorBright;
              }
              return Padding(
                padding: const EdgeInsets.only(bottom: AppSpacing.sm),
                child: Material(
                  color: bg,
                  clipBehavior: Clip.antiAlias,
                  shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(AppRadius.md),
                    side: BorderSide(color: border, width: selected ? 2 : 1),
                  ),
                  child: InkWell(
                    onTap: () => onTap(item),
                    child: Padding(
                      padding: const EdgeInsets.all(AppSpacing.md),
                      child: Text(
                        item,
                        style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                          fontWeight: selected
                              ? FontWeight.bold
                              : FontWeight.w500,
                          color: Theme.of(context).colorScheme.onSurface,
                        ),
                      ),
                    ),
                  ),
                ),
              );
            },
          ),
        ),
      ],
    );
  }
}
