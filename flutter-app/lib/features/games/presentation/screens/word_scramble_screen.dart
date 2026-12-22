import 'dart:async';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/core/services/sound_service.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';
import 'package:lexilingo_app/core/widgets/cefr_badge.dart';
import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'package:lexilingo_app/features/games/domain/entities/game_entities.dart';
import 'package:lexilingo_app/features/games/domain/game_powerups.dart';
import 'package:lexilingo_app/features/games/presentation/providers/games_provider.dart';
import 'package:lexilingo_app/features/games/presentation/screens/game_result_screen.dart';
import 'package:lexilingo_app/features/games/presentation/screens/word_scramble_review_screen.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/answer_feedback.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/game_powerup_tray.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/game_progress_bar.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/game_word_audio_button.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/letter_tile.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/shop_item.dart';
import 'package:provider/provider.dart';

/// Word Scramble game screen.
///
/// Presents one word at a time with shuffled letter tiles. The player taps
/// tiles to build the answer. Includes a timer, hint card, and in-game shop
/// power-ups dock.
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

  final _reviews = <ScrambleWordReview>[];
  final _rescuedIds = <String>[];
  final _audio = GameWordAudio();
  late String _selectedLevel;
  WordScrambleGame? _game;
  Timer? _timer;
  int _currentWordIndex = 0;
  int _consecutiveCorrect = 0;
  int _timeLeft = 0;
  int _freezeLeft = 0;
  int _scoreMultiplier = 1;
  int _pendingPowerUps = 0;
  bool _loading = false;
  bool _loadFailed = false;
  bool _showHint = false;
  bool _usedHint = false;
  bool _wrongArrangement = false;
  int _wrongAttempts = 0;
  bool _isFinishing = false;
  bool _exitDialogOpen = false;
  String _lastWrongAnswer = '';
  String? _translationReveal;
  ScrambleWordReview? _feedback;
  List<String> _poolLetters = [];
  List<String?> _answerSlots = [];

  /// Slots the server filled with Magnifying Glass; they stay put even on reset.
  final Set<int> _lockedSlots = {};
  int? _lastRevealedSlot;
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
      // Nothing counts down behind a sheet, a dialog or another page.
      if (ModalRoute.of(context)?.isCurrent == false) return;
      if (_usingPowerUp || _checking || _resolving) return;
      if (_fx.pausesCountdown) return;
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
    _lastRevealedSlot = null;
    _wrongArrangement = false;
  }

  /// Clears user-placed letters back into the pool while preserving any
  /// server-revealed [_lockedSlots] from Magnifying Glass.
  void _resetUnlockedLetters() {
    for (var i = 0; i < _answerSlots.length; i++) {
      if (_lockedSlots.contains(i)) continue;
      final letter = _answerSlots[i];
      if (letter != null) {
        final emptyPool = _poolLetters.indexOf('');
        if (emptyPool >= 0) {
          _poolLetters[emptyPool] = letter;
        }
        _answerSlots[i] = null;
      }
    }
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
    if (_feedback != null || _isFinishing || _resolving) return false;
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
        _resolveWord(
          AnswerVerdict.skipped,
          skipped: GameAttempt.fromSkip(effects),
        );
        break;
      case ShopItemEntity.effectRevealHint:
        final reveal = effects['reveal'] as Map?;
        final position = (reveal?['position'] as num?)?.toInt();
        final letter = reveal?['letter'] as String?;
        return position != null &&
            letter != null &&
            _placeLetter(position, letter, reveal?['source_position'] as int?);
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

  // An incorrect full board can still be repaired by swapping two tiles.
  bool get _canRevealLetter => _answerSlots.contains(null) || _wrongArrangement;

  bool _placeLetter(int index, String letter, int? source) {
    if (index < 0 ||
        index >= _answerSlots.length ||
        _lockedSlots.contains(index)) {
      return false;
    }
    final displaced = _answerSlots[index];
    if (displaced == letter) return false;
    final poolIndex = _poolLetters.indexOf(letter);
    if (poolIndex < 0) {
      // Older servers do not specify which duplicate is misplaced.
      source ??= _answerSlots.indexed
          .where((e) => e.$2 == letter && !_lockedSlots.contains(e.$1))
          .firstOrNull
          ?.$1;
      if (source == null ||
          source < 0 ||
          source >= _answerSlots.length ||
          _lockedSlots.contains(source) ||
          _answerSlots[source] != letter) {
        return false;
      }
    }
    setState(() {
      if (poolIndex >= 0) {
        _poolLetters[poolIndex] = displaced ?? '';
      } else {
        _answerSlots[source!] = displaced;
      }
      _answerSlots[index] = letter;
      _lockedSlots.add(index);
      _lastRevealedSlot = index;
      _usedHint = true;
      _wrongArrangement = false;
    });
    _checkArrangement();
    return true;
  }

  void _tapPool(int index) {
    if (_feedback != null ||
        _isFinishing ||
        _checking ||
        _resolving ||
        _usingPowerUp) {
      return;
    }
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
      if (!correct && result.resolved) {
        // The server ends a word after three misses and sends it to show.
        SoundService.instance.playWrong();
        _lastWrongAnswer = answer;
        _resolveWord(AnswerVerdict.wrong, answer: answer, skipped: result);
        return;
      }
    }
    if (correct) {
      SoundService.instance.playCorrect();
      FxPolicy.haptic(FxHaptic.reward);
      _resolveWord(AnswerVerdict.correct, answer: answer);
      return;
    }

    SoundService.instance.playWrong();
    setState(() {
      _consecutiveCorrect = 0;
      _wrongAttempts++;
      _lastWrongAnswer = answer;
      _wrongArrangement = true;
    });
  }

  void _tapSlot(int index) {
    if (_feedback != null ||
        _isFinishing ||
        _checking ||
        _resolving ||
        _usingPowerUp) {
      return;
    }
    final letter = _answerSlots[index];
    if (letter == null || _lockedSlots.contains(index)) return;
    HapticFeedback.selectionClick();
    setState(() {
      _answerSlots[index] = null;
      _poolLetters[_poolLetters.indexOf('')] = letter;
      _wrongArrangement = false;
    });
  }

  Future<void> _resolveWord(
    AnswerVerdict verdict, {
    String? answer,
    GameAttempt? skipped,
  }) async {
    if (_feedback != null || _isFinishing || _resolving || _checking) return;
    _timer?.cancel();
    if (verdict != AnswerVerdict.correct && !_isPractice) {
      // Timed out, skipped or given up: the server records the miss and
      // sends the word to show.
      setState(() => _resolving = true);
      final result =
          skipped ??
          await context.read<GamesProvider>().resolveItem(
            _game!.sessionId,
            _word.wordId,
          );
      if (!mounted) return;
      setState(() => _resolving = false);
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
      _consecutiveCorrect = verdict == AnswerVerdict.correct
          ? _consecutiveCorrect + 1
          : 0;
      _reviews.add(feedback);
    });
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
    if (_isFinishing || _exitDialogOpen || _usingPowerUp || _resolving) return;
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
    final isDark = theme.brightness == Brightness.dark;
    final progressValue =
        (_currentWordIndex + (feedback == null ? 0 : 1)) / game.words.length;

    return PopScope(
      canPop: _isPractice,
      onPopInvokedWithResult: (didPop, _) {
        if (!didPop) _abandonGame();
      },
      child: Scaffold(
        appBar: AppBar(
          surfaceTintColor: Colors.transparent,
          title: Text(
            'wordScramble.wordProgress'.tr(
              namedArgs: {
                'current': '${_currentWordIndex + 1}',
                'total': '${game.words.length}',
              },
            ),
            style: theme.textTheme.titleMedium?.copyWith(
              fontWeight: FontWeight.w800,
            ),
          ),
          actions: [
            Padding(
              padding: const EdgeInsets.only(right: AppSpacing.sm),
              child: Center(child: CefrBadge(level: game.cefrLevel)),
            ),
            if (feedback == null && game.timerSeconds > 0)
              Padding(
                padding: const EdgeInsets.only(right: AppSpacing.md),
                child: Center(
                  child: GameTimerPill(
                    key: _fx.clock,
                    timeLeft: _timeLeft,
                    total: game.timerSeconds,
                    frozen: _freezeLeft > 0,
                    freezeLeft: _freezeLeft,
                  ),
                ),
              ),
          ],
        ),
        body: ContentWidth(
          maxWidth: ContentWidth.reading,
          child: Column(
            children: [
              GameProgressBar(
                value: progressValue,
                height: 10,
                color: AppColorRoles.primary(isDark),
                padding: const EdgeInsets.fromLTRB(
                  AppSpacing.lg,
                  AppSpacing.xs,
                  AppSpacing.lg,
                  AppSpacing.sm,
                ),
              ),
              Expanded(
                child: SingleChildScrollView(
                  key: ValueKey((_currentWordIndex, feedback != null)),
                  padding: const EdgeInsets.fromLTRB(
                    AppSpacing.lg,
                    AppSpacing.xs,
                    AppSpacing.lg,
                    AppSpacing.xl,
                  ),
                  child: feedback == null
                      ? _buildPuzzle(context, game)
                      : _buildFeedbackView(context, feedback),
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

  Widget _buildFeedbackView(BuildContext context, ScrambleWordReview feedback) {
    final earnedXp = _word.xpValue * _scoreMultiplier;
    return Column(
      children: [
        if (!_isPractice && feedback.verdict == AnswerVerdict.correct)
          Padding(
            padding: const EdgeInsets.only(bottom: AppSpacing.md),
            child: _XpPopup(text: '+$earnedXp XP'),
          ),
        Semantics(
          liveRegion: true,
          child: feedback.buildFeedback(
            consecutiveCorrect: _consecutiveCorrect,
            eventId: '${_game!.sessionId}:$_currentWordIndex',
            trailing: GameWordAudioButton(
              audio: _audio,
              word: feedback.word.word,
            ),
          ),
        ),
        if (_rescuedIds.contains(feedback.word.wordId))
          Padding(
            padding: const EdgeInsets.only(top: AppSpacing.md),
            child: ActivePowerUpBadge(
              itemType: ShopItemEntity.effectSkipToken,
              label: 'wordScramble.skipTokenApplied'.tr(),
            ),
          ),
      ],
    );
  }

  Widget _levelChip(String level, ThemeData theme) {
    final selected = _selectedLevel == level;
    final colors = CefrBadge.colorsForLevel(level, theme);
    final ink = selected && !_loading ? colors.onSolid : colors.foreground;
    return ChoiceChip(
      label: Text(level),
      labelStyle: TextStyle(color: ink, fontWeight: FontWeight.w700),
      checkmarkColor: ink,
      backgroundColor: colors.background,
      disabledColor: colors.background,
      selectedColor: colors.foreground,
      selected: selected,
      onSelected: _loading
          ? null
          : (_) => setState(() {
              _selectedLevel = level;
              _loadFailed = false;
            }),
    );
  }

  Widget _buildSetup(BuildContext context) {
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;
    final primary = AppColorRoles.primary(isDark);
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
              Container(
                padding: const EdgeInsets.all(AppSpacing.xl),
                decoration: BoxDecoration(
                  color: isDark
                      ? theme.colorScheme.surfaceContainerLow
                      : theme.colorScheme.surface,
                  borderRadius: BorderRadius.circular(AppRadius.xl),
                  border: Border.all(color: theme.colorScheme.outlineVariant),
                  boxShadow: AppShadows.card(theme),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Container(
                      width: 64,
                      height: 64,
                      decoration: BoxDecoration(
                        color: primary.withValues(alpha: 0.14),
                        borderRadius: BorderRadius.circular(AppRadius.lg),
                      ),
                      child: Icon(
                        GameType.wordScramble.icon,
                        size: 36,
                        color: primary,
                      ),
                    ),
                    const SizedBox(height: AppSpacing.lg),
                    if (widget.unitId != null) ...[
                      Text(
                        'unitRewards.game'.tr(),
                        style: theme.textTheme.headlineSmall?.copyWith(
                          fontWeight: FontWeight.w800,
                        ),
                      ),
                      const SizedBox(height: AppSpacing.sm),
                      Text(
                        'unitRewards.rules'.tr(),
                        style: theme.textTheme.bodyLarge,
                      ),
                    ] else ...[
                      Text(
                        'wordScramble.chooseLevel'.tr(),
                        style: theme.textTheme.headlineSmall?.copyWith(
                          fontWeight: FontWeight.w800,
                        ),
                      ),
                      const SizedBox(height: AppSpacing.sm),
                      Text(
                        'wordScramble.roundDescription'.tr(
                          namedArgs: {'count': '$_wordCount'},
                        ),
                        style: theme.textTheme.bodyMedium?.copyWith(
                          color: theme.colorScheme.onSurfaceVariant,
                        ),
                      ),
                      const SizedBox(height: AppSpacing.lg),
                      Wrap(
                        spacing: AppSpacing.sm,
                        runSpacing: AppSpacing.sm,
                        children: [
                          for (final level in _levels)
                            _levelChip(level, theme),
                        ],
                      ),
                      const SizedBox(height: AppSpacing.sm),
                      Semantics(
                        liveRegion: true,
                        child: Text(
                          'course.difficulty.$difficulty'.tr(),
                          style: theme.textTheme.bodyMedium?.copyWith(
                            color: primary,
                            fontWeight: FontWeight.w600,
                          ),
                        ),
                      ),
                    ],
                  ],
                ),
              ),
              const SizedBox(height: AppSpacing.xl),
              if (_loadFailed)
                Padding(
                  padding: const EdgeInsets.only(bottom: AppSpacing.md),
                  child: Text(
                    'games.loadFailed'.tr(),
                    style: TextStyle(color: theme.colorScheme.error),
                  ),
                ),
              SizedBox(
                height: 52,
                child: FilledButton(
                  onPressed: _loading ? null : _startGame,
                  style: FilledButton.styleFrom(
                    minimumSize: const Size(kMinTapTarget, 52),
                    shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(AppRadius.md),
                    ),
                  ),
                  child: _loading
                      ? const SizedBox.square(
                          dimension: 20,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      : Text(
                          'wordScramble.startButton'.tr(),
                          style: theme.textTheme.titleMedium?.copyWith(
                            fontWeight: FontWeight.w800,
                            color: AppColors.textInverted,
                          ),
                        ),
                ),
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
    final isDark = theme.brightness == Brightness.dark;
    final primary = AppColorRoles.primary(isDark);
    final filledCount = _answerSlots.where((s) => s != null).length;

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        if (!_isPractice)
          GamePowerUpTray(
            feedback: _fx,
            key: ValueKey(_currentWordIndex),
            availableTypes: gamePowerUpsFor(GameType.wordScramble),
            onUse: _onPowerUpUsed,
            gameSessionId: game.sessionId,
            gameItemId: _word.wordId,
            scrambleSlots: List.unmodifiable(_answerSlots),
            enabled:
                !_isFinishing &&
                !_usingPowerUp &&
                !_exitDialogOpen &&
                !_checking &&
                !_resolving,
            disabledTypes: {
              if (game.timerSeconds <= 0) ...{
                ShopItemEntity.effectTimeFreeze,
                ShopItemEntity.effectExtraTime,
              },
              if (_translationReveal != null)
                ShopItemEntity.effectTranslateHint,
              if (_scoreMultiplier > 1) ShopItemEntity.effectScoreMultiplier,
              if (!_canRevealLetter) ShopItemEntity.effectRevealHint,
            },
            onUsePendingChanged: (pending) {
              if (mounted) setState(() => _pendingPowerUps += pending ? 1 : -1);
            },
          ),
        if (_scoreMultiplier > 1)
          Padding(
            padding: const EdgeInsets.only(top: AppSpacing.sm),
            child: Center(
              child: ActivePowerUpBadge(
                key: _fx.multiplier,
                itemType: ShopItemEntity.effectScoreMultiplier,
                label: 'games.fx.xpMultiplier'.tr(
                  namedArgs: {'multiplier': '$_scoreMultiplier'},
                ),
              ),
            ),
          ),
        const SizedBox(height: AppSpacing.md),

        // Main Puzzle Stage Card
        Container(
          padding: const EdgeInsets.all(AppSpacing.lg),
          decoration: BoxDecoration(
            color: isDark ? scheme.surfaceContainerLow : scheme.surface,
            borderRadius: BorderRadius.circular(AppRadius.xl),
            border: Border.all(
              color: _wrongArrangement
                  ? scheme.error.withValues(alpha: 0.65)
                  : scheme.outlineVariant.withValues(alpha: isDark ? 0.5 : 0.8),
              width: _wrongArrangement ? 1.5 : 1,
            ),
            boxShadow: AppShadows.card(theme),
          ),
          child: Column(
            children: [
              _HintCard(word: _word, showHint: _showHint),
              if (_translationReveal != null)
                Padding(
                  padding: EdgeInsets.only(
                    top: _showHint && _word.hint.isNotEmpty ? AppSpacing.sm : 0,
                    bottom: AppSpacing.sm,
                  ),
                  child: _TranslationBanner(
                    key: _fx.translation,
                    text: _translationReveal!,
                  ),
                ),
              if ((_showHint && _word.hint.isNotEmpty) ||
                  _translationReveal != null)
                const SizedBox(height: AppSpacing.md),

              Row(
                mainAxisAlignment: MainAxisAlignment.center,
                children: [
                  Flexible(
                    child: Text(
                      'wordScramble.yourAnswerLabel'.tr(),
                      style: theme.textTheme.labelLarge?.copyWith(
                        fontWeight: FontWeight.w700,
                        color: scheme.onSurfaceVariant,
                      ),
                    ),
                  ),
                  const SizedBox(width: AppSpacing.sm),
                  Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: AppSpacing.sm,
                      vertical: 2,
                    ),
                    decoration: BoxDecoration(
                      color: primary.withValues(alpha: 0.12),
                      borderRadius: AppRadius.pillAll,
                    ),
                    child: Text(
                      '$filledCount/${_answerSlots.length}',
                      style: theme.textTheme.labelSmall?.copyWith(
                        fontWeight: FontWeight.w800,
                        color: primary,
                      ),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: AppSpacing.md),

              // Answer Slots
              Wrap(
                alignment: WrapAlignment.center,
                spacing: AppSpacing.xs,
                runSpacing: AppSpacing.sm,
                children: [
                  for (var i = 0; i < _answerSlots.length; i++)
                    _AnswerSlotTile(
                      key: i == _lastRevealedSlot ? _fx.answer : null,
                      letter: _answerSlots[i],
                      isLocked: _lockedSlots.contains(i),
                      isWrong: _wrongArrangement && !_lockedSlots.contains(i),
                      onTap:
                          _usingPowerUp ||
                              _resolving ||
                              _answerSlots[i] == null ||
                              _lockedSlots.contains(i)
                          ? null
                          : () => _tapSlot(i),
                    ),
                ],
              ),

              if (_checking) ...[
                const SizedBox(height: AppSpacing.md),
                const SizedBox(
                  width: 20,
                  height: 20,
                  child: CircularProgressIndicator(strokeWidth: 2),
                ),
              ],

              if (_wrongArrangement) ...[
                const SizedBox(height: AppSpacing.md),
                Semantics(
                  liveRegion: true,
                  child: Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: AppSpacing.md,
                      vertical: AppSpacing.sm,
                    ),
                    decoration: BoxDecoration(
                      color: scheme.errorContainer.withValues(alpha: 0.6),
                      borderRadius: BorderRadius.circular(AppRadius.md),
                    ),
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        FxNudge(
                          eventId:
                              '${_game!.sessionId}:$_currentWordIndex:$_wrongAttempts',
                          animateInitial: true,
                          child: Icon(
                            Icons.error_outline_rounded,
                            size: AppSpacing.lg,
                            color: scheme.error,
                          ),
                        ),
                        const SizedBox(width: AppSpacing.xs),
                        Flexible(
                          child: Text(
                            'wordScramble.tryAgain'.tr(),
                            textAlign: TextAlign.center,
                            style: theme.textTheme.bodySmall?.copyWith(
                              color: scheme.error,
                              fontWeight: FontWeight.w700,
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
                const SizedBox(height: AppSpacing.xs),
                TextButton.icon(
                  onPressed: _usingPowerUp || _resolving || _checking
                      ? null
                      : () => setState(_resetUnlockedLetters),
                  icon: const Icon(Icons.refresh_rounded, size: 18),
                  label: Text('wordScramble.clearLetters'.tr()),
                ),
              ],
            ],
          ),
        ),

        const SizedBox(height: AppSpacing.lg),

        // Available Letter Tiles Deck
        Container(
          padding: const EdgeInsets.symmetric(
            horizontal: AppSpacing.md,
            vertical: AppSpacing.lg,
          ),
          decoration: BoxDecoration(
            color: isDark
                ? scheme.surfaceContainerLowest
                : scheme.surfaceContainerLow,
            borderRadius: BorderRadius.circular(AppRadius.xl),
            border: Border.all(
              color: scheme.outlineVariant.withValues(
                alpha: isDark ? 0.4 : 0.6,
              ),
            ),
          ),
          child: Column(
            children: [
              Text(
                'wordScramble.availableLettersLabel'.tr(),
                style: theme.textTheme.labelLarge?.copyWith(
                  fontWeight: FontWeight.w700,
                  color: scheme.onSurfaceVariant,
                ),
              ),
              const SizedBox(height: AppSpacing.md),
              Wrap(
                alignment: WrapAlignment.center,
                children: [
                  for (var i = 0; i < _poolLetters.length; i++)
                    if (_poolLetters[i].isEmpty)
                      Container(
                        width: 48,
                        height: 54,
                        margin: const EdgeInsets.all(AppSpacing.xs),
                        decoration: BoxDecoration(
                          color: scheme.surfaceContainerHighest.withValues(
                            alpha: 0.35,
                          ),
                          borderRadius: BorderRadius.circular(AppRadius.md),
                          border: Border.all(
                            color: scheme.outlineVariant.withValues(alpha: 0.4),
                          ),
                        ),
                      )
                    else
                      LetterTile(
                        key: ValueKey('pool_${i}_${_poolLetters[i]}'),
                        letter: _poolLetters[i],
                        onTap: _usingPowerUp || _resolving
                            ? null
                            : () => _tapPool(i),
                      ),
                ],
              ),
            ],
          ),
        ),

        const SizedBox(height: AppSpacing.lg),

        // Bottom Controls (Hint & Skip)
        Wrap(
          alignment: WrapAlignment.center,
          crossAxisAlignment: WrapCrossAlignment.center,
          spacing: AppSpacing.md,
          runSpacing: AppSpacing.sm,
          children: [
            OutlinedButton.icon(
              onPressed:
                  _usingPowerUp || _resolving || _word.hint.trim().isEmpty
                  ? null
                  : () => setState(() {
                      _showHint = !_showHint;
                      _usedHint = true;
                    }),
              style: OutlinedButton.styleFrom(
                minimumSize: const Size(124, kMinTapTarget),
                backgroundColor: _showHint
                    ? AppColors.accentYellow.withValues(alpha: 0.16)
                    : null,
                side: BorderSide(
                  color: _showHint
                      ? AppColors.warningDark
                      : scheme.outlineVariant,
                  width: 1.5,
                ),
                shape: RoundedRectangleBorder(borderRadius: AppRadius.pillAll),
              ),
              icon: Icon(
                _showHint
                    ? Icons.lightbulb_rounded
                    : Icons.lightbulb_outline_rounded,
                size: 18,
                color: _showHint ? AppColors.warningDark : primary,
              ),
              label: Text(
                'wordScramble.hintButton'.tr(),
                style: TextStyle(
                  fontWeight: FontWeight.w700,
                  color: _showHint ? scheme.onSurface : primary,
                ),
              ),
            ),
            TextButton(
              onPressed: _usingPowerUp || _resolving || _checking
                  ? null
                  : () => _resolveWord(AnswerVerdict.skipped),
              style: TextButton.styleFrom(
                minimumSize: const Size(96, kMinTapTarget),
                shape: RoundedRectangleBorder(borderRadius: AppRadius.pillAll),
              ),
              child: Text(
                'wordScramble.skipButton'.tr(),
                style: const TextStyle(fontWeight: FontWeight.w700),
              ),
            ),
          ],
        ),
      ],
    );
  }
}

class _AnswerSlotTile extends StatelessWidget {
  final String? letter;
  final bool isLocked;
  final bool isWrong;
  final VoidCallback? onTap;

  const _AnswerSlotTile({
    super.key,
    required this.letter,
    required this.isLocked,
    required this.isWrong,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final isDark = theme.brightness == Brightness.dark;
    final primary = AppColorRoles.primary(isDark);
    final filled = letter != null && letter!.isNotEmpty;
    final gold = isDark ? const Color(0xFFFBBF24) : const Color(0xFFD97706);

    final Color bg;
    final Color border;
    final Color textColor;
    if (isWrong) {
      bg = scheme.errorContainer;
      border = scheme.error;
      textColor = scheme.onErrorContainer;
    } else if (isLocked) {
      bg = gold.withValues(alpha: isDark ? 0.22 : 0.14);
      border = gold;
      textColor = isDark ? const Color(0xFFFFE9A8) : const Color(0xFF78350F);
    } else if (filled) {
      bg = primary.withValues(alpha: isDark ? 0.20 : 0.10);
      border = primary;
      textColor = scheme.onSurface;
    } else {
      bg = isDark
          ? scheme.surfaceContainerHighest.withValues(alpha: 0.45)
          : scheme.surfaceContainerLowest;
      border = scheme.outlineVariant;
      textColor = scheme.onSurface;
    }

    return Material(
      color: Colors.transparent,
      child: InkWell(
        borderRadius: BorderRadius.circular(AppRadius.md),
        onTap: onTap,
        child: AnimatedContainer(
          duration: FxPolicy.reduced(context)
              ? Duration.zero
              : const Duration(milliseconds: 160),
          width: 48,
          height: 54,
          decoration: BoxDecoration(
            color: bg,
            borderRadius: BorderRadius.circular(AppRadius.md),
            border: Border.all(
              color: border,
              width: filled || isLocked || isWrong ? 2 : 1.5,
            ),
            boxShadow: filled && !isWrong
                ? [
                    BoxShadow(
                      color: (isLocked ? gold : primary).withValues(alpha: 0.2),
                      blurRadius: 0,
                      offset: const Offset(0, 2),
                    ),
                  ]
                : const [],
          ),
          child: Stack(
            children: [
              Center(
                child: filled
                    ? Text(
                        letter!,
                        style: theme.textTheme.titleMedium?.copyWith(
                          fontSize: 18,
                          fontWeight: FontWeight.w800,
                          color: textColor,
                        ),
                      )
                    : Container(
                        width: 16,
                        height: 2,
                        margin: const EdgeInsets.only(top: 18),
                        decoration: BoxDecoration(
                          color: scheme.outlineVariant,
                          borderRadius: AppRadius.pillAll,
                        ),
                      ),
              ),
              if (isLocked)
                Positioned(
                  right: 3,
                  top: 3,
                  child: Icon(Icons.lock_rounded, size: 11, color: gold),
                ),
            ],
          ),
        ),
      ),
    );
  }
}

class _TranslationBanner extends StatelessWidget {
  final String text;
  const _TranslationBanner({super.key, required this.text});

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final accent = AppColorRoles.primary(isDark);
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(AppSpacing.md),
      decoration: BoxDecoration(
        color: accent.withValues(alpha: isDark ? 0.16 : 0.10),
        borderRadius: BorderRadius.circular(AppRadius.md),
        border: Border.all(color: accent.withValues(alpha: 0.4)),
      ),
      child: Row(
        children: [
          Icon(Icons.translate_rounded, size: 16, color: accent),
          const SizedBox(width: AppSpacing.sm),
          Expanded(
            child: Text(
              text,
              style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                fontWeight: FontWeight.w600,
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
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final status = context.status;
    return AnimatedSize(
      duration: const Duration(milliseconds: 220),
      curve: Curves.easeOutCubic,
      child: showHint && word.hint.isNotEmpty
          ? Container(
              width: double.infinity,
              padding: const EdgeInsets.all(AppSpacing.md),
              decoration: BoxDecoration(
                color: status.warningContainer,
                borderRadius: BorderRadius.circular(AppRadius.md),
                border: Border.all(
                  color: status.warning.withValues(alpha: isDark ? 0.6 : 0.8),
                ),
              ),
              child: Row(
                children: [
                  Icon(
                    Icons.lightbulb_rounded,
                    size: 18,
                    color: status.warning,
                  ),
                  const SizedBox(width: AppSpacing.sm),
                  Expanded(
                    child: Text(
                      word.hint,
                      style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                        color: status.onWarningContainer,
                        fontWeight: FontWeight.w600,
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
    final disableAnimations =
        MediaQuery.maybeDisableAnimationsOf(context) ?? false;
    final pill = Container(
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.lg,
        vertical: AppSpacing.sm,
      ),
      decoration: BoxDecoration(
        color: AppColors.greenSuccess,
        borderRadius: AppRadius.pillAll,
        boxShadow: [
          BoxShadow(
            color: AppColors.greenSuccess.withValues(alpha: 0.3),
            blurRadius: 10,
            offset: const Offset(0, 3),
          ),
        ],
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          const Icon(
            Icons.bolt_rounded,
            size: 18,
            color: AppColors.surfaceLight,
          ),
          const SizedBox(width: 4),
          Text(
            text,
            style: Theme.of(context).textTheme.bodyMedium?.copyWith(
              color: AppColors.surfaceLight,
              fontWeight: FontWeight.w800,
            ),
          ),
        ],
      ),
    );
    if (disableAnimations) return pill;
    return TweenAnimationBuilder<double>(
      tween: Tween(begin: 0.84, end: 1.0),
      duration: const Duration(milliseconds: 280),
      curve: Curves.easeOutBack,
      builder: (_, scale, child) => Transform.scale(scale: scale, child: child),
      child: pill,
    );
  }
}
