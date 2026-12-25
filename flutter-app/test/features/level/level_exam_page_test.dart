import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/features/level/data/datasources/proficiency_data_source.dart';
import 'package:lexilingo_app/features/level/presentation/pages/level_exam_page.dart';
import 'package:lexilingo_app/features/level/presentation/providers/level_exam_provider.dart';
import 'package:provider/provider.dart';

class _Source extends ProficiencyDataSource {
  _Source(this.eligibility) : super(apiClient: ApiClient(enableLogging: false));

  Map<String, dynamic> eligibility;
  Map<String, String>? submitted;
  List<Map<String, dynamic>> sections = [
    {'level': 'A2', 'correct': 1, 'total': 2, 'passed': false},
  ];

  @override
  Future<Map<String, dynamic>> getLevelExamEligibility() async => eligibility;

  @override
  Future<Map<String, dynamic>> startLevelExam() async => {
    'attempt_id': 'a1',
    'expires_at': DateTime.now()
        .add(const Duration(minutes: 10))
        .toUtc()
        .toIso8601String(),
    'answers': <String, dynamic>{},
    'sections': [
      {
        'level': 'A2',
        'questions': [
          {
            'id': 'q1',
            'prompt': 'First prompt',
            'options': ['right', 'wrong'],
          },
          {
            'id': 'q2',
            'prompt': 'Second prompt',
            'options': ['right', 'wrong'],
          },
        ],
      },
    ],
  };

  @override
  Future<Map<String, dynamic>> submitLevelExam(
    String id,
    Map<String, String> answers,
  ) async {
    submitted = answers;
    return {
      'passed': false,
      'retry_at': '2026-11-16T10:00:00Z',
      'sections': sections,
    };
  }
}

class _ExcusedSource extends _Source {
  _ExcusedSource(super.eligibility);

  @override
  Future<Map<String, dynamic>> submitLevelExam(
    String id,
    Map<String, String> answers,
  ) async => {
    'passed': false,
    'status': 'excused',
    'retry_at': null,
    'sections': [
      {'level': 'A2', 'hidden': true, 'passed': false, 'graded': true},
    ],
  };
}

class _VoidSource extends _Source {
  _VoidSource(super.eligibility);

  @override
  Future<Map<String, dynamic>> submitLevelExam(
    String id,
    Map<String, String> answers,
  ) async => {
    'passed': false,
    'void': true,
    'retry_at': null,
    'sections': [
      {'level': 'A2', 'hidden': true, 'passed': false, 'graded': false},
    ],
  };
}

Future<void> _pump(WidgetTester tester, _Source source) async {
  tester.view.physicalSize = const Size(600, 1000);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(
    ChangeNotifierProvider(
      create: (_) => LevelExamProvider(dataSource: source),
      child: const MaterialApp(home: LevelExamPage()),
    ),
  );
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('a cooldown is its own message', (tester) async {
    await _pump(
      tester,
      _Source({
        'available': false,
        'reason': 'cooldown',
        'retry_at': '2026-11-16T10:00:00Z',
      }),
    );
    expect(find.text('levelExam.gateCooldown'), findsOneWidget);
  });

  testWidgets('a bank the learner has seen recently is its own message', (
    tester,
  ) async {
    await _pump(
      tester,
      _Source({
        'available': false,
        'reason': 'pool_exhausted',
        'retry_at': '2027-01-10T10:00:00Z',
      }),
    );
    expect(find.text('levelExam.gatePoolExhausted'), findsOneWidget);
    expect(find.text('levelExam.gateError'), findsNothing);
  });

  testWidgets('sitting the exam: answer every question, then submit', (
    tester,
  ) async {
    final source = _Source({
      'available': true,
      'reason': 'ready',
      'target_level': 'A2',
    });
    await _pump(tester, source);

    await tester.tap(find.text('levelExam.start'));
    await tester.pumpAndSettle();
    expect(find.text('First prompt'), findsOneWidget);

    await tester.tap(find.text('right'));
    await tester.pump();
    await tester.tap(find.text('levelExam.next'));
    await tester.pumpAndSettle();
    expect(find.text('Second prompt'), findsOneWidget);

    // Submit stays disabled until every question has an answer.
    final submit = find.widgetWithText(FilledButton, 'levelExam.submit');
    expect(tester.widget<FilledButton>(submit).onPressed, isNull);

    await tester.tap(find.text('wrong'));
    await tester.pump();
    expect(tester.widget<FilledButton>(submit).onPressed, isNotNull);

    await tester.tap(submit);
    await tester.pumpAndSettle();

    expect(source.submitted, {'q1': 'right', 'q2': 'wrong'});
    expect(find.text('levelExam.failedTitle'), findsOneWidget);
    expect(find.text('levelExam.retryAt'), findsOneWidget);
  });

  testWidgets('the failed section and those above it show no score', (
    tester,
  ) async {
    final source =
        _Source({'available': true, 'reason': 'ready', 'target_level': 'A2'})
          ..sections = [
            {
              'level': 'A2',
              'correct': 2,
              'total': 2,
              'passed': true,
              'hidden': false,
            },
            {'level': 'B1', 'hidden': true, 'passed': false, 'graded': true},
            {'level': 'B2', 'hidden': true},
          ];
    await _pump(tester, source);
    await tester.tap(find.text('levelExam.start'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('right'));
    await tester.pump();
    await tester.tap(find.text('levelExam.next'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('right'));
    await tester.pump();
    await tester.tap(find.widgetWithText(FilledButton, 'levelExam.submit'));
    await tester.pumpAndSettle();

    expect(find.text('levelExam.sectionRow'), findsOneWidget);
    expect(find.text('levelExam.sectionFailedHidden'), findsOneWidget);
    expect(find.text('levelExam.sectionHidden'), findsOneWidget);
    expect(find.byIcon(Icons.lock_outline_rounded), findsOneWidget);
    expect(find.byIcon(Icons.cancel_rounded), findsOneWidget);
  });

  testWidgets('a void sitting says it did not count, not that it failed', (
    tester,
  ) async {
    final source = _VoidSource({
      'available': true,
      'reason': 'ready',
      'target_level': 'A2',
    });
    await _pump(tester, source);
    await tester.tap(find.text('levelExam.start'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('right'));
    await tester.pump();
    await tester.tap(find.text('levelExam.next'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('right'));
    await tester.pump();
    await tester.tap(find.widgetWithText(FilledButton, 'levelExam.submit'));
    await tester.pumpAndSettle();

    expect(find.text('levelExam.voidTitle'), findsOneWidget);
    expect(find.text('levelExam.voidBody'), findsOneWidget);
    expect(find.text('levelExam.sectionUngraded'), findsOneWidget);
    expect(find.text('levelExam.sectionFailedHidden'), findsNothing);
    expect(find.text('levelExam.failedTitle'), findsNothing);
    expect(find.text('levelExam.retryAt'), findsNothing);
  });

  testWidgets('an excused sitting says it does not count toward the wait', (
    tester,
  ) async {
    final source = _ExcusedSource({
      'available': true,
      'reason': 'ready',
      'target_level': 'A2',
    });
    await _pump(tester, source);
    await tester.tap(find.text('levelExam.start'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('right'));
    await tester.pump();
    await tester.tap(find.text('levelExam.next'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('right'));
    await tester.pump();
    await tester.tap(find.widgetWithText(FilledButton, 'levelExam.submit'));
    await tester.pumpAndSettle();

    expect(find.text('levelExam.voidTitle'), findsOneWidget);
    expect(find.text('levelExam.excusedBody'), findsOneWidget);
    expect(find.text('levelExam.retryAt'), findsNothing);
  });
}
