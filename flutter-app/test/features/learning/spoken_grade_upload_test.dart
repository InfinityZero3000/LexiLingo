import 'dart:typed_data';

import 'package:dartz/dartz.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/features/learning/domain/entities/answer_response.dart';
import 'package:lexilingo_app/features/learning/domain/entities/lesson_attempt.dart';
import 'package:lexilingo_app/features/learning/domain/entities/lesson_entity.dart';
import 'package:lexilingo_app/features/learning/domain/repositories/learning_repository.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/complete_lesson_usecase.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/get_course_roadmap_usecase.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/get_lesson_content_usecase.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/start_lesson_usecase.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/submit_answer_usecase.dart';
import 'package:lexilingo_app/features/learning/presentation/providers/learning_provider.dart';

class _Repo extends Fake implements LearningRepository {
  bool accept = true;

  @override
  Future<Either<Failure, LessonAttempt>> startLesson(String lessonId) async =>
      Right(
        LessonAttempt(
          attemptId: 'attempt',
          lessonId: lessonId,
          startedAt: DateTime(2026),
          totalQuestions: 1,
          livesRemaining: 3,
          hintsAvailable: 3,
        ),
      );

  @override
  Future<Either<Failure, LessonEntity>> getLessonContent(
    String lessonId,
  ) async => Right(
    LessonEntity(
      id: lessonId,
      title: 'Speak',
      orderIndex: 0,
      estimatedMinutes: 5,
      xpReward: 10,
      exercises: [
        Exercise(
          id: 'q1',
          type: ExerciseType.speaking,
          uiType: 'speaking_repeat',
          question: 'Good morning',
          correctAnswer: 'Good morning',
        ),
      ],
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
  }) async => accept
      ? const Right(
          AnswerResponse(
            questionAttemptId: 'qa1',
            isCorrect: true,
            xpEarned: 10,
            livesRemaining: 3,
            hintsRemaining: 3,
            currentScore: 100,
          ),
        )
      : const Left(ServerFailure('down'));
}

LearningProvider _provider(_Repo repo, SpokenGradeUploader? uploader) =>
    LearningProvider(
      startLessonUseCase: StartLessonUseCase(repository: repo),
      submitAnswerUseCase: SubmitAnswerUseCase(repository: repo),
      completeLessonUseCase: CompleteLessonUseCase(repository: repo),
      getCourseRoadmapUseCase: GetCourseRoadmapUseCase(repository: repo),
      getLessonContentUseCase: GetLessonContentUseCase(repository: repo),
      spokenGradeUploader: uploader,
    );

void main() {
  test('the recording is sent only after the answer was accepted', () async {
    final sent = <String>[];
    final provider = _provider(_Repo(), ({
      required attemptId,
      required questionId,
      required audio,
    }) async {
      sent.add('$attemptId/$questionId/${audio.length}');
    });
    addTearDown(provider.dispose);
    await provider.startLesson('course', 'lesson');

    provider.rememberSpokenAudio(Uint8List.fromList([1, 2, 3]));
    expect(sent, isEmpty);
    await provider.submitAnswer('Good morning');
    expect(sent, ['attempt/q1/3']);
  });

  test('a refused answer sends nothing and an upload error is swallowed', () async {
    final repo = _Repo()..accept = false;
    var calls = 0;
    final provider = _provider(repo, ({
      required attemptId,
      required questionId,
      required audio,
    }) async {
      calls++;
      throw Exception('offline');
    });
    addTearDown(provider.dispose);
    await provider.startLesson('course', 'lesson');
    provider.rememberSpokenAudio(Uint8List.fromList([1]));
    await provider.submitAnswer('Good morning');
    expect(calls, 0);

    repo.accept = true;
    await provider.submitAnswer('Good morning');
    await Future<void>.delayed(Duration.zero);
    expect(calls, 1);
    expect(provider.isCurrentAnswered, isTrue);
  });

  test('a recording never follows the learner into another lesson', () async {
    final sent = <int>[];
    final provider = _provider(_Repo(), ({
      required attemptId,
      required questionId,
      required audio,
    }) async {
      sent.add(audio.length);
    });
    addTearDown(provider.dispose);
    await provider.startLesson('course', 'first');
    provider.rememberSpokenAudio(Uint8List.fromList([1, 2, 3]));

    await provider.startLesson('course', 'second');
    await provider.submitAnswer('Good morning');
    expect(sent, isEmpty);
  });
}
