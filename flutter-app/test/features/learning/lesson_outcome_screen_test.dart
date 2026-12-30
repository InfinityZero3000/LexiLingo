import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/core/widgets/widgets.dart';
import 'package:dartz/dartz.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/features/learning/data/models/lesson_complete_model.dart';
import 'package:lexilingo_app/features/learning/domain/entities/answer_response.dart';
import 'package:lexilingo_app/features/learning/domain/entities/course_roadmap.dart';
import 'package:lexilingo_app/features/learning/domain/entities/lesson_attempt.dart';
import 'package:lexilingo_app/features/learning/domain/entities/lesson_complete.dart';
import 'package:lexilingo_app/features/learning/domain/entities/lesson_entity.dart';
import 'package:lexilingo_app/features/learning/domain/repositories/learning_repository.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/complete_lesson_usecase.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/get_course_roadmap_usecase.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/get_lesson_content_usecase.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/start_lesson_usecase.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/submit_answer_usecase.dart';
import 'package:lexilingo_app/features/learning/presentation/providers/learning_provider.dart';
import 'package:lexilingo_app/features/learning/presentation/screens/learning_session_screen.dart';
import 'package:lexilingo_app/features/notifications/domain/services/push_permission_gateway.dart';
import 'package:lexilingo_app/features/progress/domain/repositories/progress_repository.dart';
import 'package:lexilingo_app/features/progress/domain/entities/streak_entity.dart';
import 'package:lexilingo_app/features/progress/presentation/providers/streak_provider.dart';
import 'package:lexilingo_app/features/voice/presentation/providers/tts_settings_provider.dart';
import 'package:lexilingo_app/features/gamification/presentation/providers/gamification_provider.dart';
import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/features/gamification/domain/repositories/gamification_repository.dart';
import 'package:provider/provider.dart';
import 'package:provider/single_child_widget.dart';
import 'package:lexilingo_app/features/course/domain/entities/course_entity.dart';
import 'package:lexilingo_app/features/course/domain/repositories/course_repository.dart';
import 'package:lexilingo_app/features/course/domain/usecases/enroll_in_course_usecase.dart';
import 'package:lexilingo_app/features/course/domain/usecases/get_categories_usecase.dart';
import 'package:lexilingo_app/features/course/domain/usecases/get_course_detail_usecase.dart';
import 'package:lexilingo_app/features/course/domain/usecases/get_courses_by_category_usecase.dart';
import 'package:lexilingo_app/features/course/domain/usecases/get_courses_usecase.dart';
import 'package:lexilingo_app/features/course/domain/usecases/get_enrolled_courses_usecase.dart';
import 'package:lexilingo_app/features/course/presentation/providers/course_provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _DiskAssets extends AssetLoader {
  const _DiskAssets(this.lang);
  final String lang;

  @override
  Future<Map<String, dynamic>?> load(String path, Locale locale) async =>
      jsonDecode(File('assets/i18n/$lang.json').readAsStringSync())
          as Map<String, dynamic>;
}

class _Gateway implements PushPermissionGateway {
  @override
  Future<PushPermission> status() async => PushPermission.granted;

  @override
  Future<PushPermission> requestPermission() async => PushPermission.granted;
}

class _Progress extends Fake implements ProgressRepository {
  int updates = 0;

  @override
  Future<Either<Failure, StreakUpdateResult>> updateStreak() async {
    updates++;
    return const Left(ServerFailure('offline'));
  }
}

Exercise _q(String id) => Exercise(
  id: id,
  type: ExerciseType.multipleChoice,
  uiType: 'multiple_choice',
  question: 'Pick bravo $id',
  options: const ['alpha', 'bravo'],
  correctAnswer: 'bravo',
);

class _Repo implements LearningRepository {
  _Repo(this.outcome);
  final LessonComplete outcome;
  int starts = 0;
  bool failSave = false;
  List<String> answered = const [];
  Completer<void>? grading;

  @override
  Future<Either<Failure, LessonAttempt>> startLesson(String lessonId) async {
    starts++;
    return Right(
      LessonAttempt(
        attemptId: 'a$starts',
        lessonId: lessonId,
        startedAt: DateTime(2026),
        totalQuestions: 2,
        livesRemaining: 3,
        hintsAvailable: 3,
        answeredQuestionIds: answered,
      ),
    );
  }

  @override
  Future<Either<Failure, LessonEntity>> getLessonContent(String id) async =>
      Right(
        LessonEntity(
          id: id,
          title: 'Two',
          outcome: 'x',
          orderIndex: 0,
          estimatedMinutes: 5,
          xpReward: 10,
          exercises: [_q('1'), _q('2')],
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
  }) async {
    await grading?.future;
    return const Right(
      AnswerResponse(
        questionAttemptId: 'qa',
        isCorrect: true,
        xpEarned: 0,
        livesRemaining: 3,
        hintsRemaining: 3,
        currentScore: 0,
      ),
    );
  }

  @override
  Future<Either<Failure, LessonComplete>> completeLesson(String id) async =>
      failSave ? const Left(ServerFailure('offline')) : Right(outcome);

  @override
  Future<Either<Failure, CourseRoadmap>> getCourseRoadmap(String id) =>
      throw UnsupportedError('not used');
}

class _Courses extends Fake implements CourseRepository {
  @override
  Future<Either<Failure, (List<CourseEntity>, int)>> getCourses({
    int page = 1,
    int pageSize = 20,
    String? language,
    String? level,
  }) async => Right((
    [
      CourseEntity(
        id: 'course',
        title: 'Course',
        language: 'en',
        level: 'A1',
        tags: const [],
        totalXp: 0,
        estimatedDuration: 0,
        totalLessons: 2,
        isPublished: true,
        createdAt: DateTime(2026),
        updatedAt: DateTime(2026),
        isEnrolled: true,
        userProgress: 0,
      ),
    ],
    1,
  ));
}

LessonComplete _outcome({
  required bool passed,
  required double score,
  int? passThreshold,
  int xp = 0,
}) => LessonComplete(
  attemptId: 'a1',
  passed: passed,
  passThreshold: passThreshold,
  finalScore: score,
  totalXpEarned: xp,
  timeSpentSeconds: 30,
  accuracy: score,
  starsEarned: 0,
  achievementsUnlocked: const [],
  totalQuestions: 2,
  correctAnswers: 1,
  wrongAnswers: 1,
  hintsUsed: 0,
);

void main() {
  setUpAll(() async {
    SharedPreferences.setMockInitialValues({});
    await EasyLocalization.ensureInitialized();
    if (!sl.isRegistered<PushPermissionGateway>()) {
      sl.registerSingleton<PushPermissionGateway>(_Gateway());
    }
  });

  Future<void> finish(
    WidgetTester tester,
    _Repo repo,
    String lang, {
    List<SingleChildWidget> extra = const [],
    _Progress? progress,
    int questions = 2,
  }) async {
    final provider = LearningProvider(
      startLessonUseCase: StartLessonUseCase(repository: repo),
      submitAnswerUseCase: SubmitAnswerUseCase(repository: repo),
      completeLessonUseCase: CompleteLessonUseCase(repository: repo),
      getCourseRoadmapUseCase: GetCourseRoadmapUseCase(repository: repo),
      getLessonContentUseCase: GetLessonContentUseCase(repository: repo),
    );
    addTearDown(provider.dispose);
    await tester.pumpWidget(
      MultiProvider(
        providers: [
          ChangeNotifierProvider.value(value: provider),
          ...extra,
          ChangeNotifierProvider(create: (_) => TtsSettingsProvider()),
          ChangeNotifierProvider(
            create: (_) => StreakProvider(repository: progress ?? _Progress()),
          ),
          ChangeNotifierProvider(
            create: (_) => GamificationProvider(repository: _NoGamification()),
          ),
        ],
        child: EasyLocalization(
          supportedLocales: [Locale(lang)],
          path: 'unused',
          fallbackLocale: Locale(lang),
          startLocale: Locale(lang),
          useOnlyLangCode: true,
          saveLocale: false,
          assetLoader: _DiskAssets(lang),
          child: Builder(
            builder: (context) => MaterialApp(
              locale: context.locale,
              supportedLocales: context.supportedLocales,
              localizationsDelegates: context.localizationDelegates,
              home: const LearningSessionScreen(
                lessonId: 'lesson',
                courseId: 'course',
              ),
            ),
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();
    for (var i = 0; i < questions; i++) {
      await tester.tap(find.text('bravo'));
      await tester.pumpAndSettle();
      await tester.tap(find.text(lang == 'en' ? 'Continue' : 'Tiếp tục'));
      await tester.pumpAndSettle();
    }
  }

  testWidgets('a resumed lesson shows the score the server recorded', (
    tester,
  ) async {
    final repo = _Repo(
      const LessonComplete(
        attemptId: 'a1',
        passed: true,
        finalScore: 100,
        totalXpEarned: 0,
        timeSpentSeconds: 30,
        accuracy: 100,
        starsEarned: 3,
        achievementsUnlocked: [],
        totalQuestions: 2,
        correctAnswers: 2,
        wrongAnswers: 0,
        hintsUsed: 0,
      ),
    )..answered = const ['1'];
    await finish(tester, repo, 'en', questions: 1);

    expect(find.text('You scored 2/2 (100%)'), findsOneWidget);
  });

  testWidgets('a resumed lesson that could not be saved claims no score', (
    tester,
  ) async {
    final repo = _Repo(_outcome(passed: true, score: 100))
      ..answered = const ['1']
      ..failSave = true;
    await finish(tester, repo, 'en', questions: 1);

    expect(find.textContaining('You scored'), findsNothing);
    expect(find.text('Not passed yet'), findsNothing);
  });

  testWidgets('closing a saved lesson does not ask again', (tester) async {
    await finish(tester, _Repo(_outcome(passed: true, score: 100)), 'en');

    await tester.tap(find.byIcon(Icons.close));
    await tester.pumpAndSettle();

    expect(find.text('Exit Lesson?'), findsNothing);
    expect(find.byType(LearningSessionScreen), findsNothing);
  });

  testWidgets('no moving on while an answer is being graded', (tester) async {
    final repo = _Repo(_outcome(passed: true, score: 100))
      ..grading = Completer<void>();
    await finish(tester, repo, 'en', questions: 0);
    await tester.tap(find.text('bravo'));
    await tester.pump();

    final skip = find.widgetWithText(OutlinedButton, 'Skip');
    expect(tester.widget<OutlinedButton>(skip).onPressed, isNull);
    expect(find.text('Continue'), findsNothing);

    repo.grading!.complete();
    await tester.pumpAndSettle();
    expect(tester.widget<OutlinedButton>(skip).onPressed, isNotNull);
    expect(find.text('Continue'), findsOneWidget);
  });

  testWidgets('a perfect lesson offers a collapsed answer review', (
    tester,
  ) async {
    await finish(tester, _Repo(_outcome(passed: true, score: 100)), 'en');
    final review = find.text('Review answers');
    expect(review, findsOneWidget);
    expect(find.text('Pick bravo 1'), findsNothing);
    expect(find.byType(ChoiceChip), findsNothing);
    await tester.ensureVisible(review);
    await tester.tap(review);
    await tester.pumpAndSettle();
    expect(find.text('Pick bravo 1'), findsOneWidget);
    expect(find.text('Pick bravo 2'), findsOneWidget);
    expect(find.text('Your answer: bravo'), findsNWidgets(2));
  });

  testWidgets('a unit reward is visible even on a zero XP replay', (
    tester,
  ) async {
    final data = {'attempt_id': 'a1', 'passed': true, 'final_score': 100};
    expect(LessonCompleteModel.fromJson(data).unitGemsAwarded, 0);
    final outcome = LessonCompleteModel.fromJson({
      ...data,
      'unit_gems_awarded': 10,
    });
    expect(outcome.toJson()['unit_gems_awarded'], 10);
    await finish(tester, _Repo(outcome), 'en');
    expect(find.text('Unit complete · +10 gems'), findsOneWidget);
  });

  testWidgets('the explore card gets the progress the completion reports', (
    tester,
  ) async {
    final courses = _Courses();
    final provider = CourseProvider(
      getCoursesUseCase: GetCoursesUseCase(courses),
      getCourseDetailUseCase: GetCourseDetailUseCase(courses),
      enrollInCourseUseCase: EnrollInCourseUseCase(courses),
      getCategoriesUseCase: GetCategoriesUseCase(courses),
      getCoursesByCategoryUseCase: GetCoursesByCategoryUseCase(courses),
      getEnrolledCoursesUseCase: GetEnrolledCoursesUseCase(courses),
    );
    addTearDown(provider.dispose);
    await provider.loadCourses();
    expect(provider.courses.single.userProgress, 0);
    await finish(
      tester,
      _Repo(
        LessonCompleteModel.fromJson({
          'attempt_id': 'a1',
          'passed': true,
          'final_score': 100,
          'course_progress': 100,
        }),
      ),
      'en',
      extra: [ChangeNotifierProvider.value(value: provider)],
    );
    expect(provider.courses.single.userProgress, 100);
  });

  testWidgets('a failed lesson says so, with the lesson pass mark and no XP', (
    tester,
  ) async {
    final repo = _Repo(
      _outcome(passed: false, score: 50, passThreshold: 70, xp: 0),
    );
    await finish(tester, repo, 'en');

    expect(find.text('Not passed yet'), findsOneWidget);
    expect(tester.widget<FxCelebrationStage>(find.byType(FxCelebrationStage)).eventId, isNull);
    expect(find.text('You need 70% to pass this lesson.'), findsOneWidget);
    expect(find.text('Well done!'), findsNothing);
    expect(find.text('Excellent!'), findsNothing);
    expect(find.textContaining('XP'), findsNothing);
    expect(find.text('Practice Again'), findsOneWidget);

    await tester.tap(find.text('Practice Again'));
    await tester.pumpAndSettle();
    expect(repo.starts, 2);
  });

  testWidgets('the failed state reads in Vietnamese too', (tester) async {
    await finish(
      tester,
      _Repo(_outcome(passed: false, score: 50, passThreshold: 70)),
      'vi',
    );

    expect(find.text('Chưa đạt'), findsOneWidget);
    expect(find.text('Bạn cần đạt 70% để qua bài học này.'), findsOneWidget);
    expect(find.text('Làm tốt lắm!'), findsNothing);
  });

  testWidgets('a passed lesson keeps its celebration and XP', (tester) async {
    await finish(
      tester,
      _Repo(_outcome(passed: true, score: 100, passThreshold: 70, xp: 25)),
      'en',
    );

    expect(find.text('Not passed yet'), findsNothing);
    expect(find.text('+25 XP'), findsOneWidget);
  });

  testWidgets('the next lesson never claims the previous result', (tester) async {
    final progress = _Progress();
    final repo = _Repo(_outcome(passed: true, score: 100, xp: 25));
    await finish(tester, repo, 'en', progress: progress);
    final stage = find.byType(FxCelebrationStage);
    expect(tester.widget<FxCelebrationStage>(stage).eventId, 'a1:complete');
    expect(progress.updates, 1);
    final context = tester.element(stage);
    expect(
      PageStorage.of(context).readState(context, identifier: 'a1:complete'),
      isTrue,
    );

    const next = LearningSessionScreen(lessonId: 'next', courseId: 'course');
    Navigator.of(context).pushReplacement(
      MaterialPageRoute<void>(builder: (_) => next),
    );
    await tester.pump();
    expect(find.byType(LoadingScreen, skipOffstage: false), findsOneWidget);
    expect(progress.updates, 1);
    await tester.pumpAndSettle();
    final provider = tester.element(find.byWidget(next)).read<LearningProvider>();
    expect(provider.currentAttempt?.attemptId, 'a2');

    // Simulate a stale completion response for a1 after a2 has started.
    provider.nextExercise();
    provider.nextExercise();
    await tester.pumpAndSettle();
    expect(tester.widget<FxCelebrationStage>(stage).eventId, isNull);
    expect(progress.updates, 1);
    expect(find.text('+25 XP'), findsNothing);
  });

  testWidgets('a previously claimed pass stays quiet after retry', (tester) async {
    final repo = _Repo(_outcome(passed: true, score: 100))..failSave = true;
    await finish(tester, repo, 'en');
    final stage = find.byType(FxCelebrationStage);
    final context = tester.element(stage);
    PageStorage.of(context).writeState(context, true, identifier: 'a1:complete');
    repo.failSave = false;
    await context.read<LearningProvider>().retryCompletion();
    await tester.pump();
    expect(tester.widget<FxCelebrationStage>(stage).eventId, isNull);
    expect(FxFrameMonitor.instance.activeEffects, 0);
  });

  testWidgets('only a confirmed pass celebrates, once across retries', (tester) async {
    final repo = _Repo(_outcome(passed: true, score: 100))..failSave = true;
    await finish(tester, repo, 'en');
    final stage = find.byType(FxCelebrationStage);
    expect(tester.widget<FxCelebrationStage>(stage).eventId, isNull);
    repo.failSave = false;
    final provider = tester.element(stage).read<LearningProvider>();
    await provider.retryCompletion();
    await tester.pump();
    expect(tester.widget<FxCelebrationStage>(stage).eventId, 'a1:complete');
    expect(FxFrameMonitor.instance.activeEffects, 1);
    await tester.pumpAndSettle();
    await provider.retryCompletion();
    tester.element(stage).markNeedsBuild();
    await tester.pump();
    expect(FxFrameMonitor.instance.activeEffects, 0);
  });

  test('the model reads pass_threshold and tolerates a missing one', () {
    final base = {'attempt_id': 'a', 'passed': false, 'final_score': 40};
    expect(
      LessonCompleteModel.fromJson({
        ...base,
        'pass_threshold': 65,
      }).passThreshold,
      65,
    );
    expect(LessonCompleteModel.fromJson(base).passThreshold, isNull);
    expect(
      LessonCompleteModel.fromJson({
        'attempt_id': 'a',
        'passed': true,
        'score': 90,
      }).finalScore,
      90,
    );
  });
}

class _NoGamification extends Fake implements GamificationRepository {}
