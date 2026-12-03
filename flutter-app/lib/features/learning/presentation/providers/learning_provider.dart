import 'package:lexilingo_app/core/error/user_error_text.dart';
import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:lexilingo_app/core/services/analytics_service.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/core/services/rating_service.dart';
import 'package:lexilingo_app/features/learning/domain/entities/course_roadmap.dart';
import 'package:lexilingo_app/features/learning/domain/entities/lesson_attempt.dart';
import 'package:lexilingo_app/features/learning/domain/entities/answer_response.dart';
import 'package:lexilingo_app/features/learning/domain/entities/lesson_complete.dart';
import 'package:lexilingo_app/features/learning/domain/entities/lesson_entity.dart';
import 'package:lexilingo_app/features/learning/domain/services/speaking_answer_matcher.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/start_lesson_usecase.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/submit_answer_usecase.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/complete_lesson_usecase.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/get_course_roadmap_usecase.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/get_lesson_content_usecase.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/request_hint_usecase.dart';
import 'package:lexilingo_app/features/learning/domain/entities/lesson_hint.dart';
import 'package:lexilingo_app/core/state/reset_epoch.dart';

const String outOfHeartsCode = 'out_of_hearts';
const String noHintsLeftCode = 'no_hints_left';

enum HintOutcome { shown, noHintsLeft, failed }

/// Learning Provider - Manages learning sessions, roadmap, and lesson progress
class LearningProvider with ChangeNotifier, ResetEpoch {
  final StartLessonUseCase _startLessonUseCase;
  final SubmitAnswerUseCase _submitAnswerUseCase;
  final CompleteLessonUseCase _completeLessonUseCase;
  final GetCourseRoadmapUseCase _getCourseRoadmapUseCase;
  final GetLessonContentUseCase _getLessonContentUseCase;
  final RequestHintUseCase? _requestHintUseCase;

  LearningProvider({
    required StartLessonUseCase startLessonUseCase,
    required SubmitAnswerUseCase submitAnswerUseCase,
    required CompleteLessonUseCase completeLessonUseCase,
    required GetCourseRoadmapUseCase getCourseRoadmapUseCase,
    required GetLessonContentUseCase getLessonContentUseCase,
    RequestHintUseCase? requestHintUseCase,
  }) : _requestHintUseCase = requestHintUseCase,
       _startLessonUseCase = startLessonUseCase,
       _submitAnswerUseCase = submitAnswerUseCase,
       _completeLessonUseCase = completeLessonUseCase,
       _getCourseRoadmapUseCase = getCourseRoadmapUseCase,
       _getLessonContentUseCase = getLessonContentUseCase;

  // ROADMAP STATE
  CourseRoadmap? _courseRoadmap;
  bool _isLoadingRoadmap = false;
  String? _roadmapError;
  String? _roadmapCourseId;

  CourseRoadmap? get courseRoadmap => _courseRoadmap;
  bool get isLoadingRoadmap => _isLoadingRoadmap;
  String? get roadmapError => _roadmapError;

  /// [refresh] keeps the current roadmap on screen while it reloads, so
  /// coming back from a lesson updates it in place instead of flashing a loader.
  Future<void> loadRoadmap(String courseId, {bool refresh = false}) async {
    _roadmapCourseId = courseId;
    final epoch = resetEpoch;
    _isLoadingRoadmap = !refresh || _courseRoadmap == null;
    _roadmapError = null;
    notifyListeners();

    final result = await _getCourseRoadmapUseCase(
      GetCourseRoadmapParams(courseId: courseId),
    );
    if (isStale(epoch)) return;

    result.fold(
      (failure) {
        _roadmapError = failure.message;
        _isLoadingRoadmap = false;
      },
      (roadmap) {
        _courseRoadmap = roadmap;
        _isLoadingRoadmap = false;
      },
    );
    notifyListeners();
  }

  Future<void> refreshRoadmap() async {
    final courseId = _roadmapCourseId;
    if (courseId != null) await loadRoadmap(courseId, refresh: true);
  }

  // LESSON SESSION STATE
  LessonEntity? _currentLesson;
  LessonAttempt? _currentAttempt;
  int _currentExerciseIndex = 0;
  Map<int, String> _userAnswers = {};
  Map<int, String> _draftAnswers = {};
  Map<int, bool> _answerResults = {};
  Map<int, AnswerResponse> _answerResponses = {};
  // Keyed by exercise id: a hint stays with its question across Skip/back.
  Map<String, LessonHint> _hints = {};
  bool _isRequestingHint = false;
  bool _isLoading = false;
  String? _error;
  bool _isContentUnavailable = false;
  bool _isLessonLocked = false;
  String? _courseId;
  String? _lessonId;
  bool _completionFailed = false;
  bool _isCompleting = false;
  int _xpEarned = 0;
  int _livesRemaining = 3;
  int _outOfHeartsPromptCount = 0;
  int _hintsRemaining = 3;
  DateTime? _exerciseStartTime;
  LessonComplete? _lessonResult;

  LessonEntity? get currentLesson => _currentLesson;
  LessonAttempt? get currentAttempt => _currentAttempt;
  int get currentExerciseIndex => _currentExerciseIndex;
  int get totalExercises => _currentLesson?.exercises.length ?? 0;
  bool get isLoading => _isLoading;
  String? get error => _error;

  /// Backend rejected the lesson because it has no authored exercises —
  /// a content gap, not something a retry can fix.
  bool get isContentUnavailable => _isContentUnavailable;

  /// Backend refused the lesson because the previous one is not passed yet.
  bool get isLessonLocked => _isLessonLocked;

  /// The finished lesson's result never reached the server, so no XP is shown.
  bool get completionFailed => _completionFailed;
  bool get isCompleting => _isCompleting;
  int get xpEarned => _xpEarned;
  int get livesRemaining => _livesRemaining;
  static const int maxLives = 3;
  bool get isOutOfHearts => _currentAttempt != null && _livesRemaining <= 0;

  /// Bumps whenever an answer was refused for lack of hearts, so the screen
  /// can raise the out-of-hearts sheet again even though the count stayed 0.
  int get outOfHeartsPromptCount => _outOfHeartsPromptCount;
  int get hintsRemaining => _hintsRemaining;
  bool get isRequestingHint => _isRequestingHint;

  /// The hint already bought for the question on screen, if any.
  LessonHint? get currentHint {
    final id = currentExercise?.id;
    return id == null ? null : _hints[id];
  }

  /// The hint button shows only where the server can build a hint, before
  /// the question is answered, and when the app can reach the server.
  bool get canRequestHint =>
      _requestHintUseCase != null &&
      _currentAttempt != null &&
      currentExercise?.hintKind != null &&
      !isCurrentAnswered;
  LessonComplete? get lessonResult => _lessonResult;

  Exercise? get currentExercise {
    if (_currentLesson == null || _currentExerciseIndex >= totalExercises) {
      return null;
    }
    return _currentLesson!.exercises[_currentExerciseIndex];
  }

  bool get isCurrentAnswered => _userAnswers.containsKey(_currentExerciseIndex);
  String? get currentUserAnswer => _userAnswers[_currentExerciseIndex];
  String? get currentDraftAnswer => _draftAnswers[_currentExerciseIndex];
  bool get hasCurrentDraftAnswer =>
      currentDraftAnswer?.trim().isNotEmpty ?? false;
  bool? get isCurrentCorrect => _answerResults[_currentExerciseIndex];
  AnswerResponse? get currentAnswerResponse =>
      _answerResponses[_currentExerciseIndex];
  bool get isCompleted =>
      _currentLesson != null && _currentExerciseIndex >= totalExercises;
  int get score => _answerResults.values.where((result) => result).length;
  double get progress {
    if (totalExercises == 0) return 0;
    final done = _currentExerciseIndex + (isCurrentAnswered ? 1 : 0);
    return (done / totalExercises).clamp(0.0, 1.0);
  }

  void _applyBlockingFailure(Failure failure) {
    _error = userErrorText(failure);
    if (failure is ConflictFailure) {
      if (failure.message.toLowerCase().contains('locked')) {
        _isLessonLocked = true;
      } else {
        _isContentUnavailable = true;
      }
    }
  }

  Future<void> startLesson(String courseId, String lessonId) async {
    final epoch = resetEpoch;
    _courseId = courseId;
    _lessonId = lessonId;
    _isLoading = true;
    _error = null;
    _isContentUnavailable = false;
    _isLessonLocked = false;
    _completionFailed = false;
    _currentLesson = null;
    _currentAttempt = null;
    _lessonResult = null;
    notifyListeners();

    try {
      // Content is read-only and runs the same lock check as start, so both
      // requests go out together instead of paying two round trips in a row.
      final contentRequest = _getLessonContentUseCase(
        GetLessonContentParams(lessonId: lessonId),
      );
      final attemptResult = await _startLessonUseCase(
        StartLessonParams(lessonId: lessonId),
      );
      if (isStale(epoch)) {
        contentRequest.ignore();
        return;
      }
      final attempt = attemptResult.fold<LessonAttempt?>((failure) {
        _applyBlockingFailure(failure);
        return null;
      }, (attempt) => attempt);

      if (attempt == null) contentRequest.ignore();
      if (attempt != null) {
        _currentAttempt = attempt;
        _livesRemaining = attempt.livesRemaining;
        _hintsRemaining = attempt.hintsAvailable;
        trackContentInteraction(
          itemType: 'lesson',
          itemId: lessonId,
          action: 'start',
          source: 'learning_session',
        );

        final contentResult = await contentRequest;
        if (isStale(epoch)) return;
        contentResult.fold(_applyBlockingFailure, (lesson) {
          if (lesson.exercises.isEmpty) {
            _isContentUnavailable = true;
            _error = 'content_unavailable';
          } else {
            _currentLesson = lesson;
          }
        });
      }

      _currentExerciseIndex = 0;
      _userAnswers = {};
      _draftAnswers = {};
      _answerResults = {};
      _answerResponses = {};
      _hints = {};
      _xpEarned = 0;
      _exerciseStartTime = DateTime.now();
      _isLoading = false;
      notifyListeners();
    } catch (e) {
      if (isStale(epoch)) return;
      _error = userErrorText(e);
      _isLoading = false;
      notifyListeners();
    }
  }

  Future<void> submitAnswer(String answer) async {
    if (_currentLesson == null || isCurrentAnswered) return;
    final exercise = currentExercise;
    if (exercise == null) return;
    if (isOutOfHearts) {
      _outOfHeartsPromptCount++;
      notifyListeners();
      return;
    }

    // The request is awaited while Skip stays tappable, so the result must
    // land on the question it answers, not wherever the index has moved to.
    final index = _currentExerciseIndex;
    _userAnswers[index] = answer;
    _draftAnswers.remove(index);
    final timeSpentMs = _exerciseStartTime != null
        ? DateTime.now().difference(_exerciseStartTime!).inMilliseconds
        : 5000;

    final epoch = resetEpoch;
    if (_currentAttempt != null) {
      final result = await _submitAnswerUseCase(
        SubmitAnswerParams(
          attemptId: _currentAttempt!.attemptId,
          questionId: exercise.id,
          questionType: _exerciseTypeToString(exercise.type),
          userAnswer: answer,
          timeSpentMs: timeSpentMs,
        ),
      );
      if (isStale(epoch)) return;

      result.fold(
        (failure) {
          if (failure is ConflictFailure &&
              failure.message == outOfHeartsCode) {
            _userAnswers.remove(index);
            _livesRemaining = 0;
            _outOfHeartsPromptCount++;
            return;
          }
          final isCorrect = _checkAnswerLocally(exercise, answer);
          _answerResults[index] = isCorrect;
        },
        (response) {
          _answerResults[index] = response.isCorrect;
          _answerResponses[index] = response;
          _livesRemaining = response.livesRemaining;
          _hintsRemaining = response.hintsRemaining;
          _xpEarned += response.xpEarned;
        },
      );
    } else {
      final isCorrect = _checkAnswerLocally(exercise, answer);
      _answerResults[index] = isCorrect;
      if (!isCorrect) {
        _livesRemaining = (_livesRemaining - 1).clamp(0, maxLives);
      }
    }
    notifyListeners();
  }

  void updateDraftAnswer(String answer) {
    if (isCurrentAnswered) return;
    _setDraft(answer);
    notifyListeners();
  }

  /// A typed answer: the field holds its own text, so only empty/non-empty rebuilds.
  void updateTypedDraft(String answer) {
    if (isCurrentAnswered) return;
    final hadDraft = hasCurrentDraftAnswer;
    _setDraft(answer);
    if (hadDraft != hasCurrentDraftAnswer) notifyListeners();
  }

  void _setDraft(String answer) {
    if (answer.trim().isEmpty) {
      _draftAnswers.remove(_currentExerciseIndex);
    } else {
      _draftAnswers[_currentExerciseIndex] = answer;
    }
  }

  Future<void> submitCurrentDraftAnswer() async {
    final answer = currentDraftAnswer?.trim();
    if (answer == null || answer.isEmpty) return;
    await submitAnswer(answer);
  }

  void nextExercise() {
    if (_currentLesson == null || _currentExerciseIndex >= totalExercises) {
      return;
    }
    _currentExerciseIndex++;
    _exerciseStartTime = DateTime.now();
    if (_currentExerciseIndex >= totalExercises) {
      _completeLesson();
    }
    notifyListeners();
  }

  void skipExercise() {
    if (_currentLesson == null || _currentExerciseIndex >= totalExercises) {
      return;
    }
    // Skip after answering just moves on — overwriting the result would turn
    // a correct answer into a miss.
    if (isCurrentAnswered) return nextExercise();
    _userAnswers[_currentExerciseIndex] = '';
    _answerResults[_currentExerciseIndex] = false;
    nextExercise();
  }

  /// A refill was applied server-side to this attempt; play on with full hearts.
  void heartsRefilled() {
    _livesRemaining = maxLives;
    notifyListeners();
  }

  /// Spends one hint on the question on screen. Asking again is free.
  Future<HintOutcome> requestHint() async {
    final useCase = _requestHintUseCase;
    final attempt = _currentAttempt;
    final exercise = currentExercise;
    if (useCase == null || attempt == null || exercise == null) {
      return HintOutcome.failed;
    }
    if (_hints.containsKey(exercise.id)) return HintOutcome.shown;
    if (_isRequestingHint) return HintOutcome.failed;
    final epoch = resetEpoch;
    _isRequestingHint = true;
    notifyListeners();
    final result = await useCase(
      RequestHintParams(attemptId: attempt.attemptId, questionId: exercise.id),
    );
    if (isStale(epoch)) return HintOutcome.failed;
    _isRequestingHint = false;
    final outcome = result.fold(
      (failure) =>
          failure is ConflictFailure && failure.message == noHintsLeftCode
          ? HintOutcome.noHintsLeft
          : HintOutcome.failed,
      (hint) {
        _hints[exercise.id] = hint;
        _hintsRemaining = hint.hintsRemaining;
        return HintOutcome.shown;
      },
    );
    if (outcome == HintOutcome.noHintsLeft) _hintsRemaining = 0;
    notifyListeners();
    return outcome;
  }

  /// A Hint Pack was applied server-side to this attempt.
  void hintsRefilled(int hintsRemaining) {
    _hintsRemaining = hintsRemaining;
    notifyListeners();
  }

  Future<void> restartLesson() async {
    final lessonId = _lessonId;
    if (lessonId == null) return;
    await startLesson(_courseId ?? '', lessonId);
  }

  Future<void> _completeLesson() async {
    final attempt = _currentAttempt;
    if (attempt == null || _isCompleting) return;

    final epoch = resetEpoch;
    _isCompleting = true;
    _completionFailed = false;
    final result = await _completeLessonUseCase(
      CompleteLessonParams(attemptId: attempt.attemptId),
    );
    if (isStale(epoch)) return;
    _isCompleting = false;
    result.fold(
      (failure) {
        if (failure.message.toLowerCase().contains('already completed')) {
          return;
        }
        debugPrint('Complete lesson failed: ${failure.message}');
        _completionFailed = true;
      },
      (lessonComplete) {
        _lessonResult = lessonComplete;
        _xpEarned = lessonComplete.totalXpEarned;
        unawaited(RatingService.instance.onLessonCompleted());
      },
    );
    notifyListeners();
  }

  /// Re-sends the completion for the same attempt after a failed save.
  Future<void> retryCompletion() async {
    if (!_completionFailed) return;
    _completionFailed = false;
    notifyListeners();
    await _completeLesson();
  }

  bool _checkAnswerLocally(Exercise exercise, String answer) {
    final correctAnswer = exercise.correctAnswer.toLowerCase().trim();
    final userAnswer = answer.toLowerCase().trim();

    switch (exercise.type) {
      case ExerciseType.multipleChoice:
      case ExerciseType.trueFalse:
        return userAnswer == correctAnswer;
      case ExerciseType.fillInBlank:
        return _words(userAnswer) == _words(correctAnswer);
      case ExerciseType.translate:
        return _calculateSimilarity(userAnswer, correctAnswer) > 0.7;
      case ExerciseType.matching:
        return _normalizeMatchingAnswer(userAnswer) ==
            _normalizeMatchingAnswer(correctAnswer);
      case ExerciseType.reorder:
        return _words(userAnswer) == _words(correctAnswer);
      case ExerciseType.speaking:
        return SpeakingAnswerMatcher.evaluate(
          transcript: answer,
          target: exercise.correctAnswer,
        ).isApproved;
      default:
        return false;
    }
  }

  String _exerciseTypeToString(ExerciseType type) {
    switch (type) {
      case ExerciseType.multipleChoice:
        return 'multiple_choice';
      case ExerciseType.trueFalse:
        return 'true_false';
      case ExerciseType.fillInBlank:
        return 'fill_blank';
      case ExerciseType.translate:
        return 'translation';
      case ExerciseType.matching:
        return 'matching';
      case ExerciseType.reorder:
        return 'reorder';
      case ExerciseType.listening:
        return 'listening';
      case ExerciseType.speaking:
        return 'speaking';
    }
  }

  // The word bank has no punctuation, so reorder and typed answers compare on
  // words only — same rule as the backend's _normalize_answer.
  String _words(String text) => text
      .replaceAll(RegExp(r'[^\p{L}\p{N}_\s]', unicode: true), '')
      .split(RegExp(r'\s+'))
      .where((w) => w.isNotEmpty)
      .join(' ');

  String _normalizeMatchingAnswer(String answer) {
    final pairs =
        answer
            .split(',')
            .map(
              (part) => part.split(':').map((value) => value.trim()).toList(),
            )
            .where((parts) => parts.length == 2)
            .map((parts) => '${parts[0]}:${parts[1]}')
            .toList()
          ..sort();
    return pairs.join(',');
  }

  double _calculateSimilarity(String s1, String s2) {
    if (s1 == s2) return 1.0;
    if (s1.isEmpty || s2.isEmpty) return 0.0;
    final longer = s1.length > s2.length ? s1 : s2;
    final shorter = s1.length > s2.length ? s2 : s1;
    if (longer.isEmpty) return 1.0;
    return (longer.length - _editDistance(longer, shorter)) / longer.length;
  }

  int _editDistance(String s1, String s2) {
    final len1 = s1.length;
    final len2 = s2.length;
    final matrix = List.generate(len1 + 1, (i) => List.filled(len2 + 1, 0));
    for (int i = 0; i <= len1; i++) {
      matrix[i][0] = i;
    }
    for (int j = 0; j <= len2; j++) {
      matrix[0][j] = j;
    }
    for (int i = 1; i <= len1; i++) {
      for (int j = 1; j <= len2; j++) {
        final cost = s1[i - 1] == s2[j - 1] ? 0 : 1;
        matrix[i][j] = [
          matrix[i - 1][j] + 1,
          matrix[i][j - 1] + 1,
          matrix[i - 1][j - 1] + cost,
        ].reduce((a, b) => a < b ? a : b);
      }
    }
    return matrix[len1][len2];
  }

  void reset() {
    bumpResetEpoch();
    _courseRoadmap = null;
    _isLoadingRoadmap = false;
    _roadmapError = null;
    _roadmapCourseId = null;
    _courseId = null;
    _lessonId = null;
    _isLoading = false;
    _isCompleting = false;
    _outOfHeartsPromptCount = 0;
    _exerciseStartTime = null;
    clearLesson();
  }

  void clearLesson() {
    _currentLesson = null;
    _currentAttempt = null;
    _currentExerciseIndex = 0;
    _userAnswers = {};
    _draftAnswers = {};
    _answerResults = {};
    _answerResponses = {};
    _hints = {};
    _xpEarned = 0;
    _livesRemaining = maxLives;
    _hintsRemaining = 3;
    _lessonResult = null;
    _error = null;
    _isContentUnavailable = false;
    _isLessonLocked = false;
    _completionFailed = false;
    notifyListeners();
  }
}
