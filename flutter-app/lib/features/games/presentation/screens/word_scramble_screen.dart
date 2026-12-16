import 'package:lexilingo_app/core/ui/app_notifier.dart';
import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'dart:async';
import 'package:confetti/confetti.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/shop_item.dart';
import 'package:lexilingo_app/features/games/domain/entities/game_entities.dart';
import 'package:lexilingo_app/features/games/domain/game_powerups.dart';
import 'package:lexilingo_app/features/games/presentation/providers/games_provider.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/letter_tile.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/answer_feedback.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/game_powerup_tray.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/game_word_audio_button.dart';
import 'package:lexilingo_app/features/games/presentation/screens/game_result_screen.dart';

import 'package:lexilingo_app/features/games/presentation/screens/word_scramble_review_screen.dart';

/// Word Scramble game screen.
///
/// Presents one word at a time with shuffled letter tiles. The player taps
/// tiles to build the answer. Includes a timer and hint button.
class WordScrambleScreen extends StatefulWidget {
  final String? initialLevel;
  final String? unitId;
  final List<ScrambleWord>? practiceWords;
  final int practiceTimerSeconds;

  const WordScrambleScreen({
    super.key,
    this.initialLevel,
    this.unitId,
    this.practiceWords,
    this.practiceTimerSeconds = 0,
  }) : assert(practiceWords == null || initialLevel != null),
       assert(
         unitId == null || (initialLevel != null && practiceWords == null),
       );

  @override
  State<WordScrambleScreen> createState() => _WordScrambleScreenState();
}

class _WordScrambleScreenState extends State<WordScrambleScreen> {
  static const _levels = ['A1', 'A2', 'B1', 'B2', 'C1', 'C2'];
  static const _wordCount = 5;

  final _confettiController = ConfettiController(
    duration: const Duration(seconds: 1),
  );
  final _reviews = <ScrambleWordReview>[];
  final _rescuedIds = <String>[];
  final _audio = GameWordAudio();
  late String _selectedLevel;
  WordScrambleGame? _game;
  Timer? _timer;
  int _currentWordIndex = 0;
  int _timeLeft = 0;
  int _freezeLeft = 0;
  int _scoreMultiplier = 1;
  int _pendingPowerUps = 0;
  bool _loading = false;
  bool _loadFailed = false;
  bool _showHint = false;
  bool _usedHint = false;
  bool _wrongArrangement = false;
  bool _isFinishing = false;
  bool _exitDialogOpen = false;
  String _lastWrongAnswer = '';
  String? _translationReveal;
  ScrambleWordReview? _feedback;
  List<String> _poolLetters = [];
  List<String?> _answerSlots = [];

  /// Slots the server filled with Magnifying Glass; they stay put.
  final Set<int> _lockedSlots = {};
  bool _checking = false;
  bool _resolving = false;

  ScrambleWord get _word => _game!.words[_currentWordIndex];
  bool get _usingPowerUp => _pendingPowerUps > 0;
  bool get _isPractice => widget.practiceWords?.isNotEmpty == true;

  int get _correctCount =>
      _reviews.where((entry) => entry.verdict == AnswerVerdict.correct).length;

  @override
  void initState() {
    super.initState();
    final level =
        widget.initialLevel ?? context.read<GamesProvider>().selectedLevel;
    _selectedLevel = _levels.contains(level) ? level : _levels.first;
    final practiceWords = widget.practiceWords;
    if (practiceWords != null && practiceWords.isNotEmpty) {
      _game = WordScrambleGame(
        cefrLevel: _selectedLevel,
        timerSeconds: widget.practiceTimerSeconds,
        baseXpPerWord: 0,
        streakBonusThreshold: 0,
        words: [for (final word in practiceWords) _shuffleForPractice(word)],
      );
      _initWord();
    }
  }

  ScrambleWord _shuffleForPractice(ScrambleWord word) {
    final letters = List<String>.of(word.shuffledLetters)..shuffle();
    if (letters.join() == word.word.toUpperCase()) {
      final swapIndex = letters.indexWhere((letter) => letter != letters.first);
      if (swapIndex > 0) {
        final first = letters.first;
        letters[0] = letters[swapIndex];
        letters[swapIndex] = first;
      }
    }
    return word.copyWith(shuffledLetters: letters);
  }

  @override
  void dispose() {
    _timer?.cancel();
    _audio.dispose();
    _confettiController.dispose();
    super.dispose();
  }

  Future<void> _startGame() async {
    if (_loading) return;
    setState(() {
      _loading = true;
      _loadFailed = false;
    });
    final provider = context.read<GamesProvider>();
    await provider.loadWordScramble(
      count: _wordCount,
      level: _selectedLevel,
      unitId: widget.unitId,
    );
    if (!mounted) return;
    final game = provider.wordScramble;
    // The API may still be on an older version that substitutes other levels.
    if (game == null ||
        game.words.isEmpty ||
        (widget.unitId == null && game.cefrLevel != _selectedLevel) ||
        (widget.unitId != null && game.words.length != _wordCount) ||
        game.words.any((word) => word.cefrLevel != game.cefrLevel)) {
      setState(() {
        _loading = false;
        _loadFailed = true;
      });
      return;
    }
    _game = game;
    _initWord();
  }

  void _initWord() {
    _fx.reset();
    final game = _game!;
    setState(() {
      _loading = false;
      _feedback = null;
      _loadLetters();
      _showHint = false;
      _usedHint = false;
      _lastWrongAnswer = '';
      _translationReveal = null;
      _timeLeft = game.timerSeconds;
      _freezeLeft = 0;
    });
    _timer?.cancel();
    if (game.timerSeconds <= 0) return;
    _timer = Timer.periodic(const Duration(seconds: 1), (_) {
      if (_usingPowerUp) return;
      if (_freezeLeft > 0) {
        setState(() => _freezeLeft--);
        if (_freezeLeft == 0) _fx.expire(ShopItemEntity.effectTimeFreeze);
        return;
      }
      setState(() => _timeLeft--);
      if (_timeLeft <= 0) _resolveWord(AnswerVerdict.timeout);
    });
  }

  void _loadLetters() {
    _poolLetters = List<String>.of(_word.shuffledLetters);
    _answerSlots = List<String?>.filled(_poolLetters.length, null);
    _lockedSlots.clear();
    _wrongArrangement = false;
  }

  /// The word arrives without its spelling; the server sends it (with IPA,
  /// example and translation) once the word is solved or given up.
  void _applyReveal(Map<String, dynamic> reveal) {
    final words = _game!.words;
    final current = words[_currentWordIndex];
    words[_currentWordIndex] = current.copyWith(
      word: reveal['word'] as String? ?? current.word,
      ipaPronunciation: reveal['ipa_pronunciation'] as String?,
      definition: reveal['definition'] as String?,
      exampleSentence: reveal['example_sentence'] as String?,
      vietnameseTranslation: reveal['vietnamese_translation'] as String?,
    );
  }

  bool _onPowerUpUsed(String itemType, Map<String, dynamic> effects) {
    if (_feedback != null || _isFinishing) return false;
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
        _rescuedIds.add(_word.wordId);
        _resolveWord(AnswerVerdict.skipped);
        break;
      case ShopItemEntity.effectRevealHint:
        final reveal = effects['reveal'] as Map?;
        final position = (reveal?['position'] as num?)?.toInt();
        final letter = reveal?['letter'] as String?;
        return position != null &&
            letter != null &&
            _placeLetter(position, letter);
      case ShopItemEntity.effectTranslateHint:
        final translation =
            effects['translation'] as String? ?? _word.vietnameseTranslation;
        if (translation == null || translation.trim().isEmpty) return false;
        setState(() {
          _translationReveal = translation;
          _usedHint = true;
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

  /// The server reveals letters left to right, so a reveal is spent on
  /// nothing only once every slot has been revealed.
  bool get _canRevealLetter =>
      _lockedSlots.length < _word.shuffledLetters.length;

  /// Put [letter] (revealed by the server) at [index], taking it from the
  /// pool or from a slot it was wrongly placed in.
  bool _placeLetter(int index, String letter) {
    if (index < 0 || index >= _answerSlots.length) return false;
    final displaced = _answerSlots[index];
    final poolIndex = _poolLetters.indexOf(letter);
    final sourceSlot = _answerSlots.indexed
        .where(
          (e) =>
              e.$2 == letter && e.$1 != index && !_lockedSlots.contains(e.$1),
        )
        .firstOrNull;
    if (displaced != letter && poolIndex < 0 && sourceSlot == null) {
      return false;
    }
    setState(() {
      if (displaced != letter) {
        if (poolIndex >= 0) {
          _poolLetters[poolIndex] = displaced ?? '';
        } else {
          _answerSlots[sourceSlot!.$1] = displaced;
        }
        _answerSlots[index] = letter;
      }
      _lockedSlots.add(index);
      _usedHint = true;
      _wrongArrangement = false;
    });
    _checkArrangement();
    return true;
  }

  void _tapPool(int index) {
    if (_feedback != null || _isFinishing || _checking) return;
    final slotIndex = _answerSlots.indexOf(null);
    final letter = _poolLetters[index];
    if (slotIndex == -1 || letter.isEmpty) return;
    setState(() {
      _poolLetters[index] = '';
      _answerSlots[slotIndex] = letter;
    });
    _checkArrangement();
  }

  /// A full arrangement is checked on the server (practice rounds replay
  /// words already revealed, so they check here).
  Future<void> _checkArrangement() async {
    if (_answerSlots.contains(null) || _checking) return;

    final answer = _answerSlots.join().toLowerCase();
    var correct = false;
    if (_isPractice) {
      correct = answer == _word.word.toLowerCase();
    } else {
      setState(() => _checking = true);
      final result = await context.read<GamesProvider>().attemptItem(
        _game!.sessionId,
        _word.wordId,
        answer,
      );
      if (!mounted) return;
      setState(() => _checking = false);
      if (result == null) {
        AppNotifier.error('errors.submitFailed'.tr());
        return;
      }
      correct = result.correct;
      if (correct) _applyReveal(result.reveal);
    }
    if (correct) {
      _resolveWord(AnswerVerdict.correct, answer: answer);
      return;
    }

    setState(() {
      _lastWrongAnswer = answer;
      _wrongArrangement = true;
    });
  }

  void _tapSlot(int index) {
    if (_feedback != null || _isFinishing || _checking) return;
    final letter = _answerSlots[index];
    if (letter == null || _lockedSlots.contains(index)) return;
    setState(() {
      _answerSlots[index] = null;
      _poolLetters[_poolLetters.indexOf('')] = letter;
      _wrongArrangement = false;
    });
  }

  Future<void> _resolveWord(AnswerVerdict verdict, {String? answer}) async {
    if (_feedback != null || _isFinishing || _resolving) return;
    _timer?.cancel();
    if (verdict != AnswerVerdict.correct && !_isPractice) {
      // Timed out, skipped or given up: the server records the miss and
      // sends the word to show.
      _resolving = true;
      final result = await context.read<GamesProvider>().resolveItem(
        _game!.sessionId,
        _word.wordId,
      );
      _resolving = false;
      if (!mounted) return;
      if (result != null) _applyReveal(result.reveal);
    }
    final feedback = ScrambleWordReview(
      word: _word,
      verdict: verdict,
      answer: answer ?? _lastWrongAnswer,
      usedHint: _usedHint,
    );
    setState(() {
      _feedback = feedback;
      _reviews.add(feedback);
    });
    if (verdict == AnswerVerdict.correct) _confettiController.play();
  }

  void _nextWord() {
    if (_feedback == null || _isFinishing || _usingPowerUp) return;
    _audio.stop();
    if (_currentWordIndex + 1 >= _game!.words.length) {
      if (_isPractice) {
        _isFinishing = true;
        Navigator.of(context).pop(_correctCount);
        return;
      }
      _finishGame();
      return;
    }
    _currentWordIndex++;
    _initWord();
  }

  List<Map<String, String>> _answersFor(WordScrambleGame game) => [
    for (final (index, word) in game.words.indexed)
      {
        'id': word.wordId,
        'answer': index < _reviews.length ? _reviews[index].answer : '',
      },
  ];

  Future<void> _abandonGame() async {
    if (_isFinishing || _exitDialogOpen || _usingPowerUp) return;
    _exitDialogOpen = true;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: Text('games.exitTitle'.tr()),
        content: Text('games.exitXpByWords'.tr()),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogContext, false),
            child: Text('games.keepPlaying'.tr()),
          ),
          TextButton(
            onPressed: () => Navigator.pop(dialogContext, true),
            child: Text('games.exit'.tr()),
          ),
        ],
      ),
    );
    _exitDialogOpen = false;
    if (confirmed != true || !mounted || _isFinishing) return;
    setState(() => _isFinishing = true);
    _timer?.cancel();
    if (_isPractice) {
      Navigator.of(context).pop();
      return;
    }
    final game = _game!;
    final result = await context.read<GamesProvider>().completeGame(
      gameType: GameType.wordScramble,
      sessionId: game.sessionId,
      cefrLevel: game.cefrLevel,
      score: _correctCount * _scoreMultiplier,
      totalQuestions: game.words.length,
      correctAnswers: _correctCount,
      answers: _answersFor(game),
      rescuedIds: _rescuedIds,
    );
    if (!mounted) return;
    if ((result?.bonusGemsAwarded ?? 0) > 0) {
      AppNotifier.success(
        'unitRewards.bonusEarned'.tr(
          namedArgs: {'count': '${result!.bonusGemsAwarded}'},
        ),
      );
    }
    Navigator.of(context).pop();
  }

  Future<void> _finishGame() async {
    setState(() => _isFinishing = true);
    final provider = context.read<GamesProvider>();
    final game = _game!;
    final score = _correctCount * _scoreMultiplier;
    final xpResult = await provider.completeGame(
      gameType: GameType.wordScramble,
      sessionId: game.sessionId,
      cefrLevel: game.cefrLevel,
      score: score,
      totalQuestions: game.words.length,
      correctAnswers: _correctCount,
      answers: _answersFor(game),
      rescuedIds: _rescuedIds,
    );
    if (!mounted) return;
    final result = GameResult(
      gameType: GameType.wordScramble,
      cefrLevel: game.cefrLevel,
      score: score,
      totalQuestions: game.words.length,
      correctAnswers: _correctCount,
      xpEarned: xpResult?.xpAwarded ?? 0,
      durationSeconds: provider.lastGameResult?.durationSeconds ?? 0,
      xpResult: xpResult,
    );
    final reviews = List<ScrambleWordReview>.unmodifiable(_reviews);
    final unitId = widget.unitId;
    Navigator.pushReplacement(
      context,
      MaterialPageRoute<void>(
        builder: (_) => GameResultScreen(
          unitId: unitId,
          result: result,
          xpResult: xpResult,
          reviewBuilder: (_) => WordScrambleReviewScreen(
            result: result,
            words: reviews,
            timerSeconds: game.timerSeconds,
          ),
        ),
      ),
    );
  }

  final _fx = PowerUpEffects();

  @override
  Widget build(BuildContext context) => _fx.wrap(_buildGame(context));

  Widget _buildGame(BuildContext context) {
    final game = _game;
    if (game == null) {
      return PopScope(canPop: !_loading, child: _buildSetup(context));
    }

    final feedback = _feedback;
    final theme = Theme.of(context);
    return PopScope(
      canPop: _isPractice,
      onPopInvokedWithResult: (didPop, _) {
        if (!didPop) _abandonGame();
      },
      child: Scaffold(
        appBar: AppBar(
          title: Text(
            'wordScramble.wordProgress'.tr(
              namedArgs: {
                'current': '${_currentWordIndex + 1}',
                'total': '${game.words.length}',
              },
            ),
          ),
          actions: [
            Padding(
              padding: const EdgeInsets.only(right: AppSpacing.lg),
              child: Text(game.cefrLevel, style: theme.textTheme.labelLarge),
            ),
            if (feedback == null && game.timerSeconds > 0)
              Padding(
                padding: const EdgeInsets.only(right: AppSpacing.md),
                child: Center(
                  child: _TimerDisplay(
                    key: _fx.clock,
                    timeLeft: _timeLeft,
                    total: game.timerSeconds,
                    frozen: _freezeLeft > 0,
                  ),
                ),
              ),
          ],
        ),
        body: ContentWidth(
          maxWidth: ContentWidth.reading,
          child: Column(
            children: [
              LinearProgressIndicator(
                value:
                    (_currentWordIndex + (feedback == null ? 0 : 1)) /
                    game.words.length,
                minHeight: 4,
              ),
              Expanded(
                child: Stack(
                  alignment: Alignment.topCenter,
                  children: [
                    SingleChildScrollView(
                      key: ValueKey((_currentWordIndex, feedback != null)),
                      padding: const EdgeInsets.all(AppSpacing.lg),
                      child: feedback == null
                          ? _buildPuzzle(context, game)
                          : Column(
                              children: [
                                if (!_isPractice &&
                                    feedback.verdict == AnswerVerdict.correct)
                                  Padding(
                                    padding: const EdgeInsets.only(
                                      bottom: AppSpacing.md,
                                    ),
                                    child: _XpPopup(
                                      text: '+${_word.xpValue} XP',
                                    ),
                                  ),
                                Semantics(
                                  liveRegion: true,
                                  child: feedback.buildFeedback(
                                    trailing: GameWordAudioButton(
                                      audio: _audio,
                                      word: feedback.word.word,
                                    ),
                                  ),
                                ),
                                if (_rescuedIds.contains(feedback.word.wordId))
                                  Padding(
                                    padding: const EdgeInsets.only(
                                      top: AppSpacing.sm,
                                    ),
                                    child: Text(
                                      'wordScramble.skipTokenApplied'.tr(),
                                    ),
                                  ),
                              ],
                            ),
                    ),
                    IgnorePointer(
                      child: ConfettiWidget(
                        confettiController: _confettiController,
                        blastDirectionality: BlastDirectionality.explosive,
                        numberOfParticles: 20,
                        gravity: 0.4,
                        emissionFrequency: 0.05,
                        colors: const [
                          AppColors.primary,
                          AppColors.accentYellow,
                          AppColors.greenSuccess,
                        ],
                      ),
                    ),
                  ],
                ),
              ),
              if (feedback != null)
                GameNextBar(
                  label: _currentWordIndex + 1 >= game.words.length
                      ? (_isPractice
                                ? 'wordScramble.finishPractice'
                                : 'games.answerFeedback.seeResults')
                            .tr()
                      : 'wordScramble.continueButton'.tr(),
                  onPressed: _isFinishing || _usingPowerUp ? null : _nextWord,
                ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildSetup(BuildContext context) {
    final theme = Theme.of(context);
    final difficulty = switch (_selectedLevel) {
      'A1' => 'beginner',
      'A2' => 'elementary',
      'B1' => 'intermediate',
      'B2' => 'upperIntermediate',
      _ => 'advanced',
    };
    return Scaffold(
      appBar: AppBar(title: Text(GameType.wordScramble.displayName)),
      body: SafeArea(
        child: ContentWidth(
          maxWidth: ContentWidth.reading,
          child: ListView(
            padding: const EdgeInsets.all(AppSpacing.xl),
            children: [
              Icon(
                GameType.wordScramble.icon,
                size: 48,
                color: AppColors.primary,
              ),
              const SizedBox(height: AppSpacing.xl),
              if (widget.unitId != null) ...[
                Text(
                  'unitRewards.game'.tr(),
                  style: theme.textTheme.headlineSmall,
                ),
                const SizedBox(height: AppSpacing.sm),
                Text(
                  'unitRewards.rules'.tr(),
                  style: theme.textTheme.bodyLarge,
                ),
              ] else ...[
                Text(
                  'wordScramble.chooseLevel'.tr(),
                  style: theme.textTheme.headlineSmall,
                ),
                const SizedBox(height: AppSpacing.sm),
                Text(
                  'wordScramble.roundDescription'.tr(
                    namedArgs: {'count': '$_wordCount'},
                  ),
                  style: theme.textTheme.bodyMedium,
                ),
                const SizedBox(height: AppSpacing.lg),
                Wrap(
                  spacing: AppSpacing.sm,
                  runSpacing: AppSpacing.sm,
                  children: [
                    for (final level in _levels)
                      ChoiceChip(
                        label: Text(level),
                        selected: _selectedLevel == level,
                        onSelected: _loading
                            ? null
                            : (_) => setState(() {
                                _selectedLevel = level;
                                _loadFailed = false;
                              }),
                      ),
                  ],
                ),
                const SizedBox(height: AppSpacing.sm),
                Semantics(
                  liveRegion: true,
                  child: Text(
                    'course.difficulty.$difficulty'.tr(),
                    style: theme.textTheme.bodyMedium?.copyWith(
                      color: theme.colorScheme.onSurfaceVariant,
                    ),
                  ),
                ),
              ],
              const SizedBox(height: AppSpacing.xl),
              if (_loadFailed)
                Padding(
                  padding: const EdgeInsets.only(bottom: AppSpacing.md),
                  child: Text(
                    'games.loadFailed'.tr(),
                    style: TextStyle(color: theme.colorScheme.error),
                  ),
                ),
              FilledButton(
                onPressed: _loading ? null : _startGame,
                style: FilledButton.styleFrom(
                  minimumSize: const Size(kMinTapTarget, kMinTapTarget),
                ),
                child: _loading
                    ? const SizedBox.square(
                        dimension: 20,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      )
                    : Text('wordScramble.startButton'.tr()),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildPuzzle(BuildContext context, WordScrambleGame game) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    return Column(
      children: [
        if (!_isPractice)
          GamePowerUpTray(
            feedback: _fx,
            key: ValueKey(_currentWordIndex),
            availableTypes: gamePowerUpsFor(GameType.wordScramble),
            onUse: _onPowerUpUsed,
            gameSessionId: game.sessionId,
            gameItemId: _word.wordId,
            enabled:
                !_isFinishing &&
                !_usingPowerUp &&
                !_exitDialogOpen &&
                !_checking,
            disabledTypes: {
              // The translation comes from the server when used.
              if (_translationReveal != null)
                ShopItemEntity.effectTranslateHint,
              if (_scoreMultiplier > 1) ShopItemEntity.effectScoreMultiplier,
              // Every letter already revealed: a reveal would be spent on
              // nothing.
              if (!_canRevealLetter) ShopItemEntity.effectRevealHint,
            },
            onUsePendingChanged: (pending) {
              if (mounted) setState(() => _pendingPowerUps += pending ? 1 : -1);
            },
          ),
        if (_scoreMultiplier > 1)
          Padding(
            padding: const EdgeInsets.only(top: AppSpacing.sm),
            child: ActivePowerUpBadge(
              key: _fx.multiplier,
              itemType: ShopItemEntity.effectScoreMultiplier,
              label: 'games.fx.xpMultiplier'.tr(
                namedArgs: {'multiplier': '$_scoreMultiplier'},
              ),
            ),
          ),
        const SizedBox(height: AppSpacing.sm),
        _HintCard(word: _word, showHint: _showHint),
        if (_translationReveal != null)
          Padding(
            padding: const EdgeInsets.only(top: AppSpacing.sm),
            child: _TranslationBanner(
              key: _fx.translation,
              text: _translationReveal!,
            ),
          ),
        const SizedBox(height: AppSpacing.lg),
        Text('wordScramble.yourAnswerLabel'.tr()),
        Wrap(
          key: _fx.answer,
          alignment: WrapAlignment.center,
          children: [
            for (var i = 0; i < _answerSlots.length; i++)
              Padding(
                padding: const EdgeInsets.all(AppSpacing.xs),
                child: Material(
                  color: _wrongArrangement
                      ? scheme.errorContainer
                      : scheme.surface,
                  shape: RoundedRectangleBorder(
                    borderRadius: AppRadius.smAll,
                    side: BorderSide(
                      color: _wrongArrangement
                          ? scheme.error
                          : _answerSlots[i] == null
                          ? scheme.outlineVariant
                          : AppColors.primary,
                    ),
                  ),
                  child: InkWell(
                    borderRadius: AppRadius.smAll,
                    onTap: _usingPowerUp || _answerSlots[i] == null
                        ? null
                        : () => _tapSlot(i),
                    child: SizedBox(
                      width: kMinTapTarget,
                      height: 48,
                      child: Center(
                        child: Text(
                          _answerSlots[i] ?? '',
                          style: theme.textTheme.titleMedium,
                        ),
                      ),
                    ),
                  ),
                ),
              ),
          ],
        ),
        if (_wrongArrangement) ...[
          const SizedBox(height: AppSpacing.sm),
          Semantics(
            liveRegion: true,
            child: Text(
              'wordScramble.tryAgain'.tr(),
              textAlign: TextAlign.center,
              style: TextStyle(color: scheme.error),
            ),
          ),
          TextButton(
            onPressed: _usingPowerUp ? null : () => setState(_loadLetters),
            child: Text('wordScramble.clearLetters'.tr()),
          ),
        ],
        const SizedBox(height: AppSpacing.xl),
        Text('wordScramble.availableLettersLabel'.tr()),
        const SizedBox(height: AppSpacing.sm),
        Wrap(
          alignment: WrapAlignment.center,
          children: [
            for (var i = 0; i < _poolLetters.length; i++)
              if (_poolLetters[i].isEmpty)
                const SizedBox(width: 50, height: 56)
              else
                LetterTile(
                  key: ValueKey('pool_${i}_${_poolLetters[i]}'),
                  letter: _poolLetters[i],
                  onTap: _usingPowerUp ? null : () => _tapPool(i),
                ),
          ],
        ),
        const SizedBox(height: AppSpacing.lg),
        Wrap(
          alignment: WrapAlignment.center,
          spacing: AppSpacing.md,
          children: [
            OutlinedButton.icon(
              onPressed: _usingPowerUp || _word.hint.trim().isEmpty
                  ? null
                  : () => setState(() {
                      _showHint = !_showHint;
                      _usedHint = true;
                    }),
              icon: const Icon(Icons.lightbulb_outline),
              label: Text('wordScramble.hintButton'.tr()),
            ),
            TextButton(
              onPressed: _usingPowerUp
                  ? null
                  : () => _resolveWord(AnswerVerdict.skipped),
              child: Text('wordScramble.skipButton'.tr()),
            ),
          ],
        ),
      ],
    );
  }
}

class _TimerDisplay extends StatelessWidget {
  final int timeLeft;
  final int total;
  final bool frozen;
  const _TimerDisplay({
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

class _TranslationBanner extends StatelessWidget {
  final String text;
  const _TranslationBanner({super.key, required this.text});

  @override
  Widget build(BuildContext context) {
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(AppSpacing.md),
      decoration: BoxDecoration(
        color: AppColors.purple.withValues(alpha: 0.12),
        borderRadius: BorderRadius.circular(AppRadius.md),
        border: Border.all(color: AppColors.purple.withValues(alpha: 0.4)),
      ),
      child: Row(
        children: [
          const Icon(
            Icons.translate_rounded,
            size: 14,
            color: AppColors.purple,
          ),
          const SizedBox(width: AppSpacing.sm),
          Expanded(
            child: Text(
              text,
              style: Theme.of(context).textTheme.bodySmall?.copyWith(
                color: Theme.of(context).colorScheme.onSurface,
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _HintCard extends StatelessWidget {
  final ScrambleWord word;
  final bool showHint;
  const _HintCard({required this.word, required this.showHint});

  @override
  Widget build(BuildContext context) {
    return AnimatedSize(
      duration: const Duration(milliseconds: 250),
      child: showHint && word.hint.isNotEmpty
          ? Container(
              width: double.infinity,
              padding: const EdgeInsets.all(AppSpacing.md),
              decoration: BoxDecoration(
                color: AppColors.accentYellow.withValues(alpha: 0.2),
                borderRadius: BorderRadius.circular(AppRadius.md),
                border: Border.all(color: AppColors.accentYellow),
              ),
              child: Row(
                children: [
                  const Icon(
                    Icons.lightbulb_outline_rounded,
                    size: 14,
                    color: AppColors.accentYellow,
                  ),
                  const SizedBox(width: AppSpacing.sm),
                  Expanded(
                    child: Text(
                      word.hint,
                      style: Theme.of(context).textTheme.bodySmall?.copyWith(
                        color: Theme.of(context).colorScheme.onSurface,
                      ),
                    ),
                  ),
                ],
              ),
            )
          : const SizedBox.shrink(),
    );
  }
}

class _XpPopup extends StatelessWidget {
  final String text;
  const _XpPopup({required this.text});

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.lg,
        vertical: AppSpacing.sm,
      ),
      decoration: BoxDecoration(
        color: AppColors.greenSuccess,
        borderRadius: BorderRadius.circular(AppRadius.lg),
      ),
      child: Text(
        text,
        style: Theme.of(context).textTheme.bodyMedium?.copyWith(
          color: AppColors.surfaceLight,
          fontWeight: FontWeight.bold,
        ),
      ),
    );
  }
}
