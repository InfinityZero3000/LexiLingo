// An "in progress" attempt has no bands yet, so routing its history tile to
// the result page was a dead end. Tapping it must resume the sitting instead.

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/features/ielts/data/datasources/ielts_data_source.dart';
import 'package:lexilingo_app/features/ielts/domain/entities/ielts_entities.dart';
import 'package:lexilingo_app/features/ielts/presentation/pages/ielts_result_page.dart';
import 'package:lexilingo_app/features/ielts/presentation/pages/ielts_sitting_page.dart';
import 'package:lexilingo_app/features/ielts/presentation/pages/ielts_tests_page.dart';
import 'package:lexilingo_app/features/ielts/presentation/providers/ielts_provider.dart';

class _StubDataSource extends IeltsDataSource {
  _StubDataSource() : super(apiClient: ApiClient());

  bool showCatalog = false;
  bool hasHistory = true;
  int historyReads = 0;
  final previews = <String>[];
  final starts = <String>[];

  @override
  Future<List<IeltsTestSummary>> listTests({String? testType}) async => [
    if (showCatalog)
      for (final i in [1, 2])
        IeltsTestSummary(
          id: 'paper-$i',
          title: 'Practice paper $i',
          testType: 'academic',
          skillScope: 'full',
          targetBand: '7.0',
          sectionCount: 4,
          questionCount: 40,
          durationMinutes: 150,
        ),
  ];

  @override
  Future<IeltsPaper> getTestPaper(String testId) async {
    previews.add(testId);
    return const IeltsPaper(
      sections: [
        IeltsSection(
          skill: IeltsSkill.reading,
          durationMinutes: 60,
          parts: [IeltsPart()],
        ),
        IeltsSection(
          skill: IeltsSkill.writing,
          durationMinutes: 60,
          parts: [IeltsPart()],
        ),
      ],
    );
  }

  @override
  Future<List<Map<String, dynamic>>> listAttempts({int limit = 20}) async {
    historyReads++;
    return [
      if (hasHistory)
        {
          'attempt_id': 'attempt-1',
          'test_id': 'test-1',
          'test_title': 'Academic Paper 1',
          'status': 'in_progress',
          'skill_scope': 'full',
          'overall_band': null,
        },
    ];
  }

  @override
  Future<IeltsAttemptState> startAttempt(
    String testId, {
    String skillScope = 'full',
  }) async {
    starts.add(testId);
    hasHistory = true;
    return const IeltsAttemptState(
      attemptId: 'attempt-1',
      status: 'in_progress',
      skillScope: 'full',
      paper: IeltsPaper(
        sections: [
          IeltsSection(
            skill: IeltsSkill.reading,
            parts: [IeltsPart(order: 1, passageTitle: 'Resumed passage')],
          ),
        ],
      ),
    );
  }
}

void main() {
  late _StubDataSource source;
  setUp(() {
    source = _StubDataSource();
    sl.registerFactory<IeltsProvider>(() => IeltsProvider(dataSource: source));
  });

  tearDown(() => sl.reset());

  Future<void> open(WidgetTester tester) async {
    source.showCatalog = true;
    tester.view.physicalSize = const Size(1366, 850);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(const MaterialApp(home: IeltsTestsPage()));
    await tester.pumpAndSettle();
  }

  testWidgets(
    'history moves above the catalog on phones and refreshes after a sitting',
    (tester) async {
      await open(tester);
      final history = find.text('Academic Paper 1');
      final tests = find.text('ielts.availableTests');
      expect(
        tester.getTopLeft(history).dx,
        greaterThan(tester.getTopRight(tests).dx),
      );
      for (final size in [const Size(844, 390), const Size(390, 844)]) {
        tester.view.physicalSize = size;
        await tester.pumpAndSettle();
        expect(
          tester.getTopLeft(tests).dy,
          greaterThan(tester.getBottomLeft(history).dy),
        );
      }
      expect(source.historyReads, 1);
      tester.view.physicalSize = const Size(1366, 850);
      await tester.pumpAndSettle();
      await tester.tap(find.text('Practice paper 1'));
      await tester.pumpAndSettle();
      expect(source.previews, ['paper-1']);
      expect(source.starts, isEmpty);
      tester.view.physicalSize = const Size(390, 844);
      await tester.pumpAndSettle();
      expect(source.previews, ['paper-1']);
      await tester.tap(find.text('ielts.previewStart'));
      await tester.pumpAndSettle();
      expect(source.starts, ['paper-1']);
      tester.view.physicalSize = const Size(1366, 850);
      await tester.pumpAndSettle();
      Navigator.of(tester.element(find.byType(IeltsSittingPage))).pop();
      await tester.pumpAndSettle();
      expect(source.historyReads, 2);
      expect(history, findsOneWidget);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'without history two papers share one row and a small preview can be dismissed without starting',
    (tester) async {
      source.hasHistory = false;
      await open(tester);
      final first = find.text('Practice paper 1');
      final second = find.text('Practice paper 2');
      expect(tester.getTopLeft(first).dy, tester.getTopLeft(second).dy);
      expect(
        tester.getTopLeft(second).dx,
        greaterThan(tester.getTopRight(first).dx),
      );
      addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
      tester.view.physicalSize = const Size(320, 568);
      tester.platformDispatcher.textScaleFactorTestValue = 2;
      await tester.pumpAndSettle();
      expect(
        tester.getTopLeft(second).dy,
        greaterThan(tester.getBottomLeft(first).dy),
      );
      await tester.ensureVisible(first);
      await tester.pumpAndSettle();
      await tester.tap(first);
      await tester.pumpAndSettle();
      expect(find.text('ielts.previewStart').hitTestable(), findsOneWidget);
      expect(find.text('ielts.skillWriting'), findsOneWidget);
      expect(source.previews, ['paper-1']);
      await tester.binding.handlePopRoute();
      await tester.pumpAndSettle();
      expect(source.starts, isEmpty);
      expect(source.historyReads, 1);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'tapping an in-progress history tile resumes the sitting, not the result page',
    (tester) async {
      await tester.pumpWidget(const MaterialApp(home: IeltsTestsPage()));
      await tester.pumpAndSettle();

      expect(find.text('ielts.historyInProgress'), findsOneWidget);

      await tester.tap(find.text('Academic Paper 1'));
      await tester.pumpAndSettle();

      expect(find.byType(IeltsSittingPage), findsOneWidget);
      expect(find.byType(IeltsResultPage), findsNothing);
      expect(find.text('Resumed passage'), findsOneWidget);
    },
  );
}
