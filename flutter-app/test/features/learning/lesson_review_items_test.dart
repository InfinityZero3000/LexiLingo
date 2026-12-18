import 'package:dartz/dartz.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/features/learning/domain/entities/answer_response.dart';
import 'package:lexilingo_app/features/learning/domain/entities/lesson_attempt.dart';
import 'package:lexilingo_app/features/learning/domain/entities/lesson_entity.dart';
import 'package:lexilingo_app/features/learning/domain/entities/lesson_review_item.dart';
import 'package:lexilingo_app/features/learning/domain/repositories/learning_repository.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/complete_lesson_usecase.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/get_course_roadmap_usecase.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/get_lesson_content_usecase.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/start_lesson_usecase.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/submit_answer_usecase.dart';
import 'package:lexilingo_app/features/learning/presentation/providers/learning_provider.dart';

Exercise _q(String id) => Exercise(
  id: id,
  type: ExerciseType.multipleChoice,
  uiType: 'multiple_choice',
  question: 'Question $id',
  options: const ['alpha', 'bravo'],
  correctAnswer: '',
);

class _Repo extends Fake implements LearningRepository {
  @override
  Future<Either<Failure, LessonAttempt>> startLesson(String lessonId) async {
    return Right(
      LessonAttempt(
        attemptId: 'a',
        lessonId: lessonId,
        startedAt: DateTime(2026),
        totalQuestions: 4,
        livesRemaining: 3,
        hintsAvailable: 3,
      ),
    );
  }

  @override
  Future<Either<Failure, LessonEntity>> getLessonContent(String id) async =>
      Right(
        LessonEntity(
          id: 'lesson',
          title: 'Review',
          outcome: 'x',
          orderIndex: 0,
          estimatedMinutes: 5,
          xpReward: 10,
          exercises: [_q('1'), _q('2'), _q('3'), _q('4')],
        ),
      );

  @override
  Future<Either<Failure, AnswerResponse>> submitAnswer({
    required String attemptId,
    required String questionId,
    required String questionType,
    required dynamic userAnswer,
    required int timeSpentMs,
    bool hintUsed = false,
    double? confidenceScore,
  }) async => Right(
    AnswerResponse(
      questionAttemptId: 'qa',
      isCorrect: userAnswer == 'bravo',
      correctAnswer: 'bravo',
      explanation: 'Because bravo.',
      xpEarned: 0,
      livesRemaining: 3,
      hintsRemaining: 3,
      currentScore: 0,
    ),
  );
}

void main() {
  test('review lists graded and skipped questions in exercise order', () async {
    final repo = _Repo();
    final provider = LearningProvider(
      startLessonUseCase: StartLessonUseCase(repository: repo),
      submitAnswerUseCase: SubmitAnswerUseCase(repository: repo),
      completeLessonUseCase: CompleteLessonUseCase(repository: repo),
      getCourseRoadmapUseCase: GetCourseRoadmapUseCase(repository: repo),
      getLessonContentUseCase: GetLessonContentUseCase(repository: repo),
    );
    addTearDown(provider.dispose);
    await provider.startLesson('course', 'lesson');
    expect(provider.reviewItems, isEmpty);
    await provider.submitAnswer('bravo');
    provider.nextExercise();
    await provider.submitAnswer('alpha');
    provider.nextExercise();
    provider.skipExercise();

    final items = provider.reviewItems;
    expect(items.map((item) => item.index), [0, 1, 2]);
    expect(items.map((item) => item.question), [
      'Question 1',
      'Question 2',
      'Question 3',
    ]);
    expect(items.map((item) => item.status), [
      LessonReviewStatus.correct,
      LessonReviewStatus.wrong,
      LessonReviewStatus.skipped,
    ]);
    expect(items[0].userAnswer, 'bravo');
    expect(items[1].userAnswer, 'alpha');
    expect(items[1].correctAnswer, 'bravo');
    expect(items[1].explanation, 'Because bravo.');
    expect(items[2].userAnswer, isEmpty);
    expect(items[2].correctAnswer, isNull);
    expect(items[2].explanation, isNull);
  });
}
