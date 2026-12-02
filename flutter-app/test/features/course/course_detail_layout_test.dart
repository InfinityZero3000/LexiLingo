import 'dart:convert';
import 'dart:io';
import 'dart:ui' as ui;

import 'package:dartz/dartz.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/features/course/domain/entities/course_detail_entity.dart';
import 'package:lexilingo_app/features/course/domain/repositories/course_repository.dart';
import 'package:lexilingo_app/features/course/domain/usecases/enroll_in_course_usecase.dart';
import 'package:lexilingo_app/features/course/domain/usecases/get_categories_usecase.dart';
import 'package:lexilingo_app/features/course/domain/usecases/get_course_detail_usecase.dart';
import 'package:lexilingo_app/features/course/domain/usecases/get_courses_by_category_usecase.dart';
import 'package:lexilingo_app/features/course/domain/usecases/get_courses_usecase.dart';
import 'package:lexilingo_app/features/course/domain/usecases/get_enrolled_courses_usecase.dart';
import 'package:lexilingo_app/features/course/presentation/providers/course_provider.dart';
import 'package:lexilingo_app/features/course/presentation/screens/course_detail_screen.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _DiskAssetLoader extends AssetLoader {
  const _DiskAssetLoader();

  @override
  Future<Map<String, dynamic>> load(String path, Locale locale) async =>
      jsonDecode(File('$path/${locale.languageCode}.json').readAsStringSync())
          as Map<String, dynamic>;
}

class _Repository extends Fake implements CourseRepository {
  _Repository(this.result);

  Either<Failure, CourseDetailEntity> result;
  int requests = 0;

  @override
  Future<Either<Failure, CourseDetailEntity>> getCourseDetail(String id) async {
    requests++;
    return result;
  }
}

CourseDetailEntity _course({
  bool enrolled = false,
  bool empty = false,
  int unitCount = 1,
  String? description,
}) => CourseDetailEntity(
  id: 'foundation',
  title: 'IELTS Foundation: Band 3–4',
  description:
      description ??
      'Build essential vocabulary and grammar, and discover all four IELTS '
          'skills. A welcoming first step for new English learners.',
  language: 'en',
  level: 'A1',
  totalLessons: empty ? 0 : 25,
  totalXp: 700,
  estimatedDuration: 540,
  isEnrolled: enrolled,
  userProgress: enrolled ? 20 : null,
  createdAt: DateTime(2026),
  updatedAt: DateTime(2026),
  units: empty
      ? const []
      : [
          for (var i = 0; i < unitCount; i++)
            const UnitWithLessonsEntity(
              id: 'unit-1',
              title: 'Your first words',
              orderIndex: 0,
              lessons: [
                LessonInRoadmapEntity(
                  id: 'lesson-1',
                  title: 'Everyday greetings',
                  orderIndex: 0,
                  lessonType: 'vocabulary',
                  isLocked: false,
                ),
                LessonInRoadmapEntity(
                  id: 'lesson-2',
                  title: 'Talking about yourself',
                  orderIndex: 1,
                  lessonType: 'speaking',
                  isLocked: true,
                ),
              ],
            ),
        ],
);

Future<_Repository> _mount(
  WidgetTester tester, {
  required CourseDetailEntity course,
  Brightness brightness = Brightness.light,
  Size size = const Size(390, 844),
  double textScale = 1,
  _Repository? repository,
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  final repo = repository ?? _Repository(Right(course));
  final provider = CourseProvider(
    getCoursesUseCase: GetCoursesUseCase(repo),
    getCourseDetailUseCase: GetCourseDetailUseCase(repo),
    enrollInCourseUseCase: EnrollInCourseUseCase(repo),
    getCategoriesUseCase: GetCategoriesUseCase(repo),
    getCoursesByCategoryUseCase: GetCoursesByCategoryUseCase(repo),
    getEnrolledCoursesUseCase: GetEnrolledCoursesUseCase(repo),
  );
  await provider.loadCourseDetail(course.id);
  addTearDown(provider.dispose);
  await tester.pumpWidget(
    EasyLocalization(
      supportedLocales: const [Locale('en')],
      startLocale: const Locale('en'),
      path: 'assets/i18n',
      saveLocale: false,
      assetLoader: const _DiskAssetLoader(),
      child: Builder(
        builder: (context) => ChangeNotifierProvider.value(
          value: provider,
          child: MaterialApp(
            locale: context.locale,
            supportedLocales: context.supportedLocales,
            localizationsDelegates: context.localizationDelegates,
            // Use the SDK font offline; AppTheme fetches Lexend at runtime.
            theme: ThemeData(
              useMaterial3: true,
              brightness: brightness,
              fontFamily: 'Roboto',
              colorScheme: ColorScheme.fromSeed(
                seedColor: AppColors.primary,
                brightness: brightness,
                primary: brightness == Brightness.dark
                    ? AppColors.primaryDarkMode
                    : AppColors.primary,
                surface: brightness == Brightness.dark
                    ? AppColors.surfaceDark
                    : AppColors.surfaceLight,
              ),
              extensions: [
                brightness == Brightness.dark
                    ? AppStatusColors.dark
                    : AppStatusColors.light,
              ],
            ),
            builder: (context, child) => MediaQuery(
              data: MediaQuery.of(context).copyWith(
                textScaler: TextScaler.linear(textScale),
                padding: const EdgeInsets.only(top: 44, bottom: 24),
              ),
              child: child!,
            ),
            home: RepaintBoundary(
              key: const ValueKey('course-detail-capture'),
              child: CourseDetailScreen(courseId: course.id),
            ),
          ),
        ),
      ),
    ),
  );
  await tester.pumpAndSettle();
  await tester.runAsync(() async {
    final context = tester.element(find.byType(CourseDetailScreen));
    for (final image in tester.widgetList<Image>(find.byType(Image))) {
      await precacheImage(image.image, context);
    }
  });
  await tester.pumpAndSettle();
  return repo;
}

Future<void> _capture(WidgetTester tester, String name) async {
  if (!const bool.fromEnvironment('CAPTURE_COURSE_DETAIL')) return;
  final boundary = tester.renderObject<RenderRepaintBoundary>(
    find.byKey(const ValueKey('course-detail-capture')),
  );
  await tester.runAsync(() async {
    final image = await boundary.toImage(pixelRatio: 2);
    final bytes = await image.toByteData(format: ui.ImageByteFormat.png);
    await File(
      '/private/tmp/course-detail-$name.png',
    ).writeAsBytes(bytes!.buffer.asUint8List());
    image.dispose();
  });
}

Finder _action(String label) => find.ancestor(
  of: find.text(label),
  matching: find.byWidgetPredicate((widget) => widget is FilledButton),
);

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUpAll(() async {
    SharedPreferences.setMockInitialValues({});
    await EasyLocalization.ensureInitialized();
    EasyLocalization.logger.enableLevels = [];
    final root =
        Platform.environment['FLUTTER_ROOT'] ?? '/usr/local/share/flutter';
    final font = File(
      '$root/bin/cache/artifacts/material_fonts/Roboto-Regular.ttf',
    );
    if (font.existsSync()) {
      final loader = FontLoader('Roboto');
      for (final weight in ['Regular', 'Bold']) {
        final file = File(
          '$root/bin/cache/artifacts/material_fonts/Roboto-$weight.ttf',
        );
        if (file.existsSync()) {
          loader.addFont(
            Future.value(ByteData.sublistView(file.readAsBytesSync())),
          );
        }
      }
      await loader.load();
      final icons = FontLoader('MaterialIcons')
        ..addFont(
          Future.value(
            ByteData.sublistView(
              File(
                '$root/bin/cache/artifacts/material_fonts/MaterialIcons-Regular.otf',
              ).readAsBytesSync(),
            ),
          ),
        );
      await icons.load();
    }
  });

  for (final brightness in Brightness.values) {
    testWidgets('edge-to-edge cover and course summary in ${brightness.name}', (
      tester,
    ) async {
      final course = _course();
      await _mount(tester, course: course, brightness: brightness);

      final cover = find.byWidgetPredicate(
        (widget) => widget is Image && widget.image is AssetImage,
      );
      final image = tester.widget<Image>(cover);
      expect(
        (image.image as AssetImage).assetName,
        'assets/background-course/background-course-${brightness.name}.webp',
      );
      final visibleCover = find.byKey(
        const ValueKey('course-detail-fallback-cover'),
      );
      expect(tester.getRect(visibleCover).left, 0);
      expect(tester.getRect(visibleCover).width, 390);
      expect(tester.getRect(visibleCover).top, 0);
      expect(tester.getRect(visibleCover).height, closeTo(390 * 9 / 16, 0.1));
      expect(tester.getRect(find.text(course.title)).top, lessThan(260));
      expect(find.text(course.title), findsOneWidget);
      expect(find.text('Beginner'), findsOneWidget);
      expect(find.text('25 lessons'), findsOneWidget);
      expect(find.text('540 min'), findsOneWidget);
      expect(find.text('700 XP'), findsOneWidget);
      expect(find.byTooltip('Back'), findsOneWidget);
      expect(tester.takeException(), isNull);
      await _capture(tester, brightness.name);
    });
  }

  testWidgets('start learning stays fixed while the cover collapses', (
    tester,
  ) async {
    final course = _course(unitCount: 4);
    await _mount(tester, course: course);
    final action = _action('Start Learning');
    expect(tester.widget<FilledButton>(action).onPressed, isNotNull);
    final before = tester.getRect(action);

    await tester.drag(
      find.byKey(const ValueKey('course-detail-scroll')),
      const Offset(0, -650),
    );
    await tester.pumpAndSettle();

    expect(tester.getRect(action), before);
    final header = tester.widget<SliverAppBar>(find.byType(SliverAppBar));
    expect((header.title! as Text).data, course.title);
    expect(find.text('Your first words'), findsWidgets);
    expect(tester.takeException(), isNull);
  });

  testWidgets('enrolled course offers the next lesson in its fixed action', (
    tester,
  ) async {
    await _mount(tester, course: _course(enrolled: true));
    final action = _action('Continue: Everyday greetings');
    expect(action, findsOneWidget);
    expect(tester.widget<FilledButton>(action).onPressed, isNotNull);
    expect(find.text('Start Learning'), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'empty roadmap explains missing lessons without a connection error',
    (tester) async {
      await _mount(tester, course: _course(empty: true));
      await tester.drag(
        find.byKey(const ValueKey('course-detail-scroll')),
        const Offset(0, -600),
      );
      await tester.pumpAndSettle();
      expect(find.text('No lessons available'), findsOneWidget);
      expect(find.textContaining('Check your connection'), findsNothing);
      expect(find.text('Start Learning'), findsNothing);
      expect(
        tester.widget<Scaffold>(find.byType(Scaffold)).bottomNavigationBar,
        isNull,
      );
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('small screen with large text keeps summary and action usable', (
    tester,
  ) async {
    await _mount(
      tester,
      course: _course(),
      size: const Size(320, 740),
      textScale: 1.8,
    );
    expect(find.text('Start Learning'), findsOneWidget);
    expect(tester.takeException(), isNull);
    await tester.drag(
      find.byKey(const ValueKey('course-detail-scroll')),
      const Offset(0, -500),
    );
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
    final action = tester.getRect(_action('Start Learning'));
    expect(action.left, greaterThanOrEqualTo(0));
    expect(action.right, lessThanOrEqualTo(320));
  });

  testWidgets(
    'long description expands and collapses without losing the action',
    (tester) async {
      final description = List.filled(
        8,
        'Practice vocabulary and grammar with everyday examples.',
      ).join(' ');
      await _mount(tester, course: _course(description: description));
      await tester.scrollUntilVisible(
        find.text('Show more').hitTestable(),
        100,
        scrollable: find
            .descendant(
              of: find.byKey(const ValueKey('course-detail-scroll')),
              matching: find.byType(Scrollable),
            )
            .first,
      );
      expect(tester.widget<Text>(find.text(description)).maxLines, 4);
      await tester.tap(find.text('Show more'));
      await tester.pumpAndSettle();
      expect(tester.widget<Text>(find.text(description)).maxLines, isNull);
      await tester.scrollUntilVisible(
        find.text('Show less').hitTestable(),
        100,
        scrollable: find
            .descendant(
              of: find.byKey(const ValueKey('course-detail-scroll')),
              matching: find.byType(Scrollable),
            )
            .first,
      );
      await tester.tap(find.text('Show less'));
      await tester.pumpAndSettle();
      expect(tester.widget<Text>(find.text(description)).maxLines, 4);
      expect(_action('Start Learning'), findsOneWidget);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('failed detail request can be retried into the course layout', (
    tester,
  ) async {
    final course = _course();
    final repo = _Repository(const Left(ServerFailure('offline')));
    await _mount(tester, course: course, repository: repo);
    expect(find.text('Retry'), findsOneWidget);
    final requestsBeforeRetry = repo.requests;
    repo.result = Right(course);
    await tester.tap(find.text('Retry'));
    await tester.pumpAndSettle();
    expect(repo.requests, requestsBeforeRetry + 1);
    expect(find.text(course.title), findsOneWidget);
    expect(find.text('Start Learning'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });
}
