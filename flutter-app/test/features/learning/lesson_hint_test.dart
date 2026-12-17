import 'package:dartz/dartz.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/error/exceptions.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/features/learning/data/datasources/learning_remote_datasource.dart';
import 'package:lexilingo_app/features/learning/domain/entities/lesson_attempt.dart';
import 'package:lexilingo_app/features/learning/domain/entities/lesson_entity.dart';
import 'package:lexilingo_app/features/learning/domain/entities/lesson_hint.dart';
import 'package:lexilingo_app/features/learning/domain/repositories/learning_repository.dart';
import 'package:lexilingo_app/features/learning/domain/repositories/lesson_hint_repository.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/complete_lesson_usecase.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/get_course_roadmap_usecase.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/get_lesson_content_usecase.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/request_hint_usecase.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/start_lesson_usecase.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/submit_answer_usecase.dart';
import 'package:lexilingo_app/features/learning/presentation/providers/learning_provider.dart';
import 'package:lexilingo_app/features/learning/presentation/widgets/exercises/exercise_chrome.dart';
import 'package:lexilingo_app/features/learning/presentation/widgets/lesson_hint.dart';

class _Repo extends Fake implements LearningRepository, LessonHintRepository {
  final hintRequests = <String>[];
  Either<Failure, LessonHint> hintResult = const Right(
    LessonHint(kind: 'eliminate', eliminated: ['c'], hintsRemaining: 2),
  );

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
      title: 'Hints',
      orderIndex: 0,
      estimatedMinutes: 5,
      xpReward: 10,
      exercises: [
        Exercise(
          id: 'q1',
          type: ExerciseType.multipleChoice,
          uiType: 'multiple_choice',
          question: 'Pick b',
          options: const ['a', 'b', 'c'],
          correctAnswer: 'b',
          hintKind: 'eliminate',
        ),
      ],
    ),
  );

  @override
  Future<Either<Failure, LessonHint>> requestHint({
    required String attemptId,
    required String questionId,
  }) async {
    hintRequests.add(questionId);
    return hintResult;
  }
}

LearningProvider _provider(_Repo repo) => LearningProvider(
  startLessonUseCase: StartLessonUseCase(repository: repo),
  submitAnswerUseCase: SubmitAnswerUseCase(repository: repo),
  completeLessonUseCase: CompleteLessonUseCase(repository: repo),
  getCourseRoadmapUseCase: GetCourseRoadmapUseCase(repository: repo),
  getLessonContentUseCase: GetLessonContentUseCase(repository: repo),
  requestHintUseCase: RequestHintUseCase(repository: repo),
);

void main() {
  test('a hint is bought once per question and updates the count', () async {
    final repo = _Repo();
    final provider = _provider(repo);
    addTearDown(provider.dispose);
    await provider.startLesson('course', 'lesson');
    expect(provider.canRequestHint, isTrue);

    expect(await provider.requestHint(), HintOutcome.shown);
    expect(provider.currentHint?.eliminated, ['c']);
    expect(provider.hintsRemaining, 2);

    expect(await provider.requestHint(), HintOutcome.shown);
    expect(repo.hintRequests, ['q1']);
  });

  test(
    'an empty pool is reported so the screen can offer a Hint Pack',
    () async {
      final repo = _Repo()
        ..hintResult = const Left(ConflictFailure(noHintsLeftCode));
      final provider = _provider(repo);
      addTearDown(provider.dispose);
      await provider.startLesson('course', 'lesson');

      expect(await provider.requestHint(), HintOutcome.noHintsLeft);
      expect(provider.hintsRemaining, 0);

      provider.hintsRefilled(5);
      expect(provider.hintsRemaining, 5);
    },
  );

  test('no hint button without a hint use case (older wiring)', () async {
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
    expect(provider.canRequestHint, isFalse);
  });

  testWidgets('a struck option is crossed out and cannot be picked', (
    tester,
  ) async {
    final taps = <String>[];
    Widget card(String text) => ExerciseOptionCard(
      text: text,
      isSelected: false,
      isCorrect: false,
      isAnswered: false,
      onTap: () => taps.add(text),
    );
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: LessonHintScope(
            struck: const {'c'},
            child: Column(children: [card('a'), card('c')]),
          ),
        ),
      ),
    );

    await tester.tap(find.text('c'));
    await tester.tap(find.text('a'));
    expect(taps, ['a']);
    final style = tester.widget<Text>(find.text('c')).style!;
    expect(style.decoration, TextDecoration.lineThrough);
  });

  test(
    'remote data source parses unwrapped ApiClient.post hint payload',
    () async {
      final api = _FakeHintApiClient({
        'kind': 'eliminate',
        'eliminated': ['a', 'c'],
        'text': null,
        'hints_remaining': 1,
      });
      final ds = LearningRemoteDataSourceImpl(apiClient: api);
      final json = await ds.requestHint(attemptId: 'att-1', questionId: 'q1');
      final hint = LessonHint.fromJson(json);

      expect(hint.kind, 'eliminate');
      expect(hint.eliminated, ['a', 'c']);
      expect(hint.hintsRemaining, 1);
    },
  );

  test('remote data source throws ServerException on empty hint payload', () {
    final ds = LearningRemoteDataSourceImpl(apiClient: _FakeHintApiClient({}));
    expect(
      () => ds.requestHint(attemptId: 'att-1', questionId: 'q1'),
      throwsA(isA<ServerException>()),
    );
  });
}

class _FakeHintApiClient extends Fake implements ApiClient {
  _FakeHintApiClient(this.response);

  final Map<String, dynamic> response;

  @override
  Future<Map<String, dynamic>> post(
    String path, {
    Map<String, String>? headers,
    Object? body,
    Duration? timeout,
  }) async => response;
}
