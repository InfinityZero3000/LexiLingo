import 'package:lexilingo_app/core/error/user_error_text.dart';
import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:lexilingo_app/features/mistakes/data/mistake_notebook_repository.dart';
import 'package:lexilingo_app/features/mistakes/domain/mistake_notebook_entry.dart';

import '../../data/repositories/news_repository.dart';
import '../../domain/entities/news_entities.dart';
import 'package:lexilingo_app/core/state/reset_epoch.dart';

/// State management for News Reading feature.
///
/// Phase 2: News Reading.
class NewsProvider extends ChangeNotifier with ResetEpoch {
  final NewsRepository _repository;
  final MistakeNotebookRepository _mistakeRepository;

  NewsProvider({
    NewsRepository? repository,
    MistakeNotebookRepository? mistakeRepository,
  }) : _repository = repository ?? NewsRepository(),
       _mistakeRepository =
           mistakeRepository ?? const MistakeNotebookRepository();

  // ── State ──
  List<NewsArticle> _articles = [];
  List<NewsCategory> _categories = [];
  NewsQuiz? _currentQuiz;
  String? _currentQuizArticleId;
  NewsArticle? _currentQuizArticle;
  bool _isLoading = false;
  bool _isLoadingQuiz = false;
  String? _error;
  String _selectedCategory = 'general';
  String? _selectedLevel;
  int _currentPage = 0;
  int _articleRequest = 0;
  String? _query;

  // Quiz state
  Map<int, int> _answers = {}; // questionId → selectedIndex
  bool _quizSubmitted = false;
  bool _isSubmittingQuiz = false;
  int _quizScore = 0;
  int _quizXpAwarded = 0;
  int _quizGeneration = 0;
  String? _quizError;

  // ── Getters ──
  List<NewsArticle> get articles => _articles;
  List<NewsCategory> get categories => _categories;
  NewsQuiz? get currentQuiz => _currentQuiz;
  bool get isLoading => _isLoading;
  bool get isLoadingQuiz => _isLoadingQuiz;
  String? get error => _error;
  String get selectedCategory => _selectedCategory;
  String? get selectedLevel => _selectedLevel;
  Map<int, int> get answers => _answers;
  bool get quizSubmitted => _quizSubmitted;

  bool get isSubmittingQuiz => _isSubmittingQuiz;
  String? get quizError => _quizError;

  /// Graded on the server: the quiz reaches the app without its answer key.
  int get quizScore => _quizSubmitted ? _quizScore : 0;

  int get quizTotal => _currentQuiz?.questions.length ?? 0;
  int get quizXpAwarded => _quizXpAwarded;

  // ── Actions ──

  /// Load articles for the selected category and level.
  Future<void> loadArticles({bool refresh = false}) {
    _query = null;
    return _loadPage(1, clear: refresh);
  }

  Future<void> _loadPage(int page, {bool clear = false}) async {
    final request = ++_articleRequest;
    final epoch = resetEpoch;
    bool current() => request == _articleRequest && !isStale(epoch);
    final query = _query;
    final category = query == null ? _selectedCategory : 'general';
    final level = query == null ? _selectedLevel : null;
    if (page == 1) _currentPage = 0;
    if (clear) _articles = [];
    _isLoading = true;
    _error = null;
    notifyListeners();

    try {
      final result = await _repository.getArticles(
        category: category,
        level: level,
        query: query,
        page: page,
      );
      if (!current()) return;
      _articles = page == 1 ? result : [..._articles, ...result];
      // Advance only when the page was accepted, so a retry cannot skip it.
      _currentPage = page;
    } catch (e) {
      if (current()) _error = userErrorText(e);
    } finally {
      if (current()) {
        _isLoading = false;
        notifyListeners();
      }
    }
  }

  /// Load available categories.
  Future<void> loadCategories() async {
    final epoch = resetEpoch;
    try {
      final categories = await _repository.getCategories();
      if (isStale(epoch)) return;
      _categories = categories;
      notifyListeners();
    } catch (e) {
      debugPrint('Failed to load categories: $e');
    }
  }

  /// Change selected category and reload.
  Future<void> selectCategory(String category) async {
    if (_query == null && _selectedCategory == category) return;
    _selectedCategory = category;
    await loadArticles(refresh: true);
  }

  /// Change selected CEFR level filter and reload.
  Future<void> selectLevel(String? level) async {
    if (_query == null && _selectedLevel == level) return;
    _selectedLevel = level;
    await loadArticles(refresh: true);
  }

  /// Search articles.
  Future<void> searchArticles(String query) async {
    if (query.length < 2) {
      if (_query != null) await loadArticles(refresh: true);
      return;
    }
    _query = query;
    await _loadPage(1, clear: true);
  }

  /// Load next page of articles.
  Future<void> loadMore() async {
    if (_isLoading) return;
    await _loadPage(_currentPage + 1);
  }

  // ── Quiz ──

  /// Load quiz for an article.
  Future<void> loadQuiz(String articleId, {NewsArticle? article}) async {
    final generation = ++_quizGeneration;
    _isLoadingQuiz = true;
    _currentQuiz = null;
    _currentQuizArticleId = articleId;
    _currentQuizArticle = article ?? _findArticle(articleId);
    _answers = {};
    _quizSubmitted = false;
    _isSubmittingQuiz = false;
    _quizScore = 0;
    _quizXpAwarded = 0;
    _quizError = null;
    notifyListeners();

    try {
      final quiz = await _repository.getQuiz(
        articleId,
        article: _currentQuizArticle,
      );
      // Closing the screen or opening another article's quiz while this was
      // in flight must not let the late answer overwrite the newer state.
      if (generation != _quizGeneration) return;
      _currentQuiz = quiz;
    } catch (e) {
      debugPrint('Failed to load quiz: $e');
    } finally {
      if (generation == _quizGeneration) {
        _isLoadingQuiz = false;
        notifyListeners();
      }
    }
  }

  /// Record answer for a quiz question.
  void answerQuestion(int questionId, int selectedIndex) {
    if (_quizSubmitted || _isSubmittingQuiz) return;
    final valid = _currentQuiz?.questions.any(
      (q) =>
          q.id == questionId &&
          selectedIndex >= 0 &&
          selectedIndex < q.options.length,
    );
    if (valid != true) return;
    _answers[questionId] = selectedIndex;
    notifyListeners();
  }

  /// Send the answers to be graded. The server holds the key, pays the XP
  /// (once per article) and records the skill evidence; the graded result is
  /// what reveals each right answer and explanation.
  Future<void> submitQuiz() async {
    final quiz = _currentQuiz;
    final generation = _quizGeneration;
    if (quiz == null || _quizSubmitted || _isSubmittingQuiz) return;
    if (quiz.questions.isEmpty ||
        !quiz.questions.every((q) => _answers.containsKey(q.id))) {
      return;
    }
    _isSubmittingQuiz = true;
    _quizError = null;
    notifyListeners();
    try {
      final graded = await _repository.completeQuiz(
        quizKey: quiz.quizKey,
        answers: Map.of(_answers),
        cefrLevel: _currentQuizArticle?.cefrLevel,
      );
      // Closing the screen or opening another quiz meanwhile wins.
      if (generation != _quizGeneration) return;
      final byId = {
        for (final r in (graded['results'] as List? ?? const []))
          if (r is Map) '${r['question_id']}': r,
      };
      // A replay may return different selections: the first graded answers win.
      for (final q in quiz.questions) {
        final row = byId['${q.id}'];
        if (row == null || !row.containsKey('selected_index')) continue;
        final selected = (row['selected_index'] as num?)?.toInt();
        if (selected != null && selected >= 0 && selected < q.options.length) {
          _answers[q.id] = selected;
        } else {
          _answers.remove(q.id);
        }
      }
      _currentQuiz = quiz.withQuestions([
        for (final q in quiz.questions)
          if (byId['${q.id}'] case final Map r)
            q.revealed(
              correctIndex: (r['correct_index'] as num?)?.toInt() ?? -1,
              explanation: r['explanation'] as String?,
            )
          else
            q,
      ]);
      _quizScore = (graded['score'] as num?)?.toInt() ?? 0;
      final replay = graded['already_completed'] == true;
      _quizXpAwarded = replay
          ? 0
          : (graded['xp_awarded'] as num?)?.toInt() ?? 0;
      _quizSubmitted = true;
      if (!replay) unawaited(_recordSubmittedMistakes());
    } catch (e) {
      if (generation == _quizGeneration) _quizError = userErrorText(e);
    } finally {
      if (generation == _quizGeneration) {
        _isSubmittingQuiz = false;
        notifyListeners();
      }
    }
  }

  /// Reset quiz state.
  void resetQuiz() {
    _clearQuiz();
    notifyListeners();
  }

  void _clearQuiz() {
    _quizGeneration++;
    _isLoadingQuiz = false;
    _currentQuiz = null;
    _currentQuizArticleId = null;
    _currentQuizArticle = null;
    _answers = {};
    _quizSubmitted = false;
    _isSubmittingQuiz = false;
    _quizScore = 0;
    _quizXpAwarded = 0;
    _quizError = null;
  }

  /// Clear all state.
  void clearError() {
    _error = null;
    notifyListeners();
  }

  /// Fetch full article content from the original URL.
  /// Returns the full text or null if scraping fails.
  Future<String?> loadFullContent(String articleUrl) async {
    try {
      return await _repository.getFullContent(articleUrl);
    } catch (e) {
      debugPrint('Failed to load full article content: $e');
      return null;
    }
  }

  NewsArticle? _findArticle(String articleId) {
    for (final article in _articles) {
      if (article.id == articleId) return article;
    }
    return null;
  }

  Future<void> _recordSubmittedMistakes() async {
    final epoch = resetEpoch;
    final answers = Map.of(_answers);
    final quiz = _currentQuiz;
    if (quiz == null) return;

    final article = _currentQuizArticle;
    final sourceId = article?.id ?? _currentQuizArticleId ?? 'news_quiz';
    final sourceTitle = article?.title ?? 'news_quiz';

    for (final question in quiz.questions) {
      if (!question.isGraded ||
          question.correctIndex >= question.options.length) {
        continue;
      }
      final selectedIndex = answers[question.id];
      if (selectedIndex == null || selectedIndex == question.correctIndex) {
        continue;
      }

      final selectedAnswer = _optionText(question.options, selectedIndex);
      final correctAnswer = _optionText(
        question.options,
        question.correctIndex,
      );

      // Each write replaces the notebook snapshot. Keep writes in order.
      if (epoch != resetEpoch) return;
      try {
        await _mistakeRepository.saveMistake(
          MistakeNotebookEntry(
            id: MistakeNotebookEntry.buildId(
              sourceType: 'news_quiz',
              sourceId: sourceId,
              questionId: '${question.id}:${question.question}',
            ),
            sourceType: 'news_quiz',
            sourceId: sourceId,
            sourceTitle: sourceTitle,
            question: question.question,
            selectedAnswer: selectedAnswer,
            correctAnswer: correctAnswer,
            explanation: question.explanation,
            skill: question.type.isEmpty ? 'reading' : question.type,
            createdAt: DateTime.now(),
          ),
        );
      } catch (e) {
        debugPrint('NewsProvider: could not save quiz mistake: $e');
      }
    }
  }

  String _optionText(List<String> options, int index) {
    if (index < 0 || index >= options.length) return '';
    return options[index];
  }

  void reset() {
    bumpResetEpoch();
    _articles = [];
    _categories = [];
    _clearQuiz();
    _isLoading = false;

    _error = null;
    _selectedCategory = 'general';
    _selectedLevel = null;
    _currentPage = 0;
    _query = null;

    notifyListeners();
  }

  @override
  void dispose() {
    _quizGeneration++;
    super.dispose();
  }
}
