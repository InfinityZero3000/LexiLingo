import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:dartz/dartz.dart' show Either, Left, Right;
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/user_vocabulary_entity.dart';
import 'package:lexilingo_app/features/vocabulary/domain/entities/vocabulary_item_entity.dart';
import 'package:lexilingo_app/features/vocabulary/domain/repositories/vocabulary_repository.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/screens/word_of_day_screen.dart';
import 'package:lexilingo_app/features/voice/presentation/widgets/speak_button.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _Loader extends AssetLoader {
  const _Loader();
  @override
  Future<Map<String, dynamic>> load(String path, Locale locale) async =>
      jsonDecode(File('$path/${locale.languageCode}.json').readAsStringSync())
          as Map<String, dynamic>;
}

const _translation = 'Khả năng xoay xở';
const _example =
    'She showed great resourcefulness when the train was cancelled.';
final _word = VocabularyItemEntity(
  id: 'word-1',
  word: 'resourcefulness',
  definition: 'The ability to find clever ways to overcome difficulties.',
  translation: const {
    'vi': _translation,
    'definitions': {'vi': '  $_translation '},
    'examples': [
      _example,
      '  ',
      ' $_example  ',
      'We relied on our resourcefulness to finish the project.',
    ],
  },
  pronunciation: '/rɪˈsɔːsfəlnəs/',
  partOfSpeech: 'noun',
  difficultyLevel: 'C1',
  tags: const ['skills', ' ', 'everyday English', 'skills'],
  createdAt: DateTime(2026),
);

class _Repo extends Fake implements VocabularyRepository {
  int loads = 0;
  bool failSave = false;
  bool alreadySaved = false;
  final saves = <(String, String?)>[];
  final pending = Completer<void>();
  @override
  Future<Either<Failure, VocabularyItemEntity>> getWordOfDay() async {
    loads++;
    return Right(_word);
  }

  @override
  Future<Either<Failure, UserVocabularyEntity>> addToCollection(
    String vocabularyId, {
    String? source,
  }) async {
    saves.add((vocabularyId, source));
    await pending.future;
    if (failSave) return const Left(ServerFailure());
    return Right(
      UserVocabularyEntity(
        id: 'saved',
        alreadyInCollection: alreadySaved,
        userId: 'user',
        vocabularyId: vocabularyId,
        status: VocabularyStatus.learning,
        nextReviewDate: DateTime(2026),
        addedAt: DateTime(2026),
      ),
    );
  }
}

Future<_Repo> _open(
  WidgetTester tester, {
  Size size = const Size(1366, 850),
  double scale = 1,
  ThemeData? theme,
}) async {
  final repo = _Repo();
  sl.registerSingleton<VocabularyRepository>(repo);
  addTearDown(() => sl.unregister<VocabularyRepository>());
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(
    EasyLocalization(
      supportedLocales: const [Locale('vi')],
      path: 'assets/i18n',
      startLocale: const Locale('vi'),
      useOnlyLangCode: true,
      assetLoader: const _Loader(),
      child: Builder(
        builder: (context) => MaterialApp(
          theme: theme,
          locale: context.locale,
          supportedLocales: context.supportedLocales,
          localizationsDelegates: context.localizationDelegates,
          builder: (context, child) => MediaQuery(
            data: MediaQuery.of(
              context,
            ).copyWith(textScaler: TextScaler.linear(scale)),
            child: child!,
          ),
          home: const WordOfDayScreen(),
        ),
      ),
    ),
  );
  await tester.pumpAndSettle();
  return repo;
}

void main() {
  setUpAll(() async {
    SharedPreferences.setMockInitialValues({});
    await EasyLocalization.ensureInitialized();
  });
  for (final brightness in Brightness.values) {
    testWidgets('word, IPA and audio follow the $brightness theme', (
      tester,
    ) async {
      final theme = ThemeData(
        brightness: brightness,
        colorSchemeSeed: Colors.teal,
      );
      await _open(tester, theme: theme, size: const Size(360, 800));
      final colors = theme.colorScheme;
      final word = find.text(_word.word);
      final panel = find
          .ancestor(of: word, matching: find.byType(Material))
          .first;
      expect(tester.widget<Material>(panel).color, colors.surface);
      expect(tester.widget<Text>(word).style?.color, colors.onSurface);
      final ipa = tester.widget<Text>(find.text(_word.pronunciation!));
      expect(ipa.style?.color, colors.onSurfaceVariant);
      expect(find.text(_word.difficultyLevel), findsOneWidget);
      final audio = tester.widget<SpeakButton>(find.byType(SpeakButton));
      expect(audio.text, _word.word);
      expect(audio.iconColor, colors.onPrimaryContainer);
      expect(audio.color, colors.primaryContainer);
    });
  }

  testWidgets(
    'deduplicates translations, tags and examples without reloading on resize',
    (tester) async {
      final repo = await _open(tester);
      final word = find.text(_word.word);
      final details = find.text(_word.definition);
      expect(find.text(_translation), findsOneWidget);
      expect(find.textContaining(_example), findsOneWidget);
      expect(find.text('#skills'), findsOneWidget);
      expect(
        tester.getTopLeft(details).dx,
        greaterThan(tester.getTopRight(word).dx),
      );
      for (final size in [const Size(844, 390), const Size(390, 844)]) {
        tester.view.physicalSize = size;
        await tester.pumpAndSettle();
        expect(
          tester.getTopLeft(details).dy,
          greaterThan(tester.getBottomLeft(word).dy),
        );
        expect(tester.takeException(), isNull);
      }
      expect(repo.loads, 1);
    },
  );

  testWidgets(
    'a pending save cannot be submitted twice at 320px and double text size',
    (tester) async {
      final repo = await _open(tester, size: const Size(320, 640), scale: 2);
      final save = find.bySubtype<FilledButton>();
      await tester.ensureVisible(save);
      await tester.pumpAndSettle();
      await tester.tap(save);
      await tester.tap(save);
      await tester.pump();
      expect(repo.saves, [(_word.id, 'word_of_day')]);
      expect(tester.widget<FilledButton>(save).onPressed, isNull);
      repo.pending.complete();
      await tester.pumpAndSettle();
      expect(find.byIcon(Icons.check_circle_rounded), findsOneWidget);
      expect(tester.widget<FilledButton>(save).onPressed, isNull);
      expect(tester.takeException(), isNull);
    },
  );
  testWidgets('retrying a failed save accepts an existing collection entry', (
    tester,
  ) async {
    final repo = await _open(tester);
    repo.pending.complete();
    repo.failSave = true;
    final save = find.bySubtype<FilledButton>();
    await tester.tap(save);
    await tester.pumpAndSettle();
    expect(tester.widget<FilledButton>(save).onPressed, isNotNull);
    expect(find.byIcon(Icons.check_circle_rounded), findsNothing);
    repo.failSave = false;
    repo.alreadySaved = true;
    await tester.tap(save);
    await tester.pumpAndSettle();
    expect(repo.saves, hasLength(2));
    expect(tester.widget<FilledButton>(save).onPressed, isNull);
    expect(find.byIcon(Icons.check_circle_rounded), findsOneWidget);
  });
}
