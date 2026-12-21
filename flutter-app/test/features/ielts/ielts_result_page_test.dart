import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/di/service_locator.dart';
import 'package:lexilingo_app/features/ielts/data/datasources/ielts_data_source.dart';
import 'package:lexilingo_app/features/ielts/domain/entities/ielts_entities.dart';
import 'package:lexilingo_app/features/ielts/presentation/pages/ielts_result_page.dart';
import 'package:lexilingo_app/features/ielts/presentation/providers/ielts_provider.dart';

const _graded = IeltsResult(
  attemptId: 'a1',
  testTitle: 'Academic practice',
  status: 'graded',
  overallBand: 7.0,
  bands: {'listening': 8, 'reading': 7.5, 'writing': 6, 'speaking': 6.5},
  gradings: [
    IeltsGradingResult(
      skill: 'writing',
      partKey: 'writing_task_2',
      status: 'graded',
      band: 6,
      criteria: {'coherence_cohesion': 6},
      reasoning: 'The opening makes a clear argument.',
      improvements: ['Develop your examples.'],
      wordCount: 275,
    ),
  ],
  review: {
    'reading': [
      IeltsReviewItem(
        key: 'r1',
        prompt: 'Where was the letter sent?',
        isCorrect: false,
        userAnswer: 'Rome',
        correctAnswer: 'Venice',
      ),
    ],
  },
);

class _Source extends Fake implements IeltsDataSource {
  final calls = <String>[];
  IeltsResult? response = _graded;

  @override
  Future<IeltsResult> getResult(String attemptId) async {
    calls.add(attemptId);
    return response ?? (throw StateError('Offline'));
  }
}

Future<void> _open(WidgetTester tester, _Source source) async {
  sl.registerFactory<IeltsProvider>(() => IeltsProvider(dataSource: source));
  addTearDown(() => sl.unregister<IeltsProvider>());
  tester.view.physicalSize = const Size(1366, 850);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(
    const MaterialApp(home: IeltsResultPage(attemptId: 'a1')),
  );
  await tester.pump();
}

void main() {
  testWidgets(
    'expansion and scores persist across desktop and mobile result layouts',
    (tester) async {
      final source = _Source();
      await _open(tester, source);
      await tester.pumpAndSettle();
      final band = find.text('7.0');
      final writing = find.text('ielts.writingTask');
      expect(
        tester.getTopLeft(writing).dx,
        greaterThan(tester.getTopRight(band).dx),
      );
      await tester.tap(writing);
      await tester.pumpAndSettle();
      final reading = find.byKey(const PageStorageKey('review-reading'));
      await tester.ensureVisible(reading);
      await tester.pumpAndSettle();
      await tester.tap(reading);
      await tester.pumpAndSettle();
      addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
      for (final size in [
        const Size(844, 390),
        const Size(320, 568),
        const Size(1366, 850),
      ]) {
        tester.view.physicalSize = size;
        tester.platformDispatcher.textScaleFactorTestValue = size.width == 320
            ? 2
            : 1;
        await tester.pumpAndSettle();
        if (size.width < 900) {
          expect(
            tester.getTopLeft(writing).dy,
            greaterThan(tester.getBottomLeft(band).dy),
          );
        }
        expect(
          find.text('The opening makes a clear argument.'),
          findsOneWidget,
        );
        expect(find.text('Where was the letter sent?'), findsOneWidget);
        expect(find.text('ielts.correctAnswer'), findsOneWidget);
        expect(tester.takeException(), isNull);
      }
      expect(source.calls, ['a1']);
    },
  );

  testWidgets(
    'manual refresh retains partial scores on error and replaces pending and failed gradings on success',
    (tester) async {
      final source = _Source()
        ..response = const IeltsResult(
          attemptId: 'a1',
          status: 'submitted',
          bands: {'reading': 8.5},
          gradings: [
            IeltsGradingResult(
              skill: 'writing',
              partKey: 'writing_task_1',
              status: 'pending',
            ),
            IeltsGradingResult(
              skill: 'speaking',
              partKey: 'speaking_part_1',
              status: 'failed',
            ),
          ],
        );
      await _open(tester, source);
      expect(find.text('ielts.beingGraded'), findsOneWidget);
      expect(find.text('ielts.gradingFailed'), findsOneWidget);
      expect(find.text('ielts.overallBandNeedsAll'), findsOneWidget);
      source.response = null;
      await tester.tap(find.byIcon(Icons.refresh));
      await tester.pump();
      expect(find.text('8.5'), findsOneWidget);
      expect(find.text('ielts.errorGeneric'), findsOneWidget);
      source.response = _graded;
      await tester.tap(find.byIcon(Icons.refresh));
      await tester.pumpAndSettle();
      expect(find.text('7.0'), findsOneWidget);
      expect(find.text('ielts.errorGeneric'), findsNothing);
      expect(find.text('ielts.awaitingGrading'), findsNothing);
      expect(find.text('ielts.gradingFailed'), findsNothing);
      expect(source.calls, ['a1', 'a1', 'a1']);
    },
  );
}
