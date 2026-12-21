import 'dart:convert';
import 'dart:io';

import 'package:easy_localization/easy_localization.dart';
import 'package:dartz/dartz.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/features/level/data/datasources/proficiency_data_source.dart';
import 'package:lexilingo_app/features/level/domain/entities/proficiency_entity.dart';
import 'package:lexilingo_app/features/level/presentation/providers/proficiency_provider.dart';
import 'package:lexilingo_app/features/practice/presentation/pages/practice_lab_page.dart';
import 'package:lexilingo_app/features/practice/presentation/widgets/practice_lab_models.dart';
import 'package:lexilingo_app/features/vocabulary/domain/repositories/vocabulary_repository.dart';
import 'package:lexilingo_app/features/vocabulary/vocabulary_di.dart'
    as vocab_di;
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _DiskAssetLoader extends AssetLoader {
  const _DiskAssetLoader();

  @override
  Future<Map<String, dynamic>?> load(String path, Locale locale) async =>
      jsonDecode(File('$path/${locale.languageCode}.json').readAsStringSync())
          as Map<String, dynamic>;
}

class _DataSource implements ProficiencyDataSource {
  _DataSource(this.profile);

  final ProficiencyProfile profile;

  @override
  Future<ProficiencyProfile> getProfile() async => profile;

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _StatsRepository extends Fake implements VocabularyRepository {
  _StatsRepository(this.due);

  int due;

  @override
  Future<Either<Failure, Map<String, dynamic>>> getVocabularyStats() async =>
      Right({'due_for_review': due});
}

SkillScore _score(SkillType skill, {double score = 0, int exercises = 0}) =>
    SkillScore(
      skill: skill,
      score: score,
      confidence: exercises / 50,
      estimatedLevel: 'A1',
      accuracy: 0,
      trend: 'stable',
      exercisesCompleted: exercises,
    );

ProficiencyProfile _profile(List<SkillScore> scores) => ProficiencyProfile(
  userId: 'u1',
  assessedLevel: 'A2',
  overallScore: 0,
  totalXp: 0,
  skills: {for (final s in scores) s.skill: s},
  exercisesCompleted: 0,
  correctExercises: 0,
  accuracy: 0,
  lessonsCompleted: 0,
);

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUpAll(() async {
    SharedPreferences.setMockInitialValues({});
    await EasyLocalization.ensureInitialized();
  });

  Future<void> pumpLab(
    WidgetTester tester,
    ProficiencyProfile profile, {
    double width = 375,
    double height = 812,
    double textScale = 1,
    ThemeData? theme,
  }) async {
    tester.view.physicalSize = Size(width, height);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(
      EasyLocalization(
        supportedLocales: const [Locale('en')],
        path: 'assets/i18n',
        fallbackLocale: const Locale('en'),
        startLocale: const Locale('en'),
        useOnlyLangCode: true,
        assetLoader: const _DiskAssetLoader(),
        child: Builder(
          builder: (context) => ChangeNotifierProvider(
            create: (_) =>
                ProficiencyProvider(dataSource: _DataSource(profile)),
            child: MaterialApp(
              theme: theme,
              builder: (context, child) => MediaQuery(
                data: MediaQuery.of(
                  context,
                ).copyWith(textScaler: TextScaler.linear(textScale)),
                child: child!,
              ),
              locale: context.locale,
              supportedLocales: context.supportedLocales,
              localizationsDelegates: context.localizationDelegates,
              home: const PracticeLabPage(),
              routes: {
                '/vocabulary/review': (_) => const Scaffold(body: BackButton()),
              },
            ),
          ),
        ),
      ),
    );
    for (var i = 0; i < 4; i++) {
      await tester.pump(const Duration(milliseconds: 100));
    }
  }

  testWidgets('a new learner sees a hint, never a "0 focus skills" tile', (
    tester,
  ) async {
    // The backend zero-fills all six skills for a fresh account.
    await pumpLab(
      tester,
      _profile([for (final skill in SkillType.values) _score(skill)]),
    );

    expect(find.text('Focus skills'), findsNothing);
    expect(find.text('0'), findsNothing);
    expect(
      find.textContaining('your focus skills will show up here'),
      findsOneWidget,
    );
    // Starter cards are still offered — just not sold as a diagnosis.
    expect(find.text('Recommended practice'), findsOneWidget);
  });

  testWidgets('200% text: the hero and cards fit on a phone', (tester) async {
    await pumpLab(
      tester,
      _profile([for (final skill in SkillType.values) _score(skill)]),
      width: 320,
      textScale: 2,
    );

    await tester.scrollUntilVisible(find.text('All skill labs'), 400);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'desktop keeps the catalog and updates suggestions after review',
    (tester) async {
      final stats = _StatsRepository(5);
      vocab_di.getIt.registerSingleton<VocabularyRepository>(stats);
      addTearDown(() => vocab_di.getIt.reset());
      await pumpLab(tester, _profile([]), width: 1440, height: 900);

      final catalog = tester.getTopLeft(find.text('All skill labs'));
      final suggestions = tester.getTopRight(find.text('Recommended practice'));
      expect(catalog.dx, greaterThan(suggestions.dx));
      final vocabulary = find.text('Vocabulary');
      expect(vocabulary, findsNWidgets(2));
      final pick = vocabulary.first;
      expect(tester.getTopLeft(pick).dx, lessThan(catalog.dx));

      await tester.tap(pick);
      await tester.pumpAndSettle();
      stats.due = 0;
      await tester.tap(find.byType(BackButton));
      await tester.pumpAndSettle();
      expect(vocabulary, findsOneWidget);
      expect(
        tester.getTopLeft(vocabulary).dx,
        greaterThanOrEqualTo(catalog.dx),
      );
      expect(tester.takeException(), isNull);
    },
  );

  for (final brightness in Brightness.values) {
    testWidgets('level panel follows the $brightness color scheme', (
      tester,
    ) async {
      final theme = ThemeData(
        brightness: brightness,
        colorSchemeSeed: Colors.indigo,
      );
      await pumpLab(
        tester,
        _profile([_score(SkillType.reading, score: 30, exercises: 9)]),
        theme: theme,
      );

      final level = find.textContaining(RegExp(r'CEFR\s+A2'));
      final panel = find
          .ancestor(of: level, matching: find.byType(Material))
          .first;
      final colors = theme.colorScheme;
      expect(tester.widget<Material>(panel).color, colors.surface);
      expect(tester.widget<Text>(level).style?.color, colors.onSurface);
      expect(
        tester.widget<Text>(find.text('Focus skills')).style?.color,
        colors.onSurface,
      );
      expect(tester.widget<Text>(find.text('1')).style?.color, colors.primary);
    });
  }

  testWidgets('measured weaknesses show their real count', (tester) async {
    await pumpLab(
      tester,
      _profile([
        _score(SkillType.reading, score: 30, exercises: 9),
        _score(SkillType.writing), // unmeasured: must not be counted
      ]),
    );

    expect(find.text('Focus skills'), findsOneWidget);
    expect(find.text('1'), findsOneWidget);
    expect(
      find.textContaining('your focus skills will show up here'),
      findsNothing,
    );
  });

  testWidgets('the focus pill sits next to the skill title on a phone', (
    tester,
  ) async {
    await pumpLab(
      tester,
      _profile([_score(SkillType.reading, score: 30, exercises: 9)]),
      height: 1600,
    );

    final titleGroup = find.widgetWithText(Wrap, 'Reading').first;
    final title = find.descendant(
      of: titleGroup,
      matching: find.text('Reading'),
    );
    final pill = find.descendant(of: titleGroup, matching: find.text('Focus'));
    final titleRect = tester.getRect(title);
    final pillRect = tester.getRect(pill);

    expect(pillRect.center.dy, closeTo(titleRect.center.dy, 1));
    expect(pillRect.left - titleRect.right, inInclusiveRange(0, 20));
  });

  group('vocabulary suggestion follows what is actually due', () {
    Future<void> pumpWithDue(WidgetTester tester, int due) async {
      vocab_di.getIt.registerSingleton<VocabularyRepository>(
        _StatsRepository(due),
      );
      addTearDown(() => vocab_di.getIt.reset());
      await pumpLab(
        tester,
        _profile([for (final s in SkillType.values) _score(s)]),
        height: 3000,
      );
    }

    testWidgets('words due: the review card is suggested and listed', (
      tester,
    ) async {
      await pumpWithDue(tester, 5);

      expect(find.text('Vocabulary'), findsNWidgets(2));
    });

    testWidgets('nothing due: the review card is only in the full list', (
      tester,
    ) async {
      await pumpWithDue(tester, 0);

      expect(find.text('Vocabulary'), findsOneWidget);
      expect(find.text('Recommended practice'), findsOneWidget);
    });
  });

  testWidgets(
    'a verified profile shows the level and each skill icon without badge art',
    (tester) async {
      await pumpLab(tester, _profile([]), width: 1440, height: 900);
      expect(find.textContaining(RegExp(r'CEFR\s+A2')), findsOneWidget);
      for (final item in buildPracticeLabItems()) {
        expect(find.byIcon(item.icon), findsWidgets, reason: item.titleKey);
      }
      for (final image in tester.widgetList<Image>(find.byType(Image))) {
        final provider = image.image;
        final source = provider is ResizeImage
            ? provider.imageProvider
            : provider;
        if (source is AssetImage) {
          expect(source.assetName, isNot(startsWith('assets/badges/')));
        }
      }
    },
  );

  testWidgets('a self-selected level is never shown as an earned badge', (
    tester,
  ) async {
    await pumpLab(
      tester,
      ProficiencyProfile.fromJson({
        'user_id': 'u1',
        'assessed_level': 'C2',
        'certified_level': 'A1',
        'level_verified': false,
      }),
    );
    expect(
      find.textContaining('not yet verified (certified A1)'),
      findsOneWidget,
    );
    expect(
      find.image(const AssetImage('assets/badges/cefr-c2.png')),
      findsNothing,
    );
    expect(find.text('CEFR  C2'), findsNothing);
  });
}
