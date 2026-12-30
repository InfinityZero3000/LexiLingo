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
import 'package:lexilingo_app/features/learning/domain/entities/lesson_review_item.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/start_lesson_usecase.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/submit_answer_usecase.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/complete_lesson_usecase.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/get_course_roadmap_usecase.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/get_lesson_content_usecase.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/request_hint_usecase.dart';
import 'package:lexilingo_app/features/learning/domain/entities/lesson_hint.dart';
import 'package:lexilingo_app/features/learning/domain/entities/productive_feedback.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/get_productive_feedback_usecase.dart';
import 'package:lexilingo_app/core/state/reset_epoch.dart';

typedef SpokenGradeUploader =
    Future<void> Function({
      required String attemptId,
      required String questionId,
      required Uint8List audio,
    });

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
  final GetProductiveFeedbackUseCase? _getProductiveFeedbackUseCase;
  final SpokenGradeUploader? _spokenGradeUploader;
  final Map<int, Uint8List> _spokenAudio = {};

  LearningProvider({
    required StartLessonUseCase startLessonUseCase,
    required SubmitAnswerUseCase submitAnswerUseCase,
    required CompleteLessonUseCase completeLessonUseCase,
    required GetCourseRoadmapUseCase getCourseRoadmapUseCase,
    required GetLessonContentUseCase getLessonContentUseCase,
    RequestHintUseCase? requestHintUseCase,
    GetProductiveFeedbackUseCase? getProductiveFeedbackUseCase,
    SpokenGradeUploader? spokenGradeUploader,
  }) : _requestHintUseCase = requestHintUseCase,
       _getProductiveFeedbackUseCase = getProductiveFeedbackUseCase,
       _spokenGradeUploader = spokenGradeUploader,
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
  int _roadmapRequest = 0;

  CourseRoadmap? get courseRoadmap => _courseRoadmap;
  bool get isLoadingRoadmap => _isLoadingRoadmap;
  String? get roadmapError => _roadmapError;

  /// [refresh] keeps the current roadmap on screen while it reloads, so
  /// coming back from a lesson updates it in place instead of flashing a loader.
  Future<void> loadRoadmap(String courseId, {bool refresh = false}) async {
    _roadmapCourseId = courseId;
    final request = ++_roadmapRequest;
    final epoch = resetEpoch;
    _isLoadingRoadmap = !refresh || _courseRoadmap == null;
    _roadmapError = null;
    notifyListeners();

    final result = await _getCourseRoadmapUseCase(
      GetCourseRoadmapParams(courseId: courseId),
    );
    if (isStale(epoch) || request != _roadmapRequest) return;

    result.fold(
      (failure) {
        _roadmapError = userErrorText(failure);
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

  /// Exercises as they look once answered: lesson content carries no answer,
  /// the answer response does.
  Map<int, Exercise> _revealed = {};
  int _submitFailureCount = 0;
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
  bool _unlimitedHearts = false;
  int _outOfHeartsPromptCount = 0;
  int _hintsRemaining = 3;
  DateTime? _exerciseStartTime;
  LessonComplete? _lessonResult;
  int _lessonRequest = 0;

  /// Questions an earlier session already had graded, by position.
  Set<int> _gradedBefore = {};

  /// This session holds only part of the attempt's answers, so its own count
  /// is not the score; the server's is.
  bool get isResumedAttempt => _gradedBefore.isNotEmpty;

  /// The answer on screen is with the server and has no verdict yet.
  bool get isGradingCurrent => isCurrentAnswered && isCurrentCorrect == null;

  /// Ticks when an answer goes out. On its own, so the exercise is not redrawn
  /// as answered before it has a verdict.
  ValueListenable<int> get answersSent => _answersSent;
  final ValueNotifier<int> _answersSent = ValueNotifier(0);

  /// Nothing left to ask after the question on screen.
  bool get isLastExercise =>
      _nextOpenIndex(_currentExerciseIndex + 1) >= totalExercises;

  int _nextOpenIndex(int from) {
    var index = from;
    while (index < totalExercises && _gradedBefore.contains(index)) {
      index++;
    }
    return index;
  }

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
  bool get unlimitedHearts => _unlimitedHearts;
  static const int maxLives = 3;
  bool get isOutOfHearts => _currentAttempt != null && _livesRemaining <= 0;

  /// Bumps whenever an answer was refused for lack of hearts, so the screen
  /// can raise the out-of-hearts sheet again even though the count stayed 0.
  int get outOfHeartsPromptCount => _outOfHeartsPromptCount;

  /// Bumped when an answer could not be sent; the screen says so once.
  int get submitFailureCount => _submitFailureCount;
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
    return _revealed[_currentExerciseIndex] ??
        _currentLesson!.exercises[_currentExerciseIndex];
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

  List<LessonReviewItem> get reviewItems {
    final exercises = _currentLesson?.exercises;
    if (exercises == null) return const [];
    final items = <LessonReviewItem>[];
    for (var i = 0; i < exercises.length; i++) {
      final result = _answerResults[i];
      final answer = _userAnswers[i];
      if (result == null || answer == null) continue;
      final revealed = _revealed[i];
      final status = result
          ? LessonReviewStatus.correct
          : revealed == null
          ? LessonReviewStatus.skipped
          : LessonReviewStatus.wrong;
      items.add(
        LessonReviewItem(
          index: i,
          question: exercises[i].question,
          userAnswer: answer,
          status: status,
          correctAnswer: revealed?.correctAnswer,
          explanation: revealed?.explanation,
        ),
      );
    }
    return List.unmodifiable(items);
  }

  /// Only confirmed answers in this attempt. A gap includes resumed history.
  int get confirmedRun {
    var count = 0;
    for (
      var i = _currentExerciseIndex;
      i >= 0 && _answerResults[i] == true;
      i--
    ) {
      count++;
    }
    return count;
  }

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
    final request = ++_lessonRequest;
    bool stale() => isStale(epoch) || request != _lessonRequest;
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
      if (stale()) {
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
        _unlimitedHearts = attempt.unlimitedHearts;
        _hintsRemaining = attempt.hintsAvailable;
        trackContentInteraction(
          itemType: 'lesson',
          itemId: lessonId,
          action: 'start',
          source: 'learning_session',
        );

        final contentResult = await contentRequest;
        if (stale()) return;
        contentResult.fold(_applyBlockingFailure, (lesson) {
          if (lesson.exercises.isEmpty) {
            _isContentUnavailable = true;
            _error = 'content_unavailable';
          } else {
            _currentLesson = lesson;
          }
        });
      }

      // A resumed attempt has graded some questions already, and the server
      // answers each question once: asking one again returns the old verdict
      // whatever is picked now. Ask only the ones without a verdict.
      final answered = (attempt?.answeredQuestionIds ?? const <String>[])
          .toSet();
      final lesson = _currentLesson;
      _gradedBefore = {
        for (final (i, e) in (lesson?.exercises ?? const <Exercise>[]).indexed)
          if (answered.contains(e.id)) i,
      };
      final resumeAt = _nextOpenIndex(0);
      _currentExerciseIndex = resumeAt;
      _userAnswers = {};
      _draftAnswers = {};
      _answerResults = {};
      _answerResponses = {};
      _revealed = {};
      _hints = {};
      _spokenAudio.clear();
      _xpEarned = 0;
      _exerciseStartTime = DateTime.now();
      _isLoading = false;
      notifyListeners();
      if (lesson != null && resumeAt >= lesson.exercises.length) {
        unawaited(_completeLesson());
      }
    } catch (e) {
      if (stale()) return;
      _error = userErrorText(e);
      _isLoading = false;
      notifyListeners();
    }
  }

  Future<void> submitAnswer(String answer) async {
    if (_currentLesson == null || isCurrentAnswered) return;
    final exercise = currentExercise;
    final attempt = _currentAttempt;
    // Only the server holds the answer, so nothing can be graded without it.
    if (exercise == null || attempt == null) return;
    if (isOutOfHearts) {
      _outOfHeartsPromptCount++;
      notifyListeners();
      return;
    }

    // The request is awaited while Skip stays tappable, so the result must
    // land on the question it answers, not wherever the index has moved to.
    final index = _currentExerciseIndex;
    _userAnswers[index] = answer;
    final draft = _draftAnswers.remove(index);
    final timeSpentMs = _exerciseStartTime != null
        ? DateTime.now().difference(_exerciseStartTime!).inMilliseconds
        : 5000;
    _answersSent.value++;

    final epoch = resetEpoch;
    final result = await _submitAnswerUseCase(
      SubmitAnswerParams(
        attemptId: attempt.attemptId,
        questionId: exercise.id,
        questionType: _exerciseTypeToString(exercise.type),
        userAnswer: answer,
        timeSpentMs: timeSpentMs,
      ),
    );
    if (isStale(epoch)) return;

    result.fold(
      (failure) {
        _userAnswers.remove(index);
        if (failure is ConflictFailure && failure.message == outOfHeartsCode) {
          _livesRemaining = 0;
          _unlimitedHearts = false;
          _outOfHeartsPromptCount++;
          return;
        }
        // Not graded: give the answer back so it can be sent again.
        if (draft != null) _draftAnswers[index] = draft;
        _submitFailureCount++;
      },
      (response) {
        _answerResults[index] = response.isCorrect;
        _answerResponses[index] = response;
        _revealed[index] = exercise.revealed(
          correctAnswer:
              response.correctAnswer ?? (response.isCorrect ? answer : null),
          explanation: response.explanation,
        );
        _livesRemaining = response.livesRemaining;
        _hintsRemaining = response.hintsRemaining;
        _xpEarned += response.xpEarned;
        _uploadSpokenAudio(index, attempt.attemptId, exercise.id);
      },
    );
    notifyListeners();
  }

  void rememberSpokenAudio(Uint8List audio) {
    if (isCurrentAnswered) return;
    _spokenAudio[_currentExerciseIndex] = audio;
  }

  /// Fire and forget: the server only stores this grade, so a failure costs nothing.
  void _uploadSpokenAudio(int index, String attemptId, String questionId) {
    final audio = _spokenAudio.remove(index);
    final uploader = _spokenGradeUploader;
    if (audio == null || uploader == null) return;
    unawaited(
      uploader(
        attemptId: attemptId,
        questionId: questionId,
        audio: audio,
      ).catchError((Object _) {}),
    );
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
    _currentExerciseIndex = _nextOpenIndex(_currentExerciseIndex + 1);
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

  /// Premium was bought in the middle of the lesson; the server gives the hearts
  /// back with the next answer.
  void heartsUnlocked() {
    _livesRemaining = maxLives;
    _unlimitedHearts = true;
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

  static const _feedbackUiTypes = {
    'short_writing_answer',
    'speaking_repeat',
    'pronunciation_practice',
  };
  // Grading takes 3-25 s for writing and up to 50 s for read-aloud.
  static const feedbackRetries = 6;
  List<ProductiveFeedbackItem> _feedback = const [];
  String? _feedbackAttemptId;
  bool _feedbackOff = false;

  /// Notes on the writing and read-aloud answers of the attempt on screen.
  List<ProductiveFeedbackItem> get productiveFeedback => _feedback;

  /// Asks once per attempt, after completion. A still-pending grade is asked
  /// for again up to [feedbackRetries] times, [retryDelay] apart; one that
  /// never lands reads as unavailable. A 404 means the server has feedback
  /// switched off, so nothing more is asked this session.
  Future<void> loadProductiveFeedback({
    Duration retryDelay = const Duration(seconds: 10),
  }) async {
    final useCase = _getProductiveFeedbackUseCase;
    final attemptId = _currentAttempt?.attemptId;
    final lesson = _currentLesson;
    if (useCase == null ||
        attemptId == null ||
        lesson == null ||
        _feedbackOff ||
        _feedbackAttemptId == attemptId) {
      return;
    }
    final productive = lesson.exercises.any(
      (e) => _feedbackUiTypes.contains((e.uiType ?? '').toLowerCase()),
    );
    if (!productive) return;
    _feedbackAttemptId = attemptId;
    final epoch = resetEpoch;
    bool gone() => isStale(epoch) || _currentAttempt?.attemptId != attemptId;

    for (var tries = 0; tries <= feedbackRetries; tries++) {
      final result = await useCase(attemptId);
      if (gone()) return;
      final items = result.fold<List<ProductiveFeedbackItem>?>((failure) {
        if (failure is NotFoundFailure) _feedbackOff = true;
        return null;
      }, (items) => items);
      if (items == null) {
        if (_feedback.any((i) => i.isPending)) {
          _feedback = [
            for (final i in _feedback) i.isPending ? i.asUnavailable() : i,
          ];
          notifyListeners();
        }
        return;
      }
      final waiting = items.any((i) => i.isPending);
      final last = tries == feedbackRetries;
      _feedback = [
        for (final i in items)
          if (i.isPending && last) i.asUnavailable() else i,
      ];
      notifyListeners();
      if (!waiting) return;
      if (!last) {
        await Future<void>.delayed(retryDelay);
        if (gone()) return;
      }
    }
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
      // Only reachable when a known ui_type draws it. The server grades by its
      // own type and rejects a name it does not know.
      case ExerciseType.unknown:
        return 'multiple_choice';
    }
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
    _feedbackOff = false;
    clearLesson();
  }

  void clearLesson() {
    _currentLesson = null;
    _currentAttempt = null;
    _gradedBefore = {};
    _currentExerciseIndex = 0;
    _userAnswers = {};
    _draftAnswers = {};
    _answerResults = {};
    _answerResponses = {};
    _revealed = {};
    _hints = {};
    _feedback = const [];
    _feedbackAttemptId = null;
    _spokenAudio.clear();
    _xpEarned = 0;
    _livesRemaining = maxLives;
    _unlimitedHearts = false;
    _hintsRemaining = 3;
    _lessonResult = null;
    _error = null;
    _isContentUnavailable = false;
    _isLessonLocked = false;
    _completionFailed = false;
    notifyListeners();
  }
}
