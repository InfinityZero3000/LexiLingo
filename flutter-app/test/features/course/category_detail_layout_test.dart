import 'dart:convert';
import 'dart:io';

import 'package:dartz/dartz.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/features/course/domain/entities/course_category_entity.dart';
import 'package:lexilingo_app/features/course/domain/entities/course_entity.dart';
import 'package:lexilingo_app/features/course/domain/repositories/course_repository.dart';
import 'package:lexilingo_app/features/course/domain/usecases/enroll_in_course_usecase.dart';
import 'package:lexilingo_app/features/course/domain/usecases/get_categories_usecase.dart';
import 'package:lexilingo_app/features/course/domain/usecases/get_course_detail_usecase.dart';
import 'package:lexilingo_app/features/course/domain/usecases/get_courses_by_category_usecase.dart';
import 'package:lexilingo_app/features/course/domain/usecases/get_courses_usecase.dart';
import 'package:lexilingo_app/features/course/domain/usecases/get_enrolled_courses_usecase.dart';
import 'package:lexilingo_app/features/course/presentation/providers/course_provider.dart';
import 'package:lexilingo_app/features/course/presentation/screens/category_detail_screen.dart';
import 'package:provider/provider.dart';

class _Strings extends AssetLoader {
  const _Strings();
  @override
  Future<Map<String, dynamic>> load(String path, Locale locale) async =>
      jsonDecode(File('$path/${locale.languageCode}.json').readAsStringSync())
          as Map<String, dynamic>;
}

CourseEntity _course(int i, {bool enrolled = false}) => CourseEntity(
  id: 'c$i',
  title: 'Course number $i with a deliberately long title to wrap twice',
  description: 'A description long enough to need two lines on a phone.',
  language: 'en',
  level: i.isEven ? 'A1' : 'B2',
  tags: const [],
  totalXp: 100 + i,
  estimatedDuration: 60,
  totalLessons: 10 + i,
  isPublished: true,
  createdAt: DateTime(2026, 1, i + 1),
  updatedAt: DateTime(2026),
  isEnrolled: enrolled,
  userProgress: enrolled ? 40 : null,
);

class _Repository extends Fake implements CourseRepository {
  final requests = <int>[];

  @override
  Future<Either<Failure, (List<CourseEntity>, int)>> getCoursesByCategory(
    String categoryId, {
    int page = 1,
    int pageSize = 20,
  }) async {
    requests.add(page);
    final start = (page - 1) * 3;
    return Right((
      [for (var i = start; i < start + 3; i++) _course(i, enrolled: i == 0)],
      2,
    ));
  }

  @override
  Future<Either<Failure, List<CourseCategoryEntity>>> getCategories({
    bool activeOnly = true,
  }) async => const Right([
    CourseCategoryEntity(
      id: 'g',
      name: 'Grammar',
      slug: 'grammar',
      courseCount: 6,
    ),
  ]);
}

Future<_Repository> _pump(
  WidgetTester tester, {
  Brightness brightness = Brightness.light,
  Size size = const Size(390, 844),
  double textScale = 1,
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  final repo = _Repository();
  final provider = CourseProvider(
    getCoursesUseCase: GetCoursesUseCase(repo),
    getCourseDetailUseCase: GetCourseDetailUseCase(repo),
    enrollInCourseUseCase: EnrollInCourseUseCase(repo),
    getCategoriesUseCase: GetCategoriesUseCase(repo),
    getCoursesByCategoryUseCase: GetCoursesByCategoryUseCase(repo),
    getEnrolledCoursesUseCase: GetEnrolledCoursesUseCase(repo),
  );
  addTearDown(provider.dispose);
  await provider.loadCategories();
  await tester.pumpWidget(
    EasyLocalization(
      supportedLocales: const [Locale('en')],
      startLocale: const Locale('en'),
      path: 'assets/i18n',
      saveLocale: false,
      assetLoader: const _Strings(),
      child: Builder(
        builder: (context) => ChangeNotifierProvider.value(
          value: provider,
          child: MaterialApp(
            locale: context.locale,
            localizationsDelegates: context.localizationDelegates,
            supportedLocales: context.supportedLocales,
            theme: ThemeData(
              useMaterial3: true,
              fontFamily: 'Roboto',
              brightness: brightness,
              colorScheme: ColorScheme.fromSeed(
                seedColor: AppColors.primary,
                brightness: brightness,
              ),
              extensions: [
                brightness == Brightness.dark
                    ? AppStatusColors.dark
                    : AppStatusColors.light,
              ],
            ),
            builder: (context, child) => MediaQuery(
              data: MediaQuery.of(
                context,
              ).copyWith(textScaler: TextScaler.linear(textScale)),
              child: child!,
            ),
            home: const CategoryDetailScreen(categoryId: 'g'),
          ),
        ),
      ),
    ),
  );
  await tester.pump();
  await tester.pump(const Duration(seconds: 1));
  return repo;
}

Future<void> _unmount(WidgetTester tester) async {
  await tester.pumpWidget(const SizedBox());
  await tester.pump(const Duration(seconds: 11));
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  for (final brightness in Brightness.values) {
    for (final width in [320.0, 390.0, 1280.0]) {
      testWidgets('lists and grids fit ${width}px in ${brightness.name}', (
        tester,
      ) async {
        await _pump(
          tester,
          brightness: brightness,
          size: Size(width, 844),
          textScale: 2,
        );
        expect(find.text('Grammar'), findsWidgets);
        expect(find.textContaining('courses available'), findsOneWidget);
        expect(tester.takeException(), isNull);
        await tester.tap(find.byIcon(Icons.grid_view));
        await tester.pump(const Duration(seconds: 1));
        await tester.pump(const Duration(seconds: 1));
        expect(find.byType(SliverGrid), findsOneWidget);
        expect(tester.takeException(), isNull);
        await _unmount(tester);
      });
    }
  }

  testWidgets(
    'a first page that does not fill the screen still loads the next page once',
    (tester) async {
      final repo = await _pump(tester);
      await tester.pump(const Duration(seconds: 1));
      expect(repo.requests, [1, 2]);
      await tester.pump(const Duration(seconds: 1));
      expect(repo.requests, [1, 2]);
      expect(tester.takeException(), isNull);
      await _unmount(tester);
    },
  );
}
