import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:ui' as ui;

import 'package:dartz/dartz.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/widgets/skeleton_loading.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/core/network/course_network_image.dart';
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
import 'package:lexilingo_app/features/course/presentation/screens/course_list_screen.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:sqflite/sqflite.dart';

class _Strings extends AssetLoader {
  const _Strings();
  @override
  Future<Map<String, dynamic>> load(String path, Locale locale) async =>
      jsonDecode(File('$path/${locale.languageCode}.json').readAsStringSync())
          as Map<String, dynamic>;
}

CourseEntity _course(
  String id,
  String title,
  String description, {
  String level = 'A1',
  bool enrolled = false,
}) => CourseEntity(
  id: id,
  title: title,
  description: description,
  language: 'en',
  level: level,
  tags: const [],
  totalXp: 150,
  estimatedDuration: 60,
  totalLessons: 12,
  isPublished: true,
  createdAt: DateTime(2026),
  updatedAt: DateTime(2026),
  isEnrolled: enrolled,
);
final _courses = [
  _course(
    'business',
    'Business English',
    'Emails and meetings',
    enrolled: true,
  ),
  _course('everyday', 'Everyday English', 'Travel abroad', level: 'B1'),
  _course('grammar', 'Grammar Lab', 'Sentence practice', level: 'C1'),
];

class _Repository extends Fake implements CourseRepository {
  _Repository({
    this.pages,
    this.gates = const {},
    this.failSecondPage = false,
    this.categories = const [],
  });

  final Map<int, List<CourseEntity>>? pages;
  final List<CourseCategoryEntity> categories;
  final Map<int, Completer<void>> gates;
  final bool failSecondPage;
  final requests = <int>[];

  @override
  Future<Either<Failure, (List<CourseEntity>, int)>> getCourses({
    int page = 1,
    int pageSize = 20,
    String? language,
    String? level,
  }) async {
    requests.add(page);
    await gates[page]?.future;
    if (page == 2 && failSecondPage)
      return const Left(ServerFailure('offline'));
    final catalog = pages ?? {1: _courses};
    return Right((
      (catalog[page] ?? [])
          .where((course) => level == null || course.level == level)
          .toList(),
      catalog.length,
    ));
  }

  @override
  Future<Either<Failure, List<CourseCategoryEntity>>> getCategories({
    bool activeOnly = true,
  }) async => Right(categories);
}

Future<CourseProvider> _pump(
  WidgetTester tester, {
  Brightness brightness = Brightness.light,
  Size size = const Size(390, 844),
  double textScale = 1,
  _Repository? repository,
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  final repo = repository ?? _Repository();
  final provider = CourseProvider(
    getCoursesUseCase: GetCoursesUseCase(repo),
    getCourseDetailUseCase: GetCourseDetailUseCase(repo),
    enrollInCourseUseCase: EnrollInCourseUseCase(repo),
    getCategoriesUseCase: GetCategoriesUseCase(repo),
    getCoursesByCategoryUseCase: GetCoursesByCategoryUseCase(repo),
    getEnrolledCoursesUseCase: GetEnrolledCoursesUseCase(repo),
  );
  addTearDown(provider.dispose);
  addTearDown(() async {
    await tester.pumpWidget(const SizedBox());
    // The native thumbnail cache schedules a one-shot cleanup after ten
    // seconds; complete it after unmounting so it cannot leak between tests.
    await tester.pump(const Duration(seconds: 11));
  });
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
            // Offline SDK font, with the app's actual color roles.
            theme: ThemeData(
              useMaterial3: true,
              fontFamily: 'Roboto',
              brightness: brightness,
              colorScheme: ColorScheme.fromSeed(
                seedColor: AppColors.primary,
                brightness: brightness,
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
              data: MediaQuery.of(
                context,
              ).copyWith(textScaler: TextScaler.linear(textScale)),
              child: child!,
            ),
            home: const RepaintBoundary(
              key: ValueKey('course-header-capture'),
              child: CourseListScreen(),
            ),
          ),
        ),
      ),
    ),
  );
  await tester.pumpAndSettle();
  await tester.runAsync(() async {
    final context = tester.element(find.byType(CourseListScreen));
    for (final image in tester.widgetList<Image>(find.byType(Image))) {
      if (image.image is AssetImage) await precacheImage(image.image, context);
    }
  });
  await tester.pumpAndSettle();
  return provider;
}

Future<void> _capture(WidgetTester tester, String theme) async {
  if (!const bool.fromEnvironment('CAPTURE_COURSE_HEADER')) return;
  final boundary = tester.renderObject<RenderRepaintBoundary>(
    find.byKey(const ValueKey('course-header-capture')),
  );
  await tester.runAsync(() async {
    final image = await boundary.toImage(pixelRatio: 2);
    final bytes = await image.toByteData(format: ui.ImageByteFormat.png);
    await File(
      '/private/tmp/course-header-$theme.png',
    ).writeAsBytes(bytes!.buffer.asUint8List());
    image.dispose();
  });
}

void main() {
  final binding = TestWidgetsFlutterBinding.ensureInitialized();
  late Directory cacheDirectory;
  setUpAll(() async {
    SqflitePlugin.registerWith();
    // Native thumbnail-cache channels are external I/O. Keep them isolated
    // from the real provider/search behavior exercised by this fixture.
    cacheDirectory = Directory.systemTemp.createTempSync(
      'course-header-cache-',
    );
    binding.defaultBinaryMessenger.setMockMethodCallHandler(
      const MethodChannel('plugins.flutter.io/path_provider'),
      (_) async => cacheDirectory.path,
    );
    binding.defaultBinaryMessenger.setMockMethodCallHandler(
      const MethodChannel('com.tekartik.sqflite'),
      (call) async => switch (call.method) {
        'getDatabasesPath' => cacheDirectory.path,
        'openDatabase' => 1,
        'query' || 'batch' => <Object?>[],
        'insert' => 1,
        'update' => 0,
        'databaseExists' => false,
        _ => null,
      },
    );
    SharedPreferences.setMockInitialValues({});
    await EasyLocalization.ensureInitialized();
    EasyLocalization.logger.enableLevels = [];
    final sdk =
        Platform.environment['FLUTTER_ROOT'] ?? '/usr/local/share/flutter';
    final directory = '$sdk/bin/cache/artifacts/material_fonts';
    final font = FontLoader('Roboto');
    for (final weight in ['Regular', 'Bold']) {
      font.addFont(
        Future.value(
          ByteData.sublistView(
            File('$directory/Roboto-$weight.ttf').readAsBytesSync(),
          ),
        ),
      );
    }
    await font.load();
    final icons = FontLoader('MaterialIcons')
      ..addFont(
        Future.value(
          ByteData.sublistView(
            File('$directory/MaterialIcons-Regular.otf').readAsBytesSync(),
          ),
        ),
      );
    await icons.load();
  });
  tearDownAll(() async {
    // flutter_cache_manager's close() does `db!` and the sqflite database
    // never opens under the test binding, so dispose throws on a null db.
    // Since 3.5.0 it also awaits the cache write, which the channel mock above
    // never completes on Linux: bounded, or tearDownAll hangs until CI's 12 min.
    try {
      await CourseImageCache.instance.dispose().timeout(
        const Duration(seconds: 2),
      );
    } on TypeError catch (_) {
    } on TimeoutException catch (_) {}
    binding.defaultBinaryMessenger.setMockMethodCallHandler(
      const MethodChannel('plugins.flutter.io/path_provider'),
      null,
    );
    binding.defaultBinaryMessenger.setMockMethodCallHandler(
      const MethodChannel('com.tekartik.sqflite'),
      null,
    );
    if (cacheDirectory.existsSync()) cacheDirectory.deleteSync(recursive: true);
  });
  for (final brightness in Brightness.values) {
    testWidgets('header is complete in ${brightness.name}', (tester) async {
      await _pump(tester, brightness: brightness);
      expect(find.byIcon(Icons.explore), findsNothing);
      expect(find.text('Explore Courses'), findsOneWidget);
      expect(find.text('Learn English, step by step!'), findsNothing);
      expect(find.byKey(const ValueKey('course-search')), findsOneWidget);
      expect(find.text('Search for courses...'), findsOneWidget);
      expect(find.text('Filter'), findsOneWidget);
      expect(tester.takeException(), isNull);
      await _capture(tester, brightness.name);
    });
  }
  testWidgets(
    'search matches titles and descriptions without changing catalog',
    (tester) async {
      final provider = await _pump(tester);
      await tester.enterText(find.byType(TextField), 'BUSINESS');
      await tester.pumpAndSettle();
      expect(find.text('Business English'), findsOneWidget);
      expect(find.text('Everyday English'), findsNothing);
      expect(find.text('Grammar Lab'), findsNothing);
      expect(provider.courses, hasLength(3));
      await tester.enterText(find.byType(TextField), ' travel ');
      await tester.pumpAndSettle();
      expect(find.text('Everyday English'), findsOneWidget);
      expect(find.text('Business English'), findsNothing);
      expect(find.text('Grammar Lab'), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );
  testWidgets('a completed course card turns to Completed without a reload', (
    tester,
  ) async {
    final provider = await _pump(tester);
    expect(find.text('0%'), findsOneWidget);
    expect(find.text('Completed'), findsNothing);
    expect(find.byIcon(Icons.check_rounded), findsNothing);
    provider.applyCourseProgress('business', 50);
    await tester.pump();
    expect(find.text('50%'), findsOneWidget);
    expect(find.byIcon(Icons.check_rounded), findsNothing);
    provider.applyCourseProgress('business', 100);
    await tester.pump();
    expect(find.text('Completed'), findsOneWidget);
    expect(find.byIcon(Icons.check_rounded), findsOneWidget);
    expect(find.text('100%'), findsNothing);
    expect(tester.takeException(), isNull);
  });
  testWidgets('clear restores courses after a no-results query', (
    tester,
  ) async {
    await _pump(tester);
    await tester.enterText(find.byType(TextField), 'does-not-exist');
    await tester.pumpAndSettle();
    expect(find.textContaining('No results found for'), findsOneWidget);
    expect(find.text('Business English'), findsNothing);
    await tester.tap(find.byTooltip('Clear'));
    await tester.pumpAndSettle();
    expect(
      tester.widget<TextField>(find.byType(TextField)).controller!.text,
      isEmpty,
    );
    expect(find.textContaining('No results found for'), findsNothing);
    expect(find.text('Business English'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });
  testWidgets('search composes with enrollment filters', (tester) async {
    final provider = await _pump(tester);
    provider.setClientFilters(enrolledOnly: true);
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), 'english');
    await tester.pumpAndSettle();
    expect(find.text('Business English'), findsOneWidget);
    expect(find.text('Everyday English'), findsNothing);
    expect(provider.showEnrolledOnly, isTrue);
    await tester.enterText(find.byType(TextField), 'travel');
    await tester.pumpAndSettle();
    expect(find.textContaining('No results found for'), findsOneWidget);
    expect(provider.showEnrolledOnly, isTrue);
    expect(tester.takeException(), isNull);
  });
  testWidgets('search finds a course on a later catalog page', (tester) async {
    final gate = Completer<void>();
    final repo = _Repository(
      pages: {
        1: [_courses.first],
        2: [_course('ielts', 'IELTS Starter', 'Exam preparation')],
      },
      gates: {2: gate},
    );
    await _pump(tester, repository: repo);
    await tester.enterText(find.byType(TextField), 'ielts');
    for (var i = 0; i < 4; i++) {
      await tester.pump(const Duration(milliseconds: 20));
    }
    expect(repo.requests, [1, 2]);
    expect(find.textContaining('No results found for'), findsNothing);
    expect(find.byType(SkeletonRowList), findsOneWidget);
    gate.complete();
    await tester.pumpAndSettle();
    expect(find.text('IELTS Starter'), findsOneWidget);
    expect(find.textContaining('No results found for'), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('no-results message waits until the final catalog page arrives', (
    tester,
  ) async {
    final finalPage = Completer<void>();
    final repo = _Repository(
      pages: {
        1: [_courses[0]],
        2: [_courses[1]],
        3: [_courses[2]],
      },
      gates: {3: finalPage},
    );
    await _pump(tester, repository: repo);
    await tester.enterText(find.byType(TextField), 'does-not-exist');
    for (var i = 0; i < 6; i++) {
      await tester.pump(const Duration(milliseconds: 20));
    }
    expect(repo.requests, [1, 2, 3]);
    expect(find.textContaining('No results found for'), findsNothing);
    finalPage.complete();
    await tester.pumpAndSettle();
    expect(find.textContaining('No results found for'), findsOneWidget);
    expect(repo.requests, [1, 2, 3]);
    expect(tester.takeException(), isNull);
  });

  testWidgets('clearing search stops fetching further catalog pages', (
    tester,
  ) async {
    final secondPage = Completer<void>();
    final repo = _Repository(
      pages: {
        1: [_courses[0]],
        2: [_courses[1]],
        3: [_courses[2]],
      },
      gates: {2: secondPage},
    );
    await _pump(tester, repository: repo);
    await tester.enterText(find.byType(TextField), 'does-not-exist');
    for (var i = 0; i < 4; i++) {
      await tester.pump(const Duration(milliseconds: 20));
    }
    expect(repo.requests, [1, 2]);
    await tester.tap(find.byTooltip('Clear'));
    await tester.pump();
    secondPage.complete();
    await tester.pumpAndSettle();
    expect(repo.requests, [1, 2]);
    expect(find.text('Business English'), findsOneWidget);
    expect(find.textContaining('No results found for'), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('a failed search page stops automatic retries', (tester) async {
    final repo = _Repository(
      pages: {
        1: [_courses.first],
        2: [],
      },
      failSecondPage: true,
    );
    await _pump(tester, repository: repo);
    await tester.enterText(find.byType(TextField), 'does-not-exist');
    await tester.pumpAndSettle();
    expect(repo.requests, [1, 2]);
    await tester.pump(const Duration(seconds: 1));
    expect(repo.requests, [1, 2]);
    expect(find.textContaining('No results found for'), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('recommended courses are the default view, All shows every one', (
    tester,
  ) async {
    final provider = await _pump(tester);
    expect(
      find.byKey(const ValueKey('course-filter-recommended')),
      findsNothing,
    );
    provider.setRecommendedCourseIds(['grammar', 'gone', 'everyday']);
    await tester.pumpAndSettle();

    expect(provider.showRecommendedOnly, isTrue);
    expect(provider.filteredCourses.map((c) => c.id), ['grammar', 'everyday']);
    expect(find.text('Courses for you'), findsWidgets);
    expect(find.text('Business English'), findsNothing);

    await tester.tap(find.byKey(const ValueKey('course-filter-all')));
    await tester.pumpAndSettle();
    expect(provider.showRecommendedOnly, isFalse);
    expect(find.text('Business English'), findsOneWidget);
    expect(
      find.byKey(const ValueKey('course-filter-recommended')),
      findsOneWidget,
    );
    expect(tester.takeException(), isNull);
  });

  testWidgets('a course no category claims still appears on a shelf', (
    tester,
  ) async {
    const general = CourseCategoryEntity(
      id: 'cat-general',
      name: 'General English',
      slug: 'general-english',
      courseCount: 0,
    );
    const grammar = CourseCategoryEntity(
      id: 'cat-grammar',
      name: 'Grammar',
      slug: 'grammar',
      courseCount: 0,
    );
    await _pump(
      tester,
      size: const Size(1280, 1600),
      repository: _Repository(
        categories: const [general, grammar],
        pages: {
          1: [
            _course('g', 'Grammar Lab', 'Rules').copyWith(tags: ['grammar']),
            _course('r', 'Open Reading', 'Untagged reading'),
            _course('x', 'Odd Course', 'Unknown tag').copyWith(tags: ['zzz']),
          ],
        },
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('Grammar Lab'), findsOneWidget);
    expect(find.text('Open Reading'), findsOneWidget);
    expect(find.text('Odd Course'), findsOneWidget);
  });

  testWidgets('a search looks through every course, not only suggestions', (
    tester,
  ) async {
    final provider = await _pump(tester);
    provider.setRecommendedCourseIds(['grammar']);
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), 'business');
    await tester.pumpAndSettle();
    expect(provider.showRecommendedOnly, isFalse);
    expect(find.text('Business English'), findsOneWidget);
  });

  testWidgets('suggestions outside the catalog leave the full list on', (
    tester,
  ) async {
    final provider = await _pump(tester);
    provider.setRecommendedCourseIds(['unpublished']);
    await tester.pumpAndSettle();
    expect(provider.hasRecommendations, isFalse);
    expect(provider.filteredCourses, hasLength(3));
    expect(
      find.byKey(const ValueKey('course-filter-recommended')),
      findsNothing,
    );
  });

  testWidgets('labeled Filter opens filter sheet', (tester) async {
    await _pump(tester);
    await tester.tap(find.byKey(const ValueKey('course-filter')));
    await tester.pumpAndSettle();
    expect(find.text('Filter Courses'), findsOneWidget);
    expect(find.text('Apply Filters'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });
  for (final brightness in Brightness.values) {
    testWidgets('opacity changes continuously and caps in ${brightness.name}', (
      tester,
    ) async {
      await _pump(tester, brightness: brightness);
      final scroll = tester.widget<CustomScrollView>(
        find.byType(CustomScrollView),
      );
      double alpha() => tester
          .widget<SliverAppBar>(find.byType(SliverAppBar))
          .backgroundColor!
          .a;
      expect(alpha(), 0);
      scroll.controller!.jumpTo(46);
      await tester.pump();
      expect(alpha(), closeTo(0.46, 0.005));
      scroll.controller!.jumpTo(92);
      await tester.pump();
      expect(alpha(), closeTo(0.92, 0.005));
      scroll.controller!.jumpTo(160);
      await tester.pump();
      expect(alpha(), closeTo(0.92, 0.005));
      expect(tester.takeException(), isNull);
    });
    testWidgets('header fits 320px and 2x text in ${brightness.name}', (
      tester,
    ) async {
      await _pump(
        tester,
        brightness: brightness,
        size: const Size(320, 812),
        textScale: 2,
      );
      expect(find.text('Explore Courses'), findsOneWidget);
      expect(find.text('Learn English, step by step!'), findsNothing);
      expect(find.byType(TextField).hitTestable(), findsOneWidget);
      expect(find.text('Filter').hitTestable(), findsOneWidget);
      expect(tester.takeException(), isNull);
      expect(
        tester.getRect(find.byType(TextField)).left,
        greaterThanOrEqualTo(0),
      );
      expect(tester.getRect(find.text('Filter')).right, lessThanOrEqualTo(320));
    });
  }

  group('course cards', () {
    // One level, so all four share a row and can be compared.
    final mixed = _Repository(
      pages: {
        1: [
          _course(
            'long',
            'IELTS Foundation: Band 3-4 for complete beginners',
            'A long description that never fits on one line of a card',
            enrolled: true,
          ),
          _course('short', 'Grammar', ''),
          _course('mid', 'Upper-Intermediate English', 'Skills'),
          _course('done', 'Starter', 'Short', enrolled: true),
        ],
      },
    );
    for (final size in const [
      Size(320, 640),
      Size(375, 667),
      Size(390, 844),
      Size(768, 1024),
      Size(1280, 800),
    ]) {
      for (final scale in const [1.0, 1.3, 2.0]) {
        testWidgets('fit ${size.width.toInt()}px at ${scale}x text', (
          tester,
        ) async {
          await _pump(tester, size: size, textScale: scale, repository: mixed);
          expect(tester.takeException(), isNull);
          // Every visible card's stats row sits on one line, enrolled or
          // not, one-line title or two.
          final chips = find.textContaining('12 lessons');
          expect(chips, findsWidgets);
          final tops = [
            for (final element in chips.evaluate())
              tester.getTopLeft(find.byWidget(element.widget)).dy,
          ];
          final firstRow = tops.where((top) => (top - tops.first).abs() < 120);
          for (final top in firstRow) {
            expect(top, closeTo(tops.first, 0.5));
          }
        });
      }
    }
  });
}
