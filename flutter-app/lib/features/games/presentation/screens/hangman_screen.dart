import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'dart:async';
import 'package:confetti/confetti.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/features/games/presentation/theme/game_palette.dart';
import 'package:lexilingo_app/core/widgets/lottie_loading_widget.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/shop_item.dart';
import 'package:lexilingo_app/features/games/domain/entities/game_entities.dart';
import 'package:lexilingo_app/features/games/domain/game_powerups.dart';
import 'package:lexilingo_app/features/games/presentation/providers/games_provider.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/hangman_figure.dart';
import 'package:lexilingo_app/features/games/presentation/screens/game_result_screen.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/game_load_state.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/game_powerup_tray.dart';

/// Classic Hangman game screen.
///
/// On-screen A-Z keyboard, progressive figure drawing, 3 hint levels,
/// win/lose animations.
class HangmanScreen extends StatefulWidget {
  const HangmanScreen({super.key});

  @override
  State<HangmanScreen> createState() => _HangmanScreenState();
}

class _HangmanScreenState extends State<HangmanScreen>
    with TickerProviderStateMixin {
  late ConfettiController _confettiController;

  int _wrongGuesses = 0;
  final Set<String> _guessedLetters = {};
  bool _gameLoaded = false;
  bool _gameOver = false;
  bool _gameWon = false;
  bool _hint1Used = false;
  bool _hint2Used = false;
  bool _hint3Used = false;
  String? _revealedHint;
  String? _translationReveal;
  bool _isFinishing = false;
  bool _powerUpPending = false;
  bool _shieldActive = false;
  bool _usedSkipToken = false;
  int _extraLives = 0;

  @override
  void initState() {
    super.initState();
    _confettiController = ConfettiController(
      duration: const Duration(seconds: 3),
    );
    WidgetsBinding.instance.addPostFrameCallback((_) {
      context.read<GamesProvider>().loadHangman().then((_) {
        if (mounted) {
          final game = context.read<GamesProvider>().hangman;
          if (game != null) {
            setState(() {
              _gameLoaded = true;
            });
          }
        }
      });
    });
  }

  @override
  void dispose() {
    _confettiController.dispose();
    super.dispose();
  }

  List<String> _wordLetters(HangmanGame game) =>
      game.word.toUpperCase().split('');

  List<String> _unguessedLetters(HangmanGame game) => _wordLetters(game)
      .where((letter) => letter != ' ' && !_guessedLetters.contains(letter))
      .toList();

  int _effectiveMaxLives(HangmanGame game) => game.maxLives + _extraLives;

  bool _isWordGuessed(HangmanGame game) => _unguessedLetters(game).isEmpty;

  void _guessLetter(String letter, HangmanGame game) {
    if (_gameOver ||
        _isFinishing ||
        _powerUpPending ||
        _guessedLetters.contains(letter)) {
      return;
    }
    final word = _wordLetters(game);
    setState(() {
      _guessedLetters.add(letter);
      if (!word.contains(letter)) {
        if (_shieldActive) {
          _shieldActive = false;
        } else {
          _wrongGuesses++;
        }
      }
    });
    if (_wrongGuesses >= _effectiveMaxLives(game)) {
      setState(() {
        _gameOver = true;
        _gameWon = false;
      });
      _finishGame(game);
    } else if (_isWordGuessed(game)) {
      setState(() {
        _gameOver = true;
        _gameWon = true;
      });
      _confettiController.play();
      _finishGame(game);
    }
  }

  void _onPowerUpUsed(
    String itemType,
    Map<String, dynamic> effects,
    HangmanGame game,
  ) {
    if (_gameOver || _isFinishing) return;
    switch (itemType) {
      case ShopItemEntity.effectRevealHint:
        final unguessed = _unguessedLetters(game);
        if (unguessed.isEmpty) return;
        unguessed.shuffle();
        setState(() => _guessedLetters.add(unguessed.first));
        if (_isWordGuessed(game)) {
          setState(() {
            _gameOver = true;
            _gameWon = true;
          });
          _confettiController.play();
          _finishGame(game);
        }
        break;
      case ShopItemEntity.effectTranslateHint:
        setState(() => _translationReveal = game.vietnameseTranslation);
        break;
      case ShopItemEntity.effectMistakeShield:
        setState(() => _shieldActive = true);
        break;
      case ShopItemEntity.effectExtraHeart:
        final lives = (effects['lives'] as num?)?.toInt() ?? 1;
        setState(() => _extraLives += lives);
        break;
      case ShopItemEntity.effectSkipToken:
        setState(() {
          _gameOver = true;
          _usedSkipToken = true;
          _guessedLetters.addAll(_wordLetters(game));
        });
        _finishGame(game);
        break;
    }
  }

  void _useHint1(HangmanGame game) {
    if (_gameOver || _isFinishing || _powerUpPending || _hint1Used) return;
    setState(() {
      _hint1Used = true;
      _revealedHint = game.hints.hint1Free;
    });
  }

  void _useHint2(HangmanGame game) {
    if (_gameOver || _isFinishing || _powerUpPending || _hint2Used) return;
    setState(() {
      _hint2Used = true;
      _revealedHint = game.hints.hint2Definition;
    });
  }

  void _useHint3(HangmanGame game) {
    if (_gameOver || _isFinishing || _powerUpPending || _hint3Used) return;
    final unguessed = _unguessedLetters(game);
    if (unguessed.isEmpty) return;
    unguessed.shuffle();
    setState(() {
      _hint3Used = true;
      _guessedLetters.add(unguessed.first);
    });
    if (_isWordGuessed(game)) {
      setState(() {
        _gameOver = true;
        _gameWon = true;
      });
      _confettiController.play();
      _finishGame(game);
    }
  }

  Future<void> _abandonGame() async {
    if (_isFinishing || _powerUpPending) return;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text('games.exitTitle'.tr()),
        content: Text('games.exitNoXpForWord'.tr()),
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
    final provider = context.read<GamesProvider>();
    final game = provider.hangman;
    if (game != null) {
      await provider.completeGame(
        gameType: GameType.hangman,
        sessionId: game.sessionId,
        score: 0,
        totalQuestions: 1,
        correctAnswers: 0,
        answers: [
          {'id': game.wordId, 'answer': ''},
        ],
      );
    }
    if (mounted) Navigator.of(context).pop();
  }

  Future<void> _finishGame(HangmanGame game) async {
    if (_isFinishing) return;
    _isFinishing = true;
    await Future.delayed(const Duration(milliseconds: 900));
    if (!mounted) return;
    final provider = context.read<GamesProvider>();
    final correctAnswers = _gameWon ? 1 : 0;
    final xpResult = await provider.completeGame(
      gameType: GameType.hangman,
      sessionId: game.sessionId,
      score: correctAnswers,
      totalQuestions: 1,
      correctAnswers: correctAnswers,
      answers: [
        {'id': game.wordId, 'answer': _gameWon ? game.word : ''},
      ],
      hintsUsed: (_hint2Used ? 1 : 0) + (_hint3Used ? 1 : 0),
      rescuedIds: [if (_usedSkipToken) game.wordId],
    );
    if (!mounted) return;
    Navigator.pushReplacement(
      context,
      MaterialPageRoute(
        builder: (_) => GameResultScreen(
          result: GameResult(
            gameType: GameType.hangman,
            cefrLevel: provider.selectedLevel,
            score: correctAnswers,
            totalQuestions: 1,
            correctAnswers: correctAnswers,
            xpEarned: xpResult?.xpAwarded ?? 0,
            durationSeconds: provider.lastGameResult?.durationSeconds ?? 0,
            xpResult: xpResult,
          ),
          xpResult: xpResult,
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return PopScope(
      canPop: false,
      onPopInvokedWithResult: (didPop, _) {
        if (!didPop) _abandonGame();
      },
      child: Stack(
        alignment: Alignment.topCenter,
        children: [
          Consumer<GamesProvider>(
            builder: (context, provider, _) {
              if (provider.isLoading) {
                return const Scaffold(
                  body: Center(child: LottieLoadingWidget.medium()),
                );
              }
              final game = provider.hangman;
              if (provider.error != null) {
                return GameLoadState(
                  message: 'games.loadFailed'.tr(),
                  onRetry: () async {
                    await provider.loadHangman();
                    if (!mounted) return;
                    final loaded = provider.hangman;
                    if (loaded != null) {
                      setState(() {
                        _gameLoaded = true;
                      });
                    }
                  },
                );
              }
              if (game == null || game.word.isEmpty) {
                return GameLoadState(
                  message: 'games.emptyGame'.tr(),
                  onRetry: () async {
                    await provider.loadHangman();
                    if (!mounted) return;
                    final loaded = provider.hangman;
                    if (loaded != null) {
                      setState(() {
                        _gameLoaded = true;
                      });
                    }
                  },
                );
              }
              if (!_gameLoaded) {
                return const Scaffold(
                  body: Center(child: LottieLoadingWidget.medium()),
                );
              }
              final word = _wordLetters(game);

              return Scaffold(
                appBar: AppBar(
                  backgroundColor: Theme.of(context).colorScheme.surface,
                  elevation: 0,
                  title: Text(
                    'hangman.title'.tr(),
                    style: TextStyle(
                      color: Theme.of(context).colorScheme.onSurface,
                    ),
                  ),
                  actions: [
                    Padding(
                      padding: const EdgeInsets.only(right: AppSpacing.md),
                      child: Row(
                        children: List.generate(
                          _effectiveMaxLives(game),
                          (i) => Icon(
                            Icons.favorite,
                            color: i < _effectiveMaxLives(game) - _wrongGuesses
                                ? AppColors.errorBright
                                : AppColors.grey300,
                            size: 18,
                          ),
                        ),
                      ),
                    ),
                  ],
                ),
                body: ContentWidth(
                  maxWidth: ContentWidth.reading,
                  child: Column(
                    children: [
                      Padding(
                        padding: const EdgeInsets.symmetric(
                          horizontal: AppSpacing.lg,
                          vertical: AppSpacing.sm,
                        ),
                        child: GamePowerUpTray(
                          availableTypes: gamePowerUpsFor(GameType.hangman),
                          gameSessionId: game.sessionId,
                          enabled:
                              !_gameOver && !_isFinishing && !_powerUpPending,
                          disabledTypes: {
                            if (_unguessedLetters(game).isEmpty)
                              ShopItemEntity.effectRevealHint,
                            if (_translationReveal != null ||
                                (game.vietnameseTranslation?.trim().isEmpty ??
                                    true))
                              ShopItemEntity.effectTranslateHint,
                            if (_shieldActive)
                              ShopItemEntity.effectMistakeShield,
                          },
                          onUsePendingChanged: (pending) {
                            if (mounted) {
                              setState(() => _powerUpPending = pending);
                            }
                          },
                          onUse: (type, effects) =>
                              _onPowerUpUsed(type, effects, game),
                        ),
                      ),
                      if (_shieldActive)
                        Padding(
                          padding: EdgeInsets.only(bottom: AppSpacing.sm),
                          child: ActivePowerUpBadge(
                            itemType: ShopItemEntity.effectMistakeShield,
                            label: 'games.shieldActive'.tr(),
                          ),
                        ),
                      if (_translationReveal != null)
                        Padding(
                          padding: const EdgeInsets.symmetric(
                            horizontal: AppSpacing.lg,
                          ),
                          child: Container(
                            padding: const EdgeInsets.all(AppSpacing.sm),
                            margin: const EdgeInsets.only(
                              bottom: AppSpacing.sm,
                            ),
                            decoration: BoxDecoration(
                              color: AppColors.purple.withValues(alpha: 0.12),
                              borderRadius: BorderRadius.circular(AppRadius.sm),
                              border: Border.all(
                                color: AppColors.purple.withValues(alpha: 0.4),
                              ),
                            ),
                            child: Row(
                              mainAxisAlignment: MainAxisAlignment.center,
                              children: [
                                const Icon(
                                  Icons.translate_rounded,
                                  size: 14,
                                  color: AppColors.purple,
                                ),
                                const SizedBox(width: AppSpacing.sm),
                                Flexible(
                                  child: Text(
                                    _translationReveal!,
                                    style: Theme.of(
                                      context,
                                    ).textTheme.bodySmall?.copyWith(),
                                    textAlign: TextAlign.center,
                                  ),
                                ),
                              ],
                            ),
                          ),
                        ),
                      // Category chip
                      Padding(
                        padding: const EdgeInsets.symmetric(
                          horizontal: AppSpacing.lg,
                          vertical: AppSpacing.sm,
                        ),
                        child: Row(
                          children: [
                            Chip(
                              label: Text(
                                game.category.isEmpty
                                    ? 'hangman.defaultCategory'.tr()
                                    : game.category,
                                style: Theme.of(context).textTheme.bodySmall
                                    ?.copyWith(color: AppColors.primary),
                              ),
                              backgroundColor: AppColors.primary.withValues(
                                alpha: 0.1,
                              ),
                              side: const BorderSide(color: AppColors.primary),
                            ),
                            const Spacer(),
                            Text(
                              'hangman.livesLeftLabel'.tr(
                                namedArgs: {
                                  'lives':
                                      '${_effectiveMaxLives(game) - _wrongGuesses}',
                                },
                              ),
                              style: Theme.of(context).textTheme.bodySmall
                                  ?.copyWith(
                                    color: Theme.of(
                                      context,
                                    ).colorScheme.onSurfaceVariant,
                                  ),
                            ),
                          ],
                        ),
                      ),
                      // Hangman figure
                      HangmanFigure(wrongGuesses: _wrongGuesses),
                      const SizedBox(height: AppSpacing.sm),
                      // Hint reveal
                      if (_revealedHint != null)
                        Padding(
                          padding: const EdgeInsets.symmetric(
                            horizontal: AppSpacing.lg,
                          ),
                          child: Container(
                            padding: const EdgeInsets.all(AppSpacing.sm),
                            decoration: BoxDecoration(
                              color: AppColors.accentYellow.withValues(
                                alpha: 0.2,
                              ),
                              borderRadius: BorderRadius.circular(AppRadius.sm),
                              border: Border.all(color: AppColors.accentYellow),
                            ),
                            child: Row(
                              mainAxisAlignment: MainAxisAlignment.center,
                              children: [
                                const Icon(
                                  Icons.lightbulb_outline_rounded,
                                  size: 14,
                                  color: AppColors.accentYellow,
                                ),
                                const SizedBox(width: AppSpacing.sm),
                                Flexible(
                                  child: Text(
                                    _revealedHint!,
                                    style: Theme.of(
                                      context,
                                    ).textTheme.bodySmall?.copyWith(),
                                    textAlign: TextAlign.center,
                                  ),
                                ),
                              ],
                            ),
                          ),
                        ),
                      // Word blanks
                      Padding(
                        padding: const EdgeInsets.symmetric(
                          vertical: AppSpacing.md,
                        ),
                        child: Wrap(
                          alignment: WrapAlignment.center,
                          spacing: 4,
                          children: word.map((letter) {
                            if (letter == ' ') {
                              return const SizedBox(width: AppSpacing.lg);
                            }
                            final revealed = _guessedLetters.contains(letter);
                            return Container(
                              width: 30,
                              height: 38,
                              margin: const EdgeInsets.only(
                                bottom: AppSpacing.xs,
                              ),
                              decoration: BoxDecoration(
                                border: Border(
                                  bottom: BorderSide(
                                    color: revealed
                                        ? AppColors.primary
                                        : Theme.of(
                                            context,
                                          ).colorScheme.outlineVariant,
                                    width: 2,
                                  ),
                                ),
                              ),
                              alignment: Alignment.center,
                              child: revealed
                                  ? Text(
                                      letter,
                                      style: Theme.of(context)
                                          .textTheme
                                          .titleLarge
                                          ?.copyWith(
                                            fontWeight: FontWeight.bold,
                                            color: Theme.of(
                                              context,
                                            ).colorScheme.onSurface,
                                          ),
                                    )
                                  : null,
                            );
                          }).toList(),
                        ),
                      ),
                      // Lose reveal
                      if (_gameOver && !_gameWon)
                        Padding(
                          padding: const EdgeInsets.symmetric(horizontal: 20),
                          child: Text(
                            _usedSkipToken
                                ? 'wordScramble.skippedTitle'.tr()
                                : 'hangman.wordRevealLabel'.tr(
                                    namedArgs: {'word': game.word},
                                  ),
                            style: Theme.of(context).textTheme.bodyLarge
                                ?.copyWith(
                                  color: _usedSkipToken
                                      ? Theme.of(
                                          context,
                                        ).colorScheme.onSurfaceVariant
                                      : AppColors.errorBright,
                                  fontWeight: FontWeight.bold,
                                ),
                            textAlign: TextAlign.center,
                          ),
                        ),
                      // Hint buttons
                      Padding(
                        padding: const EdgeInsets.symmetric(
                          horizontal: AppSpacing.lg,
                          vertical: AppSpacing.sm,
                        ),
                        child: Row(
                          mainAxisAlignment: MainAxisAlignment.center,
                          children: [
                            _HintButton(
                              label: 'hangman.hint1Label'.tr(),
                              detail: 'hangman.hintFreeLabel'.tr(),
                              used: _hint1Used,
                              disabled:
                                  _gameOver || _isFinishing || _powerUpPending,
                              onTap: () => _useHint1(game),
                              color: AppColors.greenSuccess,
                            ),
                            const SizedBox(width: AppSpacing.sm),
                            _HintButton(
                              label: 'hangman.hint2Label'.tr(),
                              detail: '-${game.hints.hint2XpCost}XP',
                              used: _hint2Used,
                              disabled:
                                  _gameOver || _isFinishing || _powerUpPending,
                              onTap: () => _useHint2(game),
                              color: AppColors.orange,
                            ),
                            const SizedBox(width: AppSpacing.sm),
                            _HintButton(
                              label: 'hangman.hint3Label'.tr(),
                              detail: '-${game.hints.hint3XpCost}XP',
                              used: _hint3Used,
                              disabled:
                                  _gameOver || _isFinishing || _powerUpPending,
                              onTap: () => _useHint3(game),
                              color: AppColors.purple,
                            ),
                          ],
                        ),
                      ),
                      // Keyboard
                      Expanded(
                        child: Padding(
                          padding: const EdgeInsets.symmetric(
                            horizontal: AppSpacing.sm,
                          ),
                          child: _Keyboard(
                            guessedLetters: _guessedLetters,
                            wordLetters: word.toSet(),
                            gameOver:
                                _gameOver || _isFinishing || _powerUpPending,
                            onTap: (l) => _guessLetter(l, game),
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
              );
            },
          ),
          ConfettiWidget(
            confettiController: _confettiController,
            blastDirectionality: BlastDirectionality.explosive,
            numberOfParticles: 25,
            gravity: 0.3,
            colors: const [
              AppColors.primary,
              AppColors.accentYellow,
              AppColors.greenSuccess,
              GamePalette.confettiPink,
            ],
          ),
        ],
      ),
    );
  }
}

class _HintButton extends StatelessWidget {
  final String label;
  final String detail;
  final bool used;
  final bool disabled;
  final VoidCallback onTap;
  final Color color;

  const _HintButton({
    required this.label,
    required this.detail,
    required this.used,
    required this.disabled,
    required this.onTap,
    required this.color,
  });

  @override
  Widget build(BuildContext context) {
    final active = !used && !disabled;
    return GestureDetector(
      onTap: active ? onTap : null,
      child: Container(
        padding: const EdgeInsets.symmetric(
          horizontal: AppSpacing.sm,
          vertical: AppSpacing.sm,
        ),
        decoration: BoxDecoration(
          color: active
              ? color.withValues(alpha: 0.1)
              : Theme.of(context).colorScheme.surfaceContainerHighest,
          borderRadius: BorderRadius.circular(AppRadius.sm),
          border: Border.all(
            color: active
                ? color
                : Theme.of(context).colorScheme.outlineVariant,
            width: 1.5,
          ),
        ),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(
              label,
              style: Theme.of(context).textTheme.bodySmall?.copyWith(
                fontWeight: FontWeight.bold,
                color: active
                    ? color
                    : Theme.of(context).colorScheme.onSurfaceVariant,
              ),
            ),
            Text(
              used ? 'hangman.hintUsedLabel'.tr() : detail,
              style: Theme.of(context).textTheme.labelSmall?.copyWith(
                color: active
                    ? color.withValues(alpha: 0.7)
                    : Theme.of(context).colorScheme.onSurfaceVariant,
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _Keyboard extends StatelessWidget {
  final Set<String> guessedLetters;
  final Set<String> wordLetters;
  final bool gameOver;
  final ValueChanged<String> onTap;

  const _Keyboard({
    required this.guessedLetters,
    required this.wordLetters,
    required this.gameOver,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    const rows = [
      ['Q', 'W', 'E', 'R', 'T', 'Y', 'U', 'I', 'O', 'P'],
      ['A', 'S', 'D', 'F', 'G', 'H', 'J', 'K', 'L'],
      ['Z', 'X', 'C', 'V', 'B', 'N', 'M'],
    ];
    return Column(
      mainAxisAlignment: MainAxisAlignment.center,
      children: rows.map((row) {
        return Row(
          mainAxisAlignment: MainAxisAlignment.center,
          children: row.map((letter) {
            final guessed = guessedLetters.contains(letter);
            final correct = guessed && wordLetters.contains(letter);
            final wrong = guessed && !wordLetters.contains(letter);
            Color bg = Theme.of(context).colorScheme.surface;
            Color text = Theme.of(context).colorScheme.onSurface;
            Color border = Theme.of(context).colorScheme.outlineVariant;
            if (correct) {
              bg = AppColors.greenSuccess;
              text = AppColors.textInverted;
              border = AppColors.greenSuccess;
            } else if (wrong) {
              bg = Theme.of(context).colorScheme.surfaceContainerHighest;
              text = Theme.of(context).colorScheme.onSurfaceVariant;
              border = Theme.of(context).colorScheme.outlineVariant;
            }
            return GestureDetector(
              onTap: (!guessed && !gameOver) ? () => onTap(letter) : null,
              child: Container(
                width: 32,
                height: 36,
                margin: const EdgeInsets.all(2),
                decoration: BoxDecoration(
                  color: bg,
                  borderRadius: BorderRadius.circular(AppRadius.sm),
                  border: Border.all(color: border),
                ),
                alignment: Alignment.center,
                child: Text(
                  letter,
                  style: Theme.of(context).textTheme.bodySmall?.copyWith(
                    fontWeight: FontWeight.bold,
                    color: text,
                  ),
                ),
              ),
            );
          }).toList(),
        );
      }).toList(),
    );
  }
}
