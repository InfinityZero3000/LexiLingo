import 'package:lexilingo_app/core/ui/app_notifier.dart';
import 'package:lexilingo_app/core/services/sound_service.dart';
import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'dart:async';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/features/games/presentation/theme/game_palette.dart';
import 'package:lexilingo_app/core/widgets/lottie_loading_widget.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/shop_item.dart';
import 'package:lexilingo_app/features/games/data/services/game_pronunciation_service.dart';
import 'package:lexilingo_app/features/games/domain/entities/game_entities.dart';
import 'package:lexilingo_app/features/games/domain/game_powerups.dart';
import 'package:lexilingo_app/features/games/presentation/providers/games_provider.dart';
import 'package:lexilingo_app/features/games/presentation/screens/game_result_screen.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/game_load_state.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/game_powerup_tray.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/game_progress_bar.dart';

/// Spelling Bee game screen.
///
/// Player listens to TTS audio and types the word they heard.
/// Tracks replays and gives IPA + definition after each answer.
class SpellingBeeScreen extends StatefulWidget {
  const SpellingBeeScreen({super.key});

  @override
  State<SpellingBeeScreen> createState() => _SpellingBeeScreenState();
}

class _SpellingBeeScreenState extends State<SpellingBeeScreen> {
  final TextEditingController _inputController = TextEditingController();
  late GamePronunciationService _pronunciationService;

  int _wordIndex = 0;
  int _playsLeft = 3;
  int _correctCount = 0;
  bool _gameLoaded = false;
  bool _answered = false;
  bool _isCorrect = false;
  bool _isFinishing = false;
  bool _powerUpPending = false;
  bool _shieldActive = false;

  /// wordId → the spelling, once the server has resolved the word.
  final Map<String, String> _revealedWord = {};
  bool _checking = false;
  bool _shieldUsedOnWord = false;
  String? _audioErrorMessage;
  String? _translationReveal;
  int _scoreMultiplier = 1;
  final Map<String, String> _submittedAnswers = {};
  final List<String> _rescuedIds = [];

  @override
  void initState() {
    super.initState();
    _pronunciationService = sl<GamePronunciationService>();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      context.read<GamesProvider>().loadSpellingBee().then((_) {
        if (mounted) _initWord();
      });
    });
  }

  @override
  void dispose() {
    _pronunciationService.dispose();
    _inputController.dispose();
    super.dispose();
  }

  void _initWord() {
    _fx.reset();
    final game = context.read<GamesProvider>().spellingBee;
    if (game == null) return;
    setState(() {
      _gameLoaded = true;
      _playsLeft = game.words[_wordIndex].maxReplays;
      _answered = false;
      _isCorrect = false;
      _shieldUsedOnWord = false;
      _audioErrorMessage = null;
      _translationReveal = null;
      _inputController.clear();
    });
  }

  bool _onPowerUpUsed(String itemType, Map<String, dynamic> effects) {
    if (_answered || _isFinishing) return false;
    final game = context.read<GamesProvider>().spellingBee;
    if (game == null) return false;
    final word = game.words[_wordIndex];
    switch (itemType) {
      case ShopItemEntity.effectMistakeShield:
        setState(() => _shieldActive = true);
        break;
      case ShopItemEntity.effectTranslateHint:
        final translation =
            effects['translation'] as String? ?? word.vietnameseTranslation;
        if (translation == null || translation.trim().isEmpty) return false;
        setState(() => _translationReveal = translation);
        break;
      case ShopItemEntity.effectSkipToken:
        _submittedAnswers[word.wordId] = '';
        _rescuedIds.add(word.wordId);
        setState(() => _answered = true);
        final skipped = GameAttempt.fromSkip(effects);
        if (skipped != null) {
          _revealedWord[word.wordId] = skipped.reveal['word'] as String? ?? '';
        } else {
          unawaited(_resolveOnServer(game.sessionId, word.wordId));
        }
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

  Future<void> _playAudio() async {
    if (_isFinishing ||
        _powerUpPending ||
        _playsLeft <= 0 ||
        _pronunciationService.isPlaying) {
      return;
    }
    final game = context.read<GamesProvider>().spellingBee;
    if (game == null) return;
    final word = game.words[_wordIndex];

    final newPlaysLeft = await _pronunciationService.play(
      text: word.word,
      playsLeft: _playsLeft,
      audioUrl: word.audioUrl,
      onPlayingChanged: () {
        if (mounted) setState(() {});
      },
    );

    if (!mounted) return;
    final error = _pronunciationService.lastError;
    setState(() {
      _playsLeft = newPlaysLeft;
      _audioErrorMessage = error?.retryable == true ? error?.message : null;
    });
  }

  /// A skipped word: the server records the miss and sends its spelling.
  Future<void> _resolveOnServer(String sessionId, String wordId) async {
    final result = await context.read<GamesProvider>().resolveItem(
      sessionId,
      wordId,
    );
    final spelled = result?.reveal['word'] as String?;
    if (spelled != null && mounted) {
      setState(() => _revealedWord[wordId] = spelled);
    }
  }

  /// Graded on the server, which also spends a Shield on a miss.
  Future<void> _submitAnswer() async {
    if (_answered ||
        _checking ||
        _isFinishing ||
        _powerUpPending ||
        _inputController.text.trim().isEmpty) {
      return;
    }
    final provider = context.read<GamesProvider>();
    final game = provider.spellingBee!;
    final word = game.words[_wordIndex];
    setState(() => _checking = true);
    final result = await provider.attemptItem(
      game.sessionId,
      word.wordId,
      _inputController.text.trim(),
    );
    if (!mounted) return;
    setState(() => _checking = false);
    if (result == null) {
      AppNotifier.error('errors.submitFailed'.tr());
      return;
    }
    final spelled = result.reveal['word'] as String?;
    if (spelled != null) _revealedWord[word.wordId] = spelled;
    final isCorrect = result.correct;
    isCorrect
        ? SoundService.instance.playCorrect()
        : SoundService.instance.playWrong();
    if (result.shieldUsed) {
      _fx.expire(ShopItemEntity.effectMistakeShield);
      setState(() {
        _shieldActive = false;
        _shieldUsedOnWord = true;
      });
      return;
    }
    _submittedAnswers[word.wordId] = _inputController.text.trim();
    if (isCorrect) {
      _correctCount++;
    }
    setState(() {
      _answered = true;
      _isCorrect = isCorrect;
    });
  }

  void _nextWord() {
    if (!mounted ||
        !_answered ||
        _isFinishing ||
        _powerUpPending ||
        _pronunciationService.isPlaying) {
      return;
    }
    final game = context.read<GamesProvider>().spellingBee;
    if (game == null) return;
    if (_wordIndex + 1 >= game.words.length) {
      _finishGame();
      return;
    }
    setState(() => _wordIndex++);
    _initWord();
  }

  Future<void> _abandonGame() async {
    if (_isFinishing || _powerUpPending) return;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text('spellingBee.abandonTitle'.tr()),
        content: Text('spellingBee.abandonBody'.tr()),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx, false),
            child: Text('spellingBee.keepPlaying'.tr()),
          ),
          TextButton(
            onPressed: () => Navigator.pop(ctx, true),
            child: Text('spellingBee.quit'.tr()),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted || _isFinishing || _powerUpPending) {
      return;
    }
    _isFinishing = true;
    final provider = context.read<GamesProvider>();
    final game = provider.spellingBee;
    if (game != null) {
      await provider.completeGame(
        gameType: GameType.spellingBee,
        sessionId: game.sessionId,
        score: _correctCount * _scoreMultiplier,
        totalQuestions: game.words.length,
        correctAnswers: _correctCount,
        rescuedIds: _rescuedIds,
        answers: [
          for (final word in game.words)
            {'id': word.wordId, 'answer': _submittedAnswers[word.wordId] ?? ''},
        ],
      );
    }
    if (mounted) Navigator.of(context).pop();
  }

  void _finishGame() async {
    if (_isFinishing) return;
    _isFinishing = true;
    final provider = context.read<GamesProvider>();
    final game = provider.spellingBee!;
    final xpResult = await provider.completeGame(
      gameType: GameType.spellingBee,
      sessionId: game.sessionId,
      score: _correctCount * _scoreMultiplier,
      totalQuestions: game.words.length,
      correctAnswers: _correctCount,
      rescuedIds: _rescuedIds,
      answers: [
        for (final word in game.words)
          {'id': word.wordId, 'answer': _submittedAnswers[word.wordId] ?? ''},
      ],
    );
    if (!mounted) return;
    Navigator.pushReplacement(
      context,
      MaterialPageRoute(
        builder: (_) => GameResultScreen(
          result: GameResult(
            gameType: GameType.spellingBee,
            cefrLevel: provider.selectedLevel,
            score: _correctCount * _scoreMultiplier,
            totalQuestions: game.words.length,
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
          final game = provider.spellingBee;
          if (provider.error != null) {
            return GameLoadState(
              message: 'games.loadFailed'.tr(),
              onRetry: () async {
                await provider.loadSpellingBee();
                if (mounted) _initWord();
              },
            );
          }
          if (game == null || game.words.isEmpty) {
            return GameLoadState(
              message: 'games.emptyGame'.tr(),
              onRetry: () async {
                await provider.loadSpellingBee();
                if (mounted) _initWord();
              },
            );
          }
          if (!_gameLoaded) {
            return const Scaffold(
              body: Center(child: LottieLoadingWidget.medium()),
            );
          }
          final word = game.words[_wordIndex];
          final colors = Theme.of(context).colorScheme;
          final skipped = _rescuedIds.contains(word.wordId);
          final feedbackColor = skipped
              ? AppColors.purple
              : _isCorrect
              ? AppColors.greenSuccess
              : AppColors.errorBright;
          final isPlaying = _pronunciationService.isPlaying;

          return Scaffold(
            appBar: AppBar(
              backgroundColor: Theme.of(context).colorScheme.surface,
              elevation: 0,
              title: Text(
                'spellingBee.wordProgress'.tr(
                  namedArgs: {
                    'current': '${_wordIndex + 1}',
                    'total': '${game.words.length}',
                  },
                ),
                style: TextStyle(
                  color: Theme.of(context).colorScheme.onSurface,
                ),
              ),
            ),
            body: ContentWidth(
              maxWidth: ContentWidth.reading,
              child: Column(
                children: [
                  GameProgressBar(value: _wordIndex / game.words.length),
                  Padding(
                    padding: const EdgeInsets.symmetric(
                      horizontal: AppSpacing.lg,
                      vertical: AppSpacing.sm,
                    ),
                    child: GamePowerUpTray(
                      feedback: _fx,
                      availableTypes: gamePowerUpsFor(GameType.spellingBee),
                      gameSessionId: game.sessionId,
                      gameItemId: word.wordId,
                      enabled:
                          !_answered &&
                          !_checking &&
                          !_isFinishing &&
                          !_powerUpPending &&
                          !isPlaying,
                      disabledTypes: {
                        if (_shieldActive) ShopItemEntity.effectMistakeShield,
                        // The translation comes from the server when used.
                        if (_translationReveal != null)
                          ShopItemEntity.effectTranslateHint,
                        if (_scoreMultiplier > 1)
                          ShopItemEntity.effectScoreMultiplier,
                      },
                      onUsePendingChanged: (pending) {
                        if (mounted) setState(() => _powerUpPending = pending);
                      },
                      onUse: _onPowerUpUsed,
                    ),
                  ),
                  Expanded(
                    child: SingleChildScrollView(
                      padding: const EdgeInsets.all(AppSpacing.xl),
                      child: Column(
                        children: [
                          const SizedBox(height: 20),
                          if (_scoreMultiplier > 1)
                            Padding(
                              padding: const EdgeInsets.only(
                                bottom: AppSpacing.sm,
                              ),
                              child: ActivePowerUpBadge(
                                key: _fx.multiplier,
                                itemType: ShopItemEntity.effectScoreMultiplier,
                                label: 'games.fx.xpMultiplier'.tr(
                                  namedArgs: {
                                    'multiplier': '$_scoreMultiplier',
                                  },
                                ),
                              ),
                            ),
                          if (_shieldActive)
                            Padding(
                              padding: const EdgeInsets.only(
                                bottom: AppSpacing.md,
                              ),
                              child: ActivePowerUpBadge(
                                key: _fx.protection,
                                itemType: ShopItemEntity.effectMistakeShield,
                                label: 'games.shieldActive'.tr(),
                              ),
                            ),
                          if (_translationReveal != null)
                            Container(
                              width: double.infinity,
                              margin: const EdgeInsets.only(
                                bottom: AppSpacing.md,
                              ),
                              padding: const EdgeInsets.all(AppSpacing.md),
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
                                children: [
                                  const Icon(
                                    Icons.translate_rounded,
                                    size: 16,
                                    color: AppColors.purple,
                                  ),
                                  const SizedBox(width: AppSpacing.sm),
                                  Expanded(
                                    child: Text(
                                      _translationReveal!,
                                      key: _fx.translation,
                                      style: Theme.of(
                                        context,
                                      ).textTheme.bodySmall?.copyWith(),
                                    ),
                                  ),
                                ],
                              ),
                            ),
                          // Audio error banner
                          if (_audioErrorMessage != null)
                            Container(
                              width: double.infinity,
                              margin: const EdgeInsets.only(
                                bottom: AppSpacing.md,
                              ),
                              padding: const EdgeInsets.all(AppSpacing.md),
                              decoration: BoxDecoration(
                                color: Theme.of(
                                  context,
                                ).colorScheme.errorContainer,
                                borderRadius: BorderRadius.circular(
                                  AppRadius.sm,
                                ),
                              ),
                              child: Row(
                                children: [
                                  Icon(
                                    Icons.volume_off_rounded,
                                    color: Theme.of(
                                      context,
                                    ).colorScheme.onErrorContainer,
                                    size: 18,
                                  ),
                                  const SizedBox(width: AppSpacing.sm),
                                  Expanded(
                                    child: Text(
                                      'spellingBee.audioError'.tr(),
                                      style: Theme.of(context)
                                          .textTheme
                                          .bodySmall
                                          ?.copyWith(
                                            color: Theme.of(
                                              context,
                                            ).colorScheme.onErrorContainer,
                                          ),
                                    ),
                                  ),
                                  TextButton(
                                    onPressed: () {
                                      _pronunciationService.clearError();
                                      setState(() => _audioErrorMessage = null);
                                      _playAudio();
                                    },
                                    child: Text('spellingBee.retryAudio'.tr()),
                                  ),
                                ],
                              ),
                            ),
                          Container(
                            width: double.infinity,
                            padding: const EdgeInsets.all(AppSpacing.lg),
                            decoration: BoxDecoration(
                              color: colors.surfaceContainerLow,
                              borderRadius: BorderRadius.circular(AppRadius.lg),
                              border: Border.all(color: colors.outlineVariant),
                            ),
                            child: Column(
                              children: [
                                // Big listen button
                                Semantics(
                                  button: true,
                                  label: _playsLeft > 0
                                      ? 'spellingBee.listenButtonLabel'.tr()
                                      : 'spellingBee.noPlaysLeft'.tr(),
                                  child: GestureDetector(
                                    onTap:
                                        _playsLeft > 0 &&
                                            !isPlaying &&
                                            !_powerUpPending
                                        ? _playAudio
                                        : null,
                                    child: AnimatedContainer(
                                      duration:
                                          MediaQuery.of(
                                            context,
                                          ).disableAnimations
                                          ? Duration.zero
                                          : const Duration(milliseconds: 200),
                                      width: 120,
                                      height: 120,
                                      decoration: BoxDecoration(
                                        shape: BoxShape.circle,
                                        gradient: LinearGradient(
                                          colors: _playsLeft > 0
                                              ? [
                                                  AppColors.primary,
                                                  GamePalette.skyBlue,
                                                ]
                                              : [
                                                  colors
                                                      .surfaceContainerHighest,
                                                  colors.surfaceContainerHigh,
                                                ],
                                        ),
                                        boxShadow: _playsLeft > 0
                                            ? [
                                                BoxShadow(
                                                  color: AppColors.primary
                                                      .withValues(alpha: 0.4),
                                                  blurRadius: 16,
                                                  offset: const Offset(0, 6),
                                                ),
                                              ]
                                            : [],
                                      ),
                                      alignment: Alignment.center,
                                      child: Icon(
                                        isPlaying
                                            ? Icons.volume_up
                                            : Icons.play_arrow_rounded,
                                        color: _playsLeft > 0
                                            ? AppColors.surfaceLight
                                            : colors.onSurfaceVariant,
                                        size: 52,
                                      ),
                                    ),
                                  ),
                                ),
                                const SizedBox(height: AppSpacing.md),
                                Text(
                                  'spellingBee.playsLeftLabel'.tr(
                                    namedArgs: {
                                      'plays': '$_playsLeft',
                                      'max': '${word.maxReplays}',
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
                          const SizedBox(height: AppSpacing.xxl),
                          // Input field
                          TextField(
                            key: _fx.answer,
                            controller: _inputController,
                            enabled:
                                !_answered && !_isFinishing && !_powerUpPending,
                            textAlign: TextAlign.center,
                            style: Theme.of(context).textTheme.titleLarge
                                ?.copyWith(fontWeight: FontWeight.bold),
                            decoration: InputDecoration(
                              hintText: 'spellingBee.inputHint'.tr(),
                              hintStyle: TextStyle(
                                color: Theme.of(
                                  context,
                                ).colorScheme.onSurfaceVariant,
                              ),
                              filled: true,
                              fillColor: colors.surfaceContainerLow,
                              border: OutlineInputBorder(
                                borderRadius: BorderRadius.circular(
                                  AppRadius.md,
                                ),
                                borderSide: BorderSide(
                                  color: colors.outlineVariant,
                                ),
                              ),
                              focusedBorder: OutlineInputBorder(
                                borderRadius: BorderRadius.circular(
                                  AppRadius.md,
                                ),
                                borderSide: const BorderSide(
                                  color: AppColors.primary,
                                  width: 2,
                                ),
                              ),
                            ),
                            onSubmitted: (_) => _submitAnswer(),
                          ),
                          const SizedBox(height: AppSpacing.lg),
                          if (!_answered) ...[
                            if (_shieldUsedOnWord)
                              Padding(
                                padding: const EdgeInsets.only(
                                  bottom: AppSpacing.md,
                                ),
                                child: Semantics(
                                  liveRegion: true,
                                  child: Text(
                                    'spellingBee.shieldRetry'.tr(),
                                    textAlign: TextAlign.center,
                                  ),
                                ),
                              ),
                            SizedBox(
                              width: double.infinity,
                              child: FilledButton(
                                onPressed: _powerUpPending
                                    ? null
                                    : _submitAnswer,
                                style: FilledButton.styleFrom(
                                  minimumSize: const Size(
                                    kMinTapTarget,
                                    kMinTapTarget,
                                  ),
                                  backgroundColor: AppColors.primary,
                                  foregroundColor: AppColors.textInverted,
                                  padding: const EdgeInsets.symmetric(
                                    vertical: AppSpacing.lg,
                                  ),
                                  shape: RoundedRectangleBorder(
                                    borderRadius: BorderRadius.circular(
                                      AppRadius.md,
                                    ),
                                  ),
                                ),
                                child: Text(
                                  'spellingBee.submitButton'.tr(),
                                  style: Theme.of(context).textTheme.bodyLarge
                                      ?.copyWith(fontWeight: FontWeight.bold),
                                ),
                              ),
                            ),
                          ] else ...[
                            // Answer revealed
                            Container(
                              width: double.infinity,
                              padding: const EdgeInsets.all(AppSpacing.lg),
                              decoration: BoxDecoration(
                                color: Color.alphaBlend(
                                  feedbackColor.withValues(alpha: 0.1),
                                  colors.surface,
                                ),
                                borderRadius: BorderRadius.circular(
                                  AppRadius.lg,
                                ),
                                border: Border.all(color: feedbackColor),
                              ),
                              child: Column(
                                children: [
                                  Text(
                                    skipped
                                        ? 'wordScramble.skippedTitle'.tr()
                                        : _isCorrect
                                        ? 'spellingBee.correctFeedback'.tr()
                                        : 'spellingBee.answerRevealLabel'.tr(),
                                    style: TextStyle(
                                      fontWeight: FontWeight.bold,
                                      color: feedbackColor,
                                    ),
                                  ),
                                  if (skipped)
                                    Padding(
                                      padding: const EdgeInsets.only(
                                        top: AppSpacing.xs,
                                      ),
                                      child: Text(
                                        'wordScramble.skipTokenApplied'.tr(),
                                        textAlign: TextAlign.center,
                                        style: Theme.of(
                                          context,
                                        ).textTheme.bodySmall,
                                      ),
                                    ),
                                  if (!_isCorrect) ...[
                                    const SizedBox(height: AppSpacing.xs),
                                    Text(
                                      _revealedWord[word.wordId] ?? '',
                                      style: Theme.of(context)
                                          .textTheme
                                          .titleLarge
                                          ?.copyWith(
                                            fontWeight: FontWeight.bold,
                                            color: Theme.of(
                                              context,
                                            ).colorScheme.onSurface,
                                          ),
                                    ),
                                  ],
                                  if (word.ipaPronunciation?.isNotEmpty ??
                                      false) ...[
                                    const SizedBox(height: AppSpacing.xs),
                                    Text(
                                      word.ipaPronunciation!,
                                      style: Theme.of(context)
                                          .textTheme
                                          .bodyMedium
                                          ?.copyWith(
                                            color: Theme.of(
                                              context,
                                            ).colorScheme.onSurfaceVariant,
                                            fontStyle: FontStyle.italic,
                                          ),
                                    ),
                                  ],
                                  if (word.definition.isNotEmpty) ...[
                                    const SizedBox(height: AppSpacing.sm),
                                    Text(
                                      word.definition,
                                      style: Theme.of(context)
                                          .textTheme
                                          .bodySmall
                                          ?.copyWith(
                                            color: Theme.of(
                                              context,
                                            ).colorScheme.onSurface,
                                            height: 1.4,
                                          ),
                                      textAlign: TextAlign.center,
                                    ),
                                  ],
                                ],
                              ),
                            ),
                            const SizedBox(height: AppSpacing.lg),
                            SizedBox(
                              width: double.infinity,
                              child: FilledButton(
                                onPressed: _powerUpPending || isPlaying
                                    ? null
                                    : _nextWord,
                                style: FilledButton.styleFrom(
                                  minimumSize: const Size(
                                    kMinTapTarget,
                                    kMinTapTarget,
                                  ),
                                  backgroundColor: AppColors.primary,
                                  foregroundColor: AppColors.textInverted,
                                  padding: const EdgeInsets.symmetric(
                                    vertical: AppSpacing.lg,
                                  ),
                                  shape: RoundedRectangleBorder(
                                    borderRadius: BorderRadius.circular(
                                      AppRadius.md,
                                    ),
                                  ),
                                ),
                                child: Text(
                                  _wordIndex + 1 < game.words.length
                                      ? 'spellingBee.nextWordButton'.tr()
                                      : 'spellingBee.seeResultsButton'.tr(),
                                  style: Theme.of(context).textTheme.bodyLarge
                                      ?.copyWith(fontWeight: FontWeight.bold),
                                ),
                              ),
                            ),
                          ],
                        ],
                      ),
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
