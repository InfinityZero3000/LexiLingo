import 'package:lexilingo_app/core/ui/app_notifier.dart';
import 'package:lexilingo_app/core/services/sound_service.dart';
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
import 'package:lexilingo_app/features/games/presentation/widgets/game_progress_bar.dart';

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

  /// Slot index → letter, as the server reveals them.
  final Map<int, String> _known = {};
  int? _serverLives;
  String? _revealedWord;
  bool _checking = false;
  bool _resolving = false;
  bool _shieldJustProtected = false;

  bool get _inputLocked =>
      _gameOver || _isFinishing || _powerUpPending || _resolving || _checking;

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

  /// What is on the board: known letters, blanks (''), spaces and hyphens.
  List<String> _slots(HangmanGame game) => [
    for (final (i, c) in game.shape.split('').indexed)
      c == '_' ? (_known[i] ?? '') : c,
  ];

  bool _allKnown(HangmanGame game) => !_slots(game).contains('');

  int _effectiveMaxLives(HangmanGame game) =>
      _serverLives ?? game.maxLives + _extraLives;

  /// Apply the server's view of the round: letters found, misses, lives and,
  /// once it is over, the word.
  void _applyView(Map<String, dynamic> view, HangmanGame game) {
    final positions = (view['positions'] as Map?) ?? const {};
    setState(() {
      for (final entry in positions.entries) {
        final letter = '${entry.key}'.toUpperCase();
        _guessedLetters.add(letter);
        for (final i in (entry.value as List? ?? const [])) {
          _known[(i as num).toInt()] = letter;
        }
      }
      if (view['misses'] is num) {
        _wrongGuesses = (view['misses'] as num).toInt();
      }
      if (view['lives'] is num) _serverLives = (view['lives'] as num).toInt();
    });
    if (view['resolved'] == true) {
      final reveal = (view['reveal'] as Map?) ?? const {};
      _endRound(
        game,
        won: view['correct'] == true,
        word: reveal['word'] as String?,
      );
    }
  }

  void _endRound(HangmanGame game, {required bool won, String? word}) {
    if (_gameOver) return;
    setState(() {
      _gameOver = true;
      _gameWon = won;
      _revealedWord = word;
    });
    if (won) _confettiController.play();
    _finishGame(game);
  }

  /// Each letter is checked on the server, which keeps the word, the misses
  /// and the lives.
  Future<void> _guessLetter(String letter, HangmanGame game) async {
    if (_inputLocked || _guessedLetters.contains(letter)) return;
    setState(() {
      _checking = true;
      _shieldJustProtected = false;
    });
    final result = await context.read<GamesProvider>().attemptItem(
      game.sessionId,
      game.wordId,
      letter,
    );
    if (!mounted) return;
    setState(() => _checking = false);
    if (result == null) {
      AppNotifier.error('errors.submitFailed'.tr());
      return;
    }
    final protected = result.raw.containsKey('shield_used')
        ? result.shieldUsed
        : _shieldActive && result.raw['hit'] != true;
    if (protected) _fx.expire(ShopItemEntity.effectMistakeShield);
    if (result.raw['hit'] == true) {
      SoundService.instance.playCorrect();
    } else {
      SoundService.instance.playWrong();
    }
    setState(() {
      _guessedLetters.add(letter);
      _shieldJustProtected = protected;
      _shieldActive =
          result.raw['shield_active'] as bool? ?? (_shieldActive && !protected);
    });
    _applyView(result.raw, game);
  }

  Future<bool> _onPowerUpUsed(
    String itemType,
    Map<String, dynamic> effects,
    HangmanGame game,
  ) async {
    if (_gameOver || _isFinishing || _resolving) return false;
    switch (itemType) {
      case ShopItemEntity.effectRevealHint:
        final view = effects['hangman'] as Map<String, dynamic>?;
        if (view == null) return false;
        _applyView(view, game);
        break;
      case ShopItemEntity.effectTranslateHint:
        final translation =
            effects['translation'] as String? ?? game.vietnameseTranslation;
        if (translation == null || translation.trim().isEmpty) return false;
        setState(() => _translationReveal = translation);
        break;
      case ShopItemEntity.effectMistakeShield:
        setState(() => _shieldActive = true);
        break;
      case ShopItemEntity.effectExtraHeart:
        final lives = (effects['lives'] as num?)?.toInt() ?? 1;
        setState(() {
          _extraLives += lives;
          if (_serverLives != null) _serverLives = _serverLives! + lives;
        });
        break;
      case ShopItemEntity.effectSkipToken:
        setState(() {
          _resolving = true;
          _usedSkipToken = true;
        });
        final result =
            GameAttempt.fromSkip(effects) ??
            await context.read<GamesProvider>().resolveItem(
              game.sessionId,
              game.wordId,
            );
        if (!mounted) return false;
        _resolving = false;
        _endRound(game, won: false, word: result?.reveal['word'] as String?);
        return result != null;
      default:
        return false;
    }
    return true;
  }

  void _useHint1(HangmanGame game) {
    if (_inputLocked || _hint1Used) return;
    setState(() {
      _hint1Used = true;
      _revealedHint = game.hints.hint1Free;
    });
  }

  /// Hints 2 and 3 come from the server, which also charges their XP cost.
  Future<void> _useHint2(HangmanGame game) async {
    if (_inputLocked || _hint2Used) return;
    setState(() => _checking = true);
    try {
      final reply = await context.read<GamesProvider>().hangmanHint(
        game.sessionId,
        game.wordId,
        2,
      );
      if (!mounted || reply == null) return;
      setState(() {
        _hint2Used = true;
        _revealedHint = reply['definition'] as String? ?? '';
      });
    } finally {
      if (mounted) setState(() => _checking = false);
    }
  }

  Future<void> _useHint3(HangmanGame game) async {
    if (_inputLocked || _hint3Used || _allKnown(game)) {
      return;
    }
    setState(() => _checking = true);
    try {
      final reply = await context.read<GamesProvider>().hangmanHint(
        game.sessionId,
        game.wordId,
        3,
      );
      if (!mounted || reply == null) return;
      setState(() => _hint3Used = true);
      _applyView(reply, game);
    } finally {
      if (mounted) setState(() => _checking = false);
    }
  }

  Future<void> _abandonGame() async {
    if (_isFinishing || _powerUpPending || _resolving) return;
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
    if (confirmed != true ||
        !mounted ||
        _isFinishing ||
        _powerUpPending ||
        _resolving) {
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
        {'id': game.wordId, 'answer': _gameWon ? (_revealedWord ?? '') : ''},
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

  final _fx = PowerUpEffects();

  @override
  Widget build(BuildContext context) => _fx.wrap(_buildGame(context));

  Widget _buildGame(BuildContext context) {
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
              if (game == null || game.shape.isEmpty) {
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
              final word = _slots(game);
              final letters = '_'.allMatches(game.shape).length;
              final missing = word.where((letter) => letter.isEmpty).length;
              final maxLives = _effectiveMaxLives(game);
              final remaining = (maxLives - _wrongGuesses).clamp(0, maxLives);
              final figureMisses = maxLives <= 6 || _wrongGuesses == 0
                  ? _wrongGuesses
                  : _wrongGuesses >= maxLives
                  ? 6
                  : ((_wrongGuesses / maxLives) * 6).ceil().clamp(1, 5);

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
                      child: KeyedSubtree(
                        key: _fx.lives,
                        child: maxLives > 6
                            ? GameTagPill(
                                label: '$remaining/$maxLives',
                                icon: Icons.favorite_rounded,
                                color: AppColors.errorBright,
                              )
                            : Row(
                                children: List.generate(
                                  maxLives,
                                  (i) => Icon(
                                    Icons.favorite_rounded,
                                    color: i < remaining
                                        ? AppColors.errorBright
                                        : Theme.of(
                                            context,
                                          ).colorScheme.outlineVariant,
                                    size: 18,
                                  ),
                                ),
                              ),
                      ),
                    ),
                  ],
                ),
                body: ContentWidth(
                  maxWidth: ContentWidth.reading,
                  child: SingleChildScrollView(
                    child: Column(
                      children: [
                        Padding(
                          padding: const EdgeInsets.symmetric(
                            horizontal: AppSpacing.lg,
                            vertical: AppSpacing.sm,
                          ),
                          child: GamePowerUpTray(
                            feedback: _fx,
                            availableTypes: gamePowerUpsFor(GameType.hangman),
                            gameSessionId: game.sessionId,
                            gameItemId: game.wordId,
                            enabled: !_inputLocked,
                            disabledTypes: {
                              if (_allKnown(game))
                                ShopItemEntity.effectRevealHint,
                              // The translation comes from the server when used.
                              if (_translationReveal != null)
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
                        if (_shieldJustProtected)
                          FittedBox(
                            fit: BoxFit.scaleDown,
                            child: ActivePowerUpBadge(
                              itemType: ShopItemEntity.effectMistakeShield,
                              label: 'games.shieldUsed'.tr(),
                            ),
                          ),
                        if (_shieldActive)
                          Padding(
                            padding: EdgeInsets.only(bottom: AppSpacing.sm),
                            child: ActivePowerUpBadge(
                              key: _fx.protection,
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
                                borderRadius: BorderRadius.circular(
                                  AppRadius.sm,
                                ),
                                border: Border.all(
                                  color: AppColors.purple.withValues(
                                    alpha: 0.4,
                                  ),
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
                                      key: _fx.translation,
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
                              GameTagPill(
                                label: game.category.isEmpty
                                    ? 'hangman.defaultCategory'.tr()
                                    : game.category,
                              ),
                              const Spacer(),
                              Text(
                                'hangman.livesLeftLabel'.tr(
                                  namedArgs: {'lives': '$remaining'},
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
                        HangmanFigure(wrongGuesses: figureMisses),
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
                                borderRadius: BorderRadius.circular(
                                  AppRadius.sm,
                                ),
                                border: Border.all(
                                  color: AppColors.accentYellow,
                                ),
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
                        if (letters > 0)
                          GameProgressBar(
                            value: (letters - missing) / letters,
                            height: 8,
                          ),
                        // Word blanks
                        Padding(
                          key: _fx.answer,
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
                              final revealed = letter.isNotEmpty;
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
                                      namedArgs: {'word': _revealedWord ?? ''},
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
                                disabled: _inputLocked,
                                onTap: () => _useHint1(game),
                                color: AppColors.greenSuccess,
                              ),
                              const SizedBox(width: AppSpacing.sm),
                              _HintButton(
                                label: 'hangman.hint2Label'.tr(),
                                detail: '-${game.hints.hint2XpCost}XP',
                                used: _hint2Used,
                                disabled: _inputLocked,
                                onTap: () => _useHint2(game),
                                color: AppColors.orange,
                              ),
                              const SizedBox(width: AppSpacing.sm),
                              _HintButton(
                                label: 'hangman.hint3Label'.tr(),
                                detail: '-${game.hints.hint3XpCost}XP',
                                used: _hint3Used,
                                disabled: _inputLocked,
                                onTap: () => _useHint3(game),
                                color: AppColors.purple,
                              ),
                            ],
                          ),
                        ),
                        Padding(
                          padding: const EdgeInsets.all(AppSpacing.sm),
                          child: _Keyboard(
                            guessedLetters: _guessedLetters,
                            wordLetters: _known.values.toSet(),
                            gameOver: _inputLocked,
                            onTap: (l) => _guessLetter(l, game),
                          ),
                        ),
                      ],
                    ),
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
            Color bg = Theme.of(context).colorScheme.surfaceContainerLow;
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
            return Flexible(
              child: Padding(
                padding: const EdgeInsets.all(2),
                child: Material(
                  color: bg,
                  clipBehavior: Clip.antiAlias,
                  shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(AppRadius.sm),
                    side: BorderSide(color: border),
                  ),
                  child: InkWell(
                    onTap: guessed || gameOver ? null : () => onTap(letter),
                    child: SizedBox(
                      width: 40,
                      height: 42,
                      child: Center(
                        child: Text(
                          letter,
                          style: Theme.of(context).textTheme.bodyMedium
                              ?.copyWith(
                                fontWeight: FontWeight.bold,
                                color: text,
                              ),
                        ),
                      ),
                    ),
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
