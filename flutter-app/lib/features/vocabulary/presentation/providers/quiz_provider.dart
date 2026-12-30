import 'review_card_loader.dart';
import 'package:uuid/uuid.dart';
import 'dart:math';
import 'package:lexilingo_app/core/l10n/ui_text.dart';

import 'package:flutter/foundation.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/quiz_question_entity.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/review_session_entity.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/vocabulary_item_entity.dart';
import 'package:lexilingo_app/features/vocabulary/domain/usecases/get_due_vocabulary_usecase.dart';
import 'package:lexilingo_app/features/vocabulary/domain/usecases/submit_review_usecase.dart';
import 'package:lexilingo_app/features/vocabulary/domain/repositories/vocabulary_repository.dart';

/// Tracks how a single word performed across its (up to two) quiz questions
/// so one aggregated FSRS review can be submitted per word.
class _WordProgress {
  final ReviewCardEntity card;
  final int questionCount;
  int answered = 0;
  int correct = 0;
  int timeSpentMs = 0;
  bool submitted = false;
  bool confirmed = false;
  bool failed = false;

  _WordProgress({required this.card, required this.questionCount});
}

/// Quiz Provider (Presentation Layer)
/// Drives the Quizlet-style multiple-choice review over FSRS-due words.
/// Generation is client-side; grading is mapped back to [ReviewQuality] and
/// submitted through the existing review endpoint so activity is logged and
/// the word is rescheduled by the backend FSRS scheduler.
class QuizProvider extends ChangeNotifier {
  static const int _defaultWordTarget = 10;
  static const int _optionsPerQuestion = 4;
  static const int _distractorPoolSize = 40;

  final GetDueVocabularyUseCase getDueVocabularyUseCase;
  final SubmitReviewUseCase submitReviewUseCase;
  final VocabularyRepository vocabularyRepository;

  QuizProvider({
    required this.getDueVocabularyUseCase,
    required this.submitReviewUseCase,
    required this.vocabularyRepository,
  });

  final Random _random = Random();

  bool _isLoading = false;
  UiText? _errorMessage;

  List<QuizQuestionEntity> _questions = [];
  int _currentIndex = 0;
  int? _selectedIndex;

  final Map<String, _WordProgress> _wordProgress = {};
  final List<Future<void>> _pendingSubmits = [];
  DateTime? _questionStartTime;
  DateTime? _startedAt;

  int _wordCount = 0;
  int? _deckSize;
  bool get completedDeck =>
      isComplete &&
      _deckSize == _wordCount &&
      _wordProgress.length == _wordCount &&
      _wordCount > 0 &&
      _wordProgress.values.every((word) => word.confirmed);
  int _totalXpEarned = 0;
  int _generation = 0;

  // Getters
  bool get isLoading => _isLoading;
  String? get errorMessage => _errorMessage?.resolve();
  bool get hasSession => _questions.isNotEmpty;
  int get totalQuestions => _questions.length;
  int get currentQuestionNumber => _currentIndex + 1;
  int get totalXpEarned => _totalXpEarned;

  QuizQuestionEntity? get currentQuestion =>
      _currentIndex < _questions.length ? _questions[_currentIndex] : null;

  int? get selectedIndex => _selectedIndex;
  bool get isAnswered => _selectedIndex != null;
  bool get isComplete => hasSession && _currentIndex >= _questions.length;

  double get progress =>
      _questions.isEmpty ? 0.0 : _currentIndex / _questions.length;

  /// Finished words whose result the server did not take; they stay due.
  int get unsavedCount => _wordProgress.values.where((w) => w.failed).length;

  /// Number of words whose every question was answered correctly.
  int get wordsMastered =>
      _wordProgress.values.where((w) => w.correct == w.questionCount).length;

  /// Load due words and build the question deck.
  Future<void> startQuizSession({int wordTarget = _defaultWordTarget}) async {
    _reset();
    final generation = _generation;
    _isLoading = true;
    _errorMessage = null;
    notifyListeners();

    try {
      final dueResult = await getDueVocabularyUseCase(
        GetDueVocabularyParams(limit: wordTarget * 2),
      );

      if (generation != _generation) return;
      await dueResult.fold(
        (failure) async {
          _errorMessage = UiText.failure(failure);
          _isLoading = false;
          notifyListeners();
        },
        (dueList) async {
          if (dueList.isEmpty) {
            _errorMessage = UiText.key('flashcard.nothingDueBody');
            _isLoading = false;
            notifyListeners();
            return;
          }

          final selected = dueList.take(wordTarget).toList();
          final cards = await loadReviewCards(vocabularyRepository, selected);
          if (generation != _generation) return;
          await _finalizeWithCards(cards);
        },
      );
    } catch (e) {
      if (generation != _generation) return;
      debugPrint('Unexpected vocabulary error: $e');
      _errorMessage = UiText.key('flashcard.unexpectedError');
      _isLoading = false;
      notifyListeners();
    }
  }

  /// Quiz the words inside a custom deck.
  Future<void> startDeckSession({
    required String deckId,
    int limit = _defaultWordTarget,
  }) async {
    _reset();
    final generation = _generation;
    _isLoading = true;
    _errorMessage = null;
    notifyListeners();

    try {
      final result = await vocabularyRepository.getDeckItems(deckId);
      if (generation != _generation) return;
      await result.fold(
        (failure) async {
          _errorMessage = UiText.failure(failure);
          _isLoading = false;
          notifyListeners();
        },
        (deckItems) async {
          if (deckItems.isEmpty) {
            _errorMessage = UiText.key('flashcard.noVocabularyInDeck');
            _isLoading = false;
            notifyListeners();
            return;
          }
          _deckSize = deckItems.length;
          final cards = await loadReviewCards(
            vocabularyRepository,
            deckItems.take(limit).toList(),
          );
          if (generation != _generation) return;
          await _finalizeWithCards(cards);
        },
      );
    } catch (e) {
      if (generation != _generation) return;
      debugPrint('Unexpected vocabulary error: $e');
      _errorMessage = UiText.key('flashcard.unexpectedError');
      _isLoading = false;
      notifyListeners();
    }
  }

  /// Quiz unsaved words of a topic (tag); a word joins the collection when
  /// its result is submitted.
  Future<void> startTopicSession({
    required String tag,
    int limit = _defaultWordTarget,
  }) async {
    _reset();
    final generation = _generation;
    _isLoading = true;
    _errorMessage = null;
    notifyListeners();

    try {
      final result = await vocabularyRepository.getStudyWords(
        tag: tag,
        limit: limit,
      );
      if (generation != _generation) return;
      await result.fold(
        (failure) async {
          _errorMessage = UiText.failure(failure);
          _isLoading = false;
          notifyListeners();
        },
        (items) async {
          if (items.isEmpty) {
            _errorMessage = UiText.key(
              'flashcard.noVocabularyForTopic',
              namedArgs: {'topic': tag},
            );
            _isLoading = false;
            notifyListeners();
            return;
          }
          await _finalizeWithCards(items.map(ReviewCardEntity.draft).toList());
        },
      );
    } catch (e) {
      if (generation != _generation) return;
      debugPrint('Unexpected vocabulary error: $e');
      _errorMessage = UiText.key('flashcard.unexpectedError');
      _isLoading = false;
      notifyListeners();
    }
  }

  /// Build the distractor pool and question deck from prepared cards, then
  /// publish the session (or an error when nothing usable was produced).
  Future<void> _finalizeWithCards(List<ReviewCardEntity> cards) async {
    if (cards.isEmpty) {
      _errorMessage = UiText.key('flashcard.loadFailed');
      _isLoading = false;
      notifyListeners();
      return;
    }

    final generation = _generation;
    final pool = await _loadDistractorPool(cards);
    if (generation != _generation) return;
    _buildQuestions(cards, pool);

    if (_questions.isEmpty) {
      _errorMessage = UiText.key('flashcard.quizNotEnough');
      _isLoading = false;
      notifyListeners();
      return;
    }

    _wordCount = cards.length;
    _startedAt = DateTime.now();
    _questionStartTime = DateTime.now();
    _isLoading = false;
    notifyListeners();
  }

  /// Master items used as wrong-answer choices. Falls back to the quiz cards
  /// themselves when the master list is unavailable.
  Future<List<VocabularyItemEntity>> _loadDistractorPool(
    List<ReviewCardEntity> cards,
  ) async {
    final pool = <String, VocabularyItemEntity>{
      for (final c in cards) c.vocabularyItem.id: c.vocabularyItem,
    };

    final result = await vocabularyRepository.getVocabularyItems(
      limit: _distractorPoolSize,
      difficultyLevel: cards.first.vocabularyItem.difficultyLevel,
      excludeBasic: true,
    );
    result.fold(
      (failure) =>
          debugPrint('Quiz distractor pool failed: ${failure.message}'),
      (items) {
        for (final item in items) {
          pool[item.id] = item;
        }
      },
    );
    return pool.values.toList();
  }

  void _buildQuestions(
    List<ReviewCardEntity> cards,
    List<VocabularyItemEntity> pool,
  ) {
    final questions = <QuizQuestionEntity>[];

    for (final card in cards) {
      final built = <QuizQuestionEntity>[];
      final termToMeaning = _buildQuestion(
        card,
        pool,
        QuizDirection.termToMeaning,
      );
      if (termToMeaning != null) built.add(termToMeaning);
      final meaningToTerm = _buildQuestion(
        card,
        pool,
        QuizDirection.meaningToTerm,
      );
      if (meaningToTerm != null) built.add(meaningToTerm);

      if (built.isNotEmpty) {
        _wordProgress[card.userVocabulary.id] = _WordProgress(
          card: card,
          questionCount: built.length,
        );
        questions.addAll(built);
      }
    }

    _questions = _interleave(questions);
  }

  QuizQuestionEntity? _buildQuestion(
    ReviewCardEntity card,
    List<VocabularyItemEntity> pool,
    QuizDirection direction,
  ) {
    final item = card.vocabularyItem;
    final correctWord = item.word.trim();
    final correctMeaning = _meaningOf(item);
    if (correctWord.isEmpty || correctMeaning.isEmpty) return null;

    final String prompt;
    final String correctText;
    final List<String> distractorSource;

    if (direction == QuizDirection.termToMeaning) {
      prompt = correctWord;
      correctText = correctMeaning;
      distractorSource = pool
          .where((p) => p.id != item.id)
          .map(_meaningOf)
          .where((m) => m.isNotEmpty && m != correctMeaning)
          .toList();
    } else {
      prompt = correctMeaning;
      correctText = correctWord;
      distractorSource = pool
          .where((p) => p.id != item.id)
          .map((p) => p.word.trim())
          .where((w) => w.isNotEmpty && w != correctWord)
          .toList();
    }

    final distractors = _pickDistinct(
      distractorSource,
      _optionsPerQuestion - 1,
    );
    if (distractors.isEmpty) return null; // need at least one wrong choice

    final options = <QuizOption>[
      QuizOption(text: correctText, isCorrect: true),
      ...distractors.map((d) => QuizOption(text: d, isCorrect: false)),
    ]..shuffle(_random);

    return QuizQuestionEntity(
      card: card,
      direction: direction,
      prompt: prompt,
      options: options,
    );
  }

  String _meaningOf(VocabularyItemEntity item) {
    final definition = item.definition.trim();
    return definition;
  }

  List<String> _pickDistinct(List<String> source, int count) {
    final unique = source.toSet().toList()..shuffle(_random);
    return unique.take(count).toList();
  }

  /// Words asked together: far enough apart that the answer isn't shown
  /// back-to-back, close enough that leaving early loses few finished answers.
  static const _wordsPerBlock = 3;

  /// Both questions of a block's words, then the next block.
  List<QuizQuestionEntity> _interleave(List<QuizQuestionEntity> questions) {
    final byWord = <String, List<QuizQuestionEntity>>{};
    for (final q in questions) {
      byWord.putIfAbsent(q.card.userVocabulary.id, () => []).add(q);
    }

    final words = byWord.values.toList();
    final result = <QuizQuestionEntity>[];
    for (var start = 0; start < words.length;) {
      // The last block takes the rest, so no word is left alone in one.
      final size = words.length - start < 2 * _wordsPerBlock
          ? words.length - start
          : _wordsPerBlock;
      final block = words.sublist(start, start + size);
      for (var round = 0; round < 2; round++) {
        for (final group in block) {
          if (round < group.length) result.add(group[round]);
        }
      }
      start += size;
    }
    return result;
  }

  /// Record the user's choice. UI feedback is shown immediately; the word's
  /// review is submitted in the background once all its questions are answered.
  void answer(int optionIndex) {
    if (_selectedIndex != null) return;
    final question = currentQuestion;
    if (question == null) return;

    _selectedIndex = optionIndex;
    final isCorrect = question.options[optionIndex].isCorrect;

    final progress = _wordProgress[question.card.userVocabulary.id];
    if (progress != null) {
      progress.answered++;
      if (isCorrect) progress.correct++;
      progress.timeSpentMs += _questionStartTime != null
          ? DateTime.now().difference(_questionStartTime!).inMilliseconds
          : 0;

      if (progress.answered >= progress.questionCount && !progress.submitted) {
        progress.submitted = true;
        _pendingSubmits.add(_submitWord(progress));
      }
    }

    notifyListeners();
  }

  /// Await any in-flight review submissions so the summary reflects all XP.
  Future<void> finishPending() async {
    if (_pendingSubmits.isEmpty) return;
    final submitted = List.of(_pendingSubmits);
    await Future.wait(submitted);
    _pendingSubmits.removeWhere(submitted.contains);
  }

  Future<void> _submitWord(_WordProgress progress) async {
    final generation = _generation;
    final quality = _qualityFor(progress);
    final result = await submitReviewUseCase(
      SubmitReviewParams(
        reviewId: const Uuid().v4(),
        userVocabularyId: progress.card.userVocabulary.id,
        quality: quality,
        timeSpentMs: progress.timeSpentMs,
      ),
    );
    result.fold(
      (failure) {
        progress.failed = true;
        debugPrint('Quiz review submit failed: ${failure.message}');
      },
      (review) {
        if (generation != _generation) return;
        progress.confirmed = true;
        _totalXpEarned += review.xpEarned;
      },
    );
  }

  ReviewQuality _qualityFor(_WordProgress progress) {
    if (progress.correct >= progress.questionCount) return ReviewQuality.easy;
    if (progress.correct > 0) return ReviewQuality.good;
    return ReviewQuality.incorrect;
  }

  /// Advance to the next question (or completion).
  void next() {
    if (_selectedIndex == null) return;
    _selectedIndex = null;
    _currentIndex++;
    _questionStartTime = DateTime.now();
    notifyListeners();
  }

  /// Build a session summary compatible with the shared complete screen.
  ReviewSessionEntity buildSummary() {
    return ReviewSessionEntity(
      cards: const [],
      startedAt: _startedAt ?? DateTime.now(),
      completedAt: DateTime.now(),
      totalCards: _wordCount,
      reviewedCards: _wordCount,
      correctCount: wordsMastered,
      totalXpEarned: _totalXpEarned,
    );
  }

  void clearError() {
    _errorMessage = null;
    notifyListeners();
  }

  void _reset() {
    _generation++;
    _questions = [];
    _currentIndex = 0;
    _selectedIndex = null;
    _wordProgress.clear();
    _pendingSubmits.clear();
    _questionStartTime = null;
    _startedAt = null;
    _wordCount = 0;
    _deckSize = null;
    _totalXpEarned = 0;
  }
}
