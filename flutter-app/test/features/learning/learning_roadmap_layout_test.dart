import 'dart:async';
import 'dart:io';

import 'package:dartz/dartz.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/core/widgets/app_surface.dart';
import 'package:lexilingo_app/features/games/presentation/screens/word_scramble_screen.dart';
import 'package:lexilingo_app/features/learning/data/models/roadmap_model.dart';
import 'package:lexilingo_app/features/learning/presentation/widgets/unit_milestone.dart';
import 'package:lexilingo_app/features/course/presentation/providers/course_provider.dart';
import 'package:lexilingo_app/features/learning/domain/entities/course_roadmap.dart';
import 'package:lexilingo_app/features/learning/domain/repositories/learning_repository.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/complete_lesson_usecase.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/get_course_roadmap_usecase.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/get_lesson_content_usecase.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/start_lesson_usecase.dart';
import 'package:lexilingo_app/features/learning/domain/usecases/submit_answer_usecase.dart';
import 'package:lexilingo_app/features/learning/presentation/providers/learning_provider.dart';
import 'package:lexilingo_app/features/learning/presentation/screens/learning_roadmap_screen.dart';
import 'package:provider/provider.dart';

LessonProgress _lesson(int i, {bool current = false}) => LessonProgress(
  lessonId: 'l$i',
  lessonNumber: i,
  title: "Verb 'To Be' with a rather long lesson title $i",
  isLocked: i > 1,
  isCurrent: current,
  isCompleted: false,
  starsEarned: 0,
  attemptsCount: 0,
  completionPercentage: 0,
  backgroundColor: '#58CC02',
);

CourseRoadmap _roadmap({bool rewards = false}) => CourseRoadmap(
  courseId: 'course',
  courseTitle: 'Course',
  level: 'A1',
  totalUnits: 1,
  completedUnits: 0,
  totalLessons: 9,
  completedLessons: 0,
  completionPercentage: 0,
  totalXpEarned: 0,
  currentStreak: 0,
  units: [
    UnitRoadmap(
      unitId: 'u1',
      rewardGems: rewards ? 10 : null,
      unitNumber: 1,
      title: 'Unit 1',
      totalLessons: 9,
      completedLessons: 0,
      completionPercentage: 0,
      isCurrent: true,
      lessons: [for (var i = 1; i <= 9; i++) _lesson(i, current: i == 1)],
      backgroundColor: '#58CC02',
    ),
  ],
);

class _Repo implements LearningRepository {
  _Repo({this.rewards = false});
  final bool rewards;

  @override
  Future<Either<Failure, CourseRoadmap>> getCourseRoadmap(String id) async =>
      Right(_roadmap(rewards: rewards));

  @override
  dynamic noSuchMethod(Invocation invocation) =>
      throw UnsupportedError('unused');
}

LearningProvider _provider(LearningRepository repo) => LearningProvider(
  startLessonUseCase: StartLessonUseCase(repository: repo),
  submitAnswerUseCase: SubmitAnswerUseCase(repository: repo),
  completeLessonUseCase: CompleteLessonUseCase(repository: repo),
  getCourseRoadmapUseCase: GetCourseRoadmapUseCase(repository: repo),
  getLessonContentUseCase: GetLessonContentUseCase(repository: repo),
);

class _DelayedRepo extends _Repo {
  final pending = <Completer<Either<Failure, CourseRoadmap>>>[];
  @override
  Future<Either<Failure, CourseRoadmap>> getCourseRoadmap(String id) {
    final request = Completer<Either<Failure, CourseRoadmap>>();
    pending.add(request);
    return request.future;
  }
}

void main() {
  final fontDir =
      '${Platform.environment['FLUTTER_ROOT'] ?? '/usr/local/share/flutter'}'
      '/bin/cache/artifacts/material_fonts';
  final hasFont = File('$fontDir/Roboto-Regular.ttf').existsSync();

  setUpAll(() async {
    if (!hasFont) return;
    final loader = FontLoader('Roboto');
    for (final f in ['Regular', 'Bold']) {
      final bytes = File('$fontDir/Roboto-$f.ttf').readAsBytesSync();
      loader.addFont(Future.value(ByteData.sublistView(bytes)));
    }
    await loader.load();
  });
  setUp(() => EasyLocalization.logger.enableLevels = []);

  test('late response cannot replace refreshed unit rewards', () async {
    final repo = _DelayedRepo();
    final provider = _provider(repo);
    addTearDown(provider.dispose);
    final first = provider.loadRoadmap('course');
    final refresh = provider.refreshRoadmap();
    repo.pending.last.complete(Right(_roadmap(rewards: true)));
    await refresh;
    repo.pending.first.complete(Right(_roadmap()));
    await first;
    expect(provider.courseRoadmap!.units.single.rewardGems, 10);
    expect(provider.isLoadingRoadmap, isFalse);
  });

  testWidgets('bonus action follows claims, independent of completion alone', (
    tester,
  ) async {
    final data = <String, dynamic>{
      'unit_id': 'u1',
      'title': 'Unit',
      'total_lessons': 1,
    };
    expect(
      UnitRoadmapModel.fromJson(data).toJson(),
      isNot(contains('reward_gems')),
    );
    data.addAll({'reward_gems': 10, 'bonus_gems': 5});
    Future<AppSurface> render() async {
      final unit = UnitRoadmapModel.fromJson(data);
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: MediaQuery(
              data: const MediaQueryData(textScaler: TextScaler.linear(1.6)),
              child: Builder(
                builder: (context) => SizedBox(
                  width: 328,
                  height: UnitMilestone.extent(context),
                  child: UnitMilestone(unit: unit, level: 'B1'),
                ),
              ),
            ),
          ),
        ),
      );
      return tester.widget<AppSurface>(
        find.byKey(const ValueKey('unit-reward-u1')),
      );
    }

    expect((await render()).onTap, isNull);
    expect(find.text('0/1'), findsNWidgets(2));
    expect(find.byIcon(Icons.check_circle_rounded), findsNothing);
    expect(find.byIcon(Icons.chevron_right_rounded), findsNothing);
    data['completed_lessons'] = 1;
    expect((await render()).onTap, isNull);
    expect(find.text('1/1'), findsNWidgets(2));
    data['reward_claimed'] = true;
    expect((await render()).onTap, isNotNull);
    expect(find.byIcon(Icons.check_circle_rounded), findsOneWidget);
    expect(find.byIcon(Icons.chevron_right_rounded), findsOneWidget);
    final title = 'unitRewards.chapterTitle'.tr();
    final amount = 'unitRewards.amount'.tr(namedArgs: {'count': '10'});
    final state = 'unitRewards.claimed'.tr();
    expect(find.bySemanticsLabel('$title, $amount, $state'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey('unit-reward-u1')));
    await tester.pumpAndSettle();
    final game = tester.widget<WordScrambleScreen>(
      find.byType(WordScrambleScreen),
    );
    expect(game.unitId, 'u1');
    expect(game.initialLevel, 'B1');
    await tester.pageBack();
    await tester.pumpAndSettle();
    data['bonus_claimed'] = true;
    expect((await render()).onTap, isNull);
    expect(find.byIcon(Icons.check_circle_rounded), findsNWidgets(2));
    expect(find.byIcon(Icons.chevron_right_rounded), findsNothing);
    expect(tester.takeException(), isNull);
    expect(UnitRoadmapModel.fromJson(data).toJson()['bonus_claimed'], true);
  });

  for (final w in [320, 375, 768, 1280, 1600]) {
    testWidgets('roadmap stays inside its column at ${w}px', skip: !hasFont, (
      tester,
    ) async {
      tester.view.physicalSize = Size(w.toDouble(), 900);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);

      final repo = _Repo(rewards: w != 375);
      final provider = _provider(repo);
      addTearDown(provider.dispose);
      await tester.pumpWidget(
        MultiProvider(
          providers: [
            ChangeNotifierProvider.value(value: provider),
            ChangeNotifierProvider<CourseProvider>(
              create: (_) => throw UnimplementedError(),
              lazy: true,
            ),
          ],
          child: MaterialApp(
            theme: ThemeData(fontFamily: 'Roboto'),
            home: const LearningRoadmapScreen(
              courseId: 'course',
              courseTitle: 'C',
            ),
          ),
        ),
      );
      await tester.pump();
      await tester.pump(const Duration(seconds: 2));
      expect(tester.takeException(), isNull);

      if (!repo.rewards) {
        expect(find.byType(UnitMilestone), findsNothing);
      } else {
        final milestone = tester.getRect(find.byType(UnitMilestone));
        final last = tester.getRect(
          find.byKey(const ValueKey('roadmapNode-9')),
        );
        expect(milestone.top, greaterThan(last.bottom));
        expect(
          milestone.bottom,
          lessThan(
            tester.getRect(find.byKey(const Key('roadmapZigzag'))).bottom,
          ),
        );
      }
      final column = tester.getRect(find.byKey(const Key('roadmapColumn')));
      expect(column.width, lessThanOrEqualTo(kRoadmapColumnMaxWidth));
      expect(
        column.width,
        w < kRoadmapColumnMaxWidth ? w : kRoadmapColumnMaxWidth,
      );
      expect(column.center.dx, closeTo(w / 2, 0.5));

      final zigzag = tester.getRect(find.byKey(const Key('roadmapZigzag')));
      for (var i = 1; i <= 9; i++) {
        final finder = find.byKey(ValueKey('roadmapNode-$i'));
        final r = tester.getRect(finder);
        expect(
          r.left,
          greaterThanOrEqualTo(column.left + 8),
          reason: 'node $i',
        );
        expect(r.right, lessThanOrEqualTo(column.right - 8), reason: 'node $i');
        expect(r.top, greaterThanOrEqualTo(zigzag.top), reason: 'node $i');
      }

      final label = tester.getRect(
        find.byKey(const Key('roadmapCurrentLabel')),
      );
      expect(label.top, greaterThanOrEqualTo(zigzag.top));
      expect(label.left, greaterThanOrEqualTo(column.left));
      expect(label.right, lessThanOrEqualTo(column.right));
    });
  }
}
