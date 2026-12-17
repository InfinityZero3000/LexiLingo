// ignore_for_file: implementation_imports
import 'dart:convert';
import 'dart:io';

import 'package:dartz/dartz.dart';
import 'package:easy_localization/src/localization.dart';
import 'package:easy_localization/src/translations.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/features/recommendations/domain/entities/recommendation_item.dart';
import 'package:lexilingo_app/features/recommendations/domain/repositories/recommendations_repository.dart';
import 'package:lexilingo_app/features/recommendations/presentation/providers/recommendations_provider.dart';
import 'package:lexilingo_app/features/recommendations/presentation/widgets/recommended_for_you_section.dart';
import 'package:provider/provider.dart';

class _Repo implements RecommendationsRepository {
  _Repo(this.responses);
  final List<Either<Failure, Recommendations>> responses;
  int calls = 0;

  @override
  Future<Either<Failure, Recommendations>> getHome({
    required int limit,
  }) async =>
      responses[calls++ < responses.length ? calls - 1 : responses.length - 1];
}

RecommendationItem _item(
  String id,
  RecommendationKind kind, {
  String? code,
  Map<String, String> args = const {},
  String? courseId,
}) => RecommendationItem(
  id: id,
  kind: kind,
  title: 'Title $id',
  reasonCode: code,
  reasonArgs: args,
  courseId: courseId,
);

Either<Failure, Recommendations> _ok(List<RecommendationItem> items) =>
    Right(Recommendations(items: items));

Future<RecommendationsProvider> _pump(
  WidgetTester tester,
  _Repo repo, {
  RecommendationOpener? onOpen,
}) async {
  final provider = RecommendationsProvider(repository: repo);
  addTearDown(provider.dispose);
  await provider.load();
  await tester.pumpWidget(
    ChangeNotifierProvider.value(
      value: provider,
      child: MaterialApp(
        home: Scaffold(
          body: SingleChildScrollView(
            child: onOpen == null
                ? const RecommendedForYouSection()
                : RecommendedForYouSection(onOpen: onOpen),
          ),
        ),
      ),
    ),
  );
  await tester.pump();
  return provider;
}

void main() {
  setUp(() {
    Map<String, dynamic> table(String c) =>
        jsonDecode(File('assets/i18n/$c.json').readAsStringSync())
            as Map<String, dynamic>;
    Localization.load(
      const Locale('en'),
      translations: Translations(table('en')),
      fallbackTranslations: Translations(table('en')),
    );
  });

  testWidgets('shows the rows with a localized reason, never the raw code', (
    tester,
  ) async {
    await _pump(
      tester,
      _Repo([
        _ok([
          _item('a', RecommendationKind.course, code: 'due'),
          _item(
            'b',
            RecommendationKind.course,
            code: 'topic',
            args: {'topic': 'grammar'},
          ),
          _item(
            'c',
            RecommendationKind.course,
            code: 'level',
            args: {'level': 'B1'},
          ),
        ]),
      ]),
    );

    expect(find.text('Recommended for you'), findsOneWidget);
    expect(find.text('Title a'), findsOneWidget);
    expect(find.text('Due for review'), findsOneWidget);
    expect(find.text('You often study grammar'), findsOneWidget);
    expect(find.text('Fits your B1 level'), findsOneWidget);
  });

  testWidgets(
    'an unknown or null code, or a missing argument, reads as the default',
    (tester) async {
      await _pump(
        tester,
        _Repo([
          _ok([
            _item('a', RecommendationKind.course, code: 'brand_new'),
            _item('b', RecommendationKind.course),
            _item('c', RecommendationKind.course, code: 'topic'),
          ]),
        ]),
      );

      expect(find.text('Picked for you'), findsNWidgets(3));
    },
  );

  testWidgets('hides the whole section when there is nothing to recommend', (
    tester,
  ) async {
    await _pump(tester, _Repo([_ok([])]));

    expect(find.text('Recommended for you'), findsNothing);
    expect(find.byType(InkWell), findsNothing);
  });

  testWidgets('hides the section when the first load fails', (tester) async {
    await _pump(tester, _Repo([const Left(NetworkFailure('offline'))]));

    expect(find.text('Recommended for you'), findsNothing);
    expect(find.text('Try Again'), findsNothing);
  });

  testWidgets('a failed reload keeps the rows on screen', (tester) async {
    final repo = _Repo([
      _ok([_item('a', RecommendationKind.course)]),
      const Left(NetworkFailure('offline')),
    ]);
    final provider = await _pump(tester, repo);

    await provider.load();
    await tester.pump();

    expect(repo.calls, 2);
    expect(provider.error, isNotNull);
    expect(find.text('Title a'), findsOneWidget);
  });

  testWidgets('tapping a row opens that item', (tester) async {
    final opened = <RecommendationItem>[];
    await _pump(
      tester,
      _Repo([
        _ok([
          _item('l1', RecommendationKind.lesson, courseId: 'c1'),
          _item('c2', RecommendationKind.course),
        ]),
      ]),
      onOpen: (_, item) => opened.add(item),
    );

    await tester.tap(find.text('Title l1'));
    await tester.tap(find.text('Title c2'));

    expect(opened.map((i) => i.id), ['l1', 'c2']);
    expect(opened.first.courseId, 'c1');
  });
}
