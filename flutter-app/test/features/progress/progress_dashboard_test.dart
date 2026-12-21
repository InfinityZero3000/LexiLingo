import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:intl/date_symbol_data_local.dart';
import 'package:lexilingo_app/features/course/presentation/providers/course_provider.dart';
import 'package:lexilingo_app/features/course/presentation/screens/course_detail_screen.dart';
import 'package:lexilingo_app/features/home/presentation/providers/home_provider.dart';
import 'package:lexilingo_app/features/level/presentation/providers/proficiency_provider.dart';
import 'package:lexilingo_app/features/progress/domain/entities/user_progress_entity.dart';
import 'package:lexilingo_app/features/progress/domain/entities/weekly_progress_entity.dart';
import 'package:lexilingo_app/features/progress/presentation/providers/progress_provider.dart';
import 'package:lexilingo_app/features/progress/presentation/screens/my_progress_screen.dart';
import 'package:lexilingo_app/features/progress/presentation/widgets/course_progress_card.dart';
import 'package:lexilingo_app/features/progress/presentation/widgets/xp_line_chart.dart';
import 'package:provider/provider.dart';

CourseProgressDetail _course(double percent, {String id = 'first'}) =>
    CourseProgressDetail(
      courseId: id,
      courseTitle: 'Business English for international professionals – $id',
      progressPercentage: percent,
      lessonsCompleted: 2,
      totalLessons: 10,
      totalXpEarned: 130,
      startedAt: DateTime(2026, 1),
      lastActivityAt: DateTime(2026, 2),
    );

class _Progress extends Fake with ChangeNotifier implements ProgressProvider {
  @override
  bool get isLoading => false;
  @override
  String? get errorMessage => null;
  @override
  Future<void> fetchMyProgress({Duration? maxAge}) async {}
  @override
  UserProgressSummary get summary => const UserProgressSummary(
    totalXp: 1462,
    coursesEnrolled: 2,
    coursesCompleted: 0,
    lessonsCompleted: 4,
    currentStreak: 4,
    longestStreak: 6,
    achievementsUnlocked: 1,
  );
  @override
  List<CourseProgressDetail> get courseProgressList => [
    _course(20),
    _course(20, id: 'second'),
  ];
}

class _Courses extends Fake with ChangeNotifier implements CourseProvider {
  @override
  Null get courseDetail => null;
  @override
  bool get isLoadingDetail => false;
  @override
  String? get detailError => null;
  @override
  Future<void> loadCourseDetail(String courseId) async {}
}

class _History extends ProficiencyProvider {
  @override
  bool get historyLoaded => true;
}

class _Home extends Fake with ChangeNotifier implements HomeProvider {
  @override
  bool get isLoadingWeekly => false;
  @override
  String? get weeklyError => null;
  @override
  Future<void> loadWeeklyProgress({Duration? maxAge}) async {}
  @override
  WeeklyProgressEntity get weeklyProgress => WeeklyProgressEntity.empty();
}

void main() {
  setUpAll(() async {
    EasyLocalization.logger.enableLevels = [];
    await initializeDateFormatting('vi');
  });

  testWidgets(
    'course ring clamps invalid values and never rounds up to completion',
    (tester) async {
      for (final (raw, label, value) in [
        (99.9, '99%', .999),
        (double.nan, '0%', 0.0),
        (-1.0, '0%', 0.0),
        (110.0, '100%', 1.0),
      ]) {
        await tester.pumpWidget(
          MaterialApp(
            home: Scaffold(
              body: CourseProgressCard(courseProgress: _course(raw)),
            ),
          ),
        );
        final ring = tester.widget<CircularProgressIndicator>(
          find.byType(CircularProgressIndicator),
        );
        expect(ring.value, closeTo(value, 0.0001));
        expect(ring.semanticsValue, label);
        expect(
          find.byIcon(Icons.check_rounded),
          value == 1 ? findsOneWidget : findsNothing,
        );
        if (value < 1) expect(find.text(label), findsOneWidget);
      }
    },
  );

  testWidgets(
    'Vietnamese heatmap uses dates even when the API sends blank weekdays',
    (tester) async {
      final week = WeeklyProgressEntity(
        weekProgress: List.generate(
          7,
          (i) => DailyProgressEntity.empty('', DateTime(2026, 11, 9 + i)),
        ),
        totalXP: 0,
        totalLessons: 0,
        totalStudyTime: 0,
        daysActive: 0,
        currentStreak: 0,
        longestStreak: 0,
        weekGoalProgress: 0,
      );
      await tester.pumpWidget(
        MaterialApp(
          locale: const Locale('vi'),
          supportedLocales: const [Locale('vi')],
          localizationsDelegates: GlobalMaterialLocalizations.delegates,
          home: Scaffold(
            body: SizedBox(
              width: 288,
              child: WeekActivityHeatmap(weeklyProgress: week),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      for (final day in ['T2', 'T3', 'T4', 'T5', 'T6', 'T7', 'CN']) {
        expect(find.text(day), findsOneWidget);
      }
    },
  );

  testWidgets(
    'resize preserves the weekly tab, reflows courses and opens the selected course',
    (tester) async {
      tester.view.devicePixelRatio = 1;
      tester.view.physicalSize = const Size(1440, 900);
      addTearDown(tester.view.resetDevicePixelRatio);
      addTearDown(tester.view.resetPhysicalSize);

      await tester.pumpWidget(
        MultiProvider(
          providers: [
            ChangeNotifierProvider<CourseProvider>(create: (_) => _Courses()),
            ChangeNotifierProvider<ProgressProvider>(
              create: (_) => _Progress(),
            ),
            ChangeNotifierProvider<HomeProvider>(create: (_) => _Home()),
            ChangeNotifierProvider<ProficiencyProvider>(
              create: (_) => _History(),
            ),
          ],
          child: MaterialApp(
            builder: (context, child) => MediaQuery(
              data: MediaQuery.of(context).copyWith(
                textScaler: TextScaler.linear(
                  MediaQuery.sizeOf(context).width < 400 ? 1.6 : 1,
                ),
              ),
              child: child!,
            ),
            home: const MyProgressScreen(),
          ),
        ),
      );
      await tester.pumpAndSettle();
      final xp = find.text('1,462 XP');
      final colors = Theme.of(tester.element(xp)).colorScheme;
      final panel = find
          .ancestor(of: xp, matching: find.byType(Material))
          .first;
      expect(tester.widget<Material>(panel).color, colors.surface);
      expect(tester.widget<Text>(xp).style?.color, colors.onSurface);

      final courses = find.byType(CourseProgressCard);
      expect(
        tester.getTopLeft(courses.first).dy,
        tester.getTopLeft(courses.last).dy,
      );
      await tester.tap(find.byType(Tab).at(1));
      await tester.pumpAndSettle();
      tester.view.physicalSize = const Size(320, 568);
      await tester.pumpAndSettle();
      expect(tester.widget<TabBar>(find.byType(TabBar)).controller!.index, 1);
      expect(find.byType(LessonsBarChart), findsOneWidget);
      expect(
        tester.getTopLeft(courses.last).dy,
        greaterThan(tester.getBottomLeft(courses.first).dy),
      );
      await tester.ensureVisible(courses.last);
      await tester.pumpAndSettle();
      await tester.tap(courses.last);
      await tester.pumpAndSettle();
      expect(
        tester
            .widget<CourseDetailScreen>(find.byType(CourseDetailScreen))
            .courseId,
        'second',
      );
      expect(tester.takeException(), isNull);
    },
  );
}
