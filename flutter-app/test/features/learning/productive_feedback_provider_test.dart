import 'dart:async';

import 'package:dartz/dartz.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/features/learning/domain/entities/lesson_attempt.dart';
import 'package:lexilingo_app/features/learning/domain/entities/lesson_entity.dart';
import 'package:lexilingo_app/features/learning/domain/entities/productive_feedback.dart';
import 'package:lexilingo_app/features/learning/domain/repositories/learning_repository.dart';
import 'package:lexilingo_app/features/learning/domain/repositories/productive_feedback_repository.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/complete_lesson_usecase.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/get_course_roadmap_usecase.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/get_lesson_content_usecase.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/get_productive_feedback_usecase.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/start_lesson_usecase.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/submit_answer_usecase.dart';
import 'package:lexilingo_app/features/learning/presentation/providers/learning_provider.dart';

typedef _Reply =
    Future<Either<Failure, List<ProductiveFeedbackItem>>> Function(int call);

class _Repo extends Fake
    implements LearningRepository, ProductiveFeedbackRepository {
  _Repo(this.reply);

  final _Reply reply;
  String attemptId = 'attempt-1';
  String uiType = 'short_writing_answer';
  final fetched = <String>[];

  @override
  Future<Either<Failure, LessonAttempt>> startLesson(String lessonId) async =>
      Right(
        LessonAttempt(
          attemptId: attemptId,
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
      title: 'Write',
      orderIndex: 0,
      estimatedMinutes: 5,
      xpReward: 10,
      exercises: [
        Exercise(
          id: 'q1',
          type: ExerciseType.fillInBlank,
          uiType: uiType,
          question: 'Write about your day.',
          correctAnswer: '',
        ),
      ],
    ),
  );

  @override
  Future<Either<Failure, List<ProductiveFeedbackItem>>> getFeedback(
    String attemptId,
  ) {
    fetched.add(attemptId);
    return reply(fetched.length);
  }
}

ProductiveFeedbackItem _item(FeedbackStatus status) => ProductiveFeedbackItem(
  questionId: 'q1',
  kind: FeedbackKind.writing,
  status: status,
  criteria: status == FeedbackStatus.ready
      ? const [
          FeedbackCriterion(
            criterion: 'grammar',
            band: FeedbackBand.strong,
            quote: 'I like cycling',
          ),
        ]
      : const [],
);

Future<Either<Failure, List<ProductiveFeedbackItem>>> _ok(
  FeedbackStatus status,
) async => Right([_item(status)]);

LearningProvider _provider(_Repo repo) => LearningProvider(
  startLessonUseCase: StartLessonUseCase(repository: repo),
  submitAnswerUseCase: SubmitAnswerUseCase(repository: repo),
  completeLessonUseCase: CompleteLessonUseCase(repository: repo),
  getCourseRoadmapUseCase: GetCourseRoadmapUseCase(repository: repo),
  getLessonContentUseCase: GetLessonContentUseCase(repository: repo),
  getProductiveFeedbackUseCase: GetProductiveFeedbackUseCase(repository: repo),
);

void main() {
  const quick = Duration.zero;

  Future<LearningProvider> started(_Repo repo) async {
    final provider = _provider(repo);
    addTearDown(provider.dispose);
    await provider.startLesson('course', 'lesson');
    return provider;
  }

  test('a ready answer is fetched once and not asked for again', () async {
    final repo = _Repo((_) => _ok(FeedbackStatus.ready));
    final provider = await started(repo);
    await provider.loadProductiveFeedback(retryDelay: quick);
    await provider.loadProductiveFeedback(retryDelay: quick);
    expect(repo.fetched, ['attempt-1']);
    expect(provider.productiveFeedback.single.status, FeedbackStatus.ready);
  });

  test('a pending grade is asked for again until it lands', () async {
    final repo = _Repo(
      (call) => _ok(call < 3 ? FeedbackStatus.pending : FeedbackStatus.ready),
    );
    final provider = await started(repo);
    await provider.loadProductiveFeedback(retryDelay: quick);
    expect(repo.fetched.length, 3);
    expect(provider.productiveFeedback.single.status, FeedbackStatus.ready);
  });

  test(
    'a grade that never lands reads unavailable after the last retry',
    () async {
      final repo = _Repo((_) => _ok(FeedbackStatus.pending));
      final provider = await started(repo);
      await provider.loadProductiveFeedback(retryDelay: quick);
      expect(repo.fetched.length, 1 + LearningProvider.feedbackRetries);
      expect(
        provider.productiveFeedback.single.status,
        FeedbackStatus.unavailable,
      );
    },
  );

  test('the first look is shown while a retry is still waiting', () async {
    final second = Completer<Either<Failure, List<ProductiveFeedbackItem>>>();
    final repo = _Repo(
      (call) => call == 1 ? _ok(FeedbackStatus.pending) : second.future,
    );
    final provider = await started(repo);
    final done = provider.loadProductiveFeedback(retryDelay: quick);
    await Future<void>.delayed(const Duration(milliseconds: 10));
    expect(provider.productiveFeedback.single.status, FeedbackStatus.pending);
    second.complete(Right([_item(FeedbackStatus.ready)]));
    await done;
    expect(provider.productiveFeedback.single.status, FeedbackStatus.ready);
  });

  test(
    'a 404 means switched off: no retry now, none for the next lesson',
    () async {
      final repo = _Repo((_) async => const Left(NotFoundFailure('off')));
      final provider = await started(repo);
      await provider.loadProductiveFeedback(retryDelay: quick);
      expect(repo.fetched.length, 1);
      expect(provider.productiveFeedback, isEmpty);

      repo.attemptId = 'attempt-2';
      await provider.startLesson('course', 'lesson');
      await provider.loadProductiveFeedback(retryDelay: quick);
      expect(repo.fetched.length, 1);
    },
  );

  test(
    'a lesson with no writing or read-aloud question asks nothing',
    () async {
      final repo = _Repo((_) => _ok(FeedbackStatus.ready))
        ..uiType = 'multiple_choice';
      final provider = await started(repo);
      await provider.loadProductiveFeedback(retryDelay: quick);
      expect(repo.fetched, isEmpty);
    },
  );

  test('a network failure leaves no card and no endless spinner', () async {
    final repo = _Repo(
      (call) async => call == 1
          ? Right([_item(FeedbackStatus.pending)])
          : const Left(NetworkFailure('offline')),
    );
    final provider = await started(repo);
    await provider.loadProductiveFeedback(retryDelay: quick);
    expect(repo.fetched.length, 2);
    expect(
      provider.productiveFeedback.single.status,
      FeedbackStatus.unavailable,
    );
  });

  test('a reset while a retry waits drops the rest of the loop', () async {
    final repo = _Repo((_) => _ok(FeedbackStatus.pending));
    final provider = await started(repo);
    final done = provider.loadProductiveFeedback(
      retryDelay: const Duration(milliseconds: 30),
    );
    await Future<void>.delayed(const Duration(milliseconds: 10));
    provider.reset();
    await done;
    expect(repo.fetched.length, 1);
    expect(provider.productiveFeedback, isEmpty);
  });

  test(
    'an answer that lands after a reset belongs to the last account',
    () async {
      final slow = Completer<Either<Failure, List<ProductiveFeedbackItem>>>();
      final repo = _Repo((_) => slow.future);
      final provider = await started(repo);
      final done = provider.loadProductiveFeedback(retryDelay: quick);
      await Future<void>.delayed(Duration.zero);
      provider.reset();
      slow.complete(Right([_item(FeedbackStatus.ready)]));
      await done;
      expect(provider.productiveFeedback, isEmpty);
    },
  );

  test('moving to another attempt drops the old attempt answer', () async {
    final slow = Completer<Either<Failure, List<ProductiveFeedbackItem>>>();
    final repo = _Repo((_) => slow.future);
    final provider = await started(repo);
    final done = provider.loadProductiveFeedback(retryDelay: quick);
    await Future<void>.delayed(Duration.zero);
    repo.attemptId = 'attempt-2';
    await provider.startLesson('course', 'lesson');
    slow.complete(Right([_item(FeedbackStatus.ready)]));
    await done;
    expect(provider.productiveFeedback, isEmpty);
  });
}
