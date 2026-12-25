import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/features/level/data/datasources/proficiency_data_source.dart';
import 'package:lexilingo_app/features/level/presentation/pages/placement_test_page.dart';
import 'package:lexilingo_app/features/level/presentation/providers/placement_test_provider.dart';
import 'package:provider/provider.dart';

class _Finished extends PlacementTestProvider {
  _Finished({this.extra = const {}})
    : super(
        dataSource: ProficiencyDataSource(
          apiClient: ApiClient(enableLogging: false),
        ),
      );

  final Map<String, dynamic> extra;

  @override
  Map<String, dynamic>? get result => {
    'assessed_level': 'B1',
    'score_percentage': 60,
    'correct_count': 12,
    'total_questions': 20,
    ...extra,
  };

  @override
  Future<void> loadTest() async {}

  @override
  void reset() {}
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('leaving the result page by back still reports a finished test', (
    tester,
  ) async {
    bool? popped;
    await tester.pumpWidget(
      MaterialApp(
        home: Builder(
          builder: (context) => Scaffold(
            body: TextButton(
              onPressed: () async {
                popped = await Navigator.of(context).push<bool>(
                  MaterialPageRoute(
                    builder: (_) =>
                        ChangeNotifierProvider<PlacementTestProvider>(
                          create: (_) => _Finished(),
                          child: const PlacementTestPage(),
                        ),
                  ),
                );
              },
              child: const Text('open'),
            ),
          ),
        ),
      ),
    );
    await tester.tap(find.text('open'));
    await tester.pumpAndSettle();

    await tester.pageBack();
    await tester.pumpAndSettle();

    expect(popped, isTrue);
  });

  Future<List<Object?>> pumpResult(
    WidgetTester tester,
    Map<String, dynamic> extra,
  ) async {
    final popped = <Object?>[];
    await tester.pumpWidget(
      MaterialApp(
        home: Builder(
          builder: (context) => Scaffold(
            body: TextButton(
              onPressed: () async {
                popped.add(
                  await Navigator.of(context).push<Object?>(
                    MaterialPageRoute(
                      builder: (_) =>
                          ChangeNotifierProvider<PlacementTestProvider>(
                            create: (_) => _Finished(extra: extra),
                            child: const PlacementTestPage(),
                          ),
                    ),
                  ),
                );
              },
              child: const Text('open'),
            ),
          ),
        ),
      ),
    );
    await tester.tap(find.text('open'));
    await tester.pumpAndSettle();
    return popped;
  }

  testWidgets(
    'the level exam button leaves the result for the caller to open the exam',
    (tester) async {
      final popped = await pumpResult(tester, {
        'level_verified': false,
        'certified_level': 'A1',
      });

      expect(
        find.byKey(const Key('placement-study-level-note')),
        findsOneWidget,
      );
      await tester.tap(find.text('assessment.takeLevelExam'));
      await tester.pumpAndSettle();

      expect(popped, [PlacementTestPage.levelExamResult]);
      expect(PlacementTestPage.finished(popped.single), isTrue);
      expect(PlacementTestPage.nextRoute(popped.single), '/level-exam');
      expect(find.byType(PlacementTestPage), findsNothing);
    },
  );

  testWidgets('a result within the certified level shows no exam prompt', (
    tester,
  ) async {
    await pumpResult(tester, {'level_verified': true});

    expect(find.byKey(const Key('placement-study-level-note')), findsNothing);
  });

  test('Done and leaving early open nothing after the result', () {
    expect(PlacementTestPage.nextRoute(true), isNull);
    expect(PlacementTestPage.nextRoute(null), isNull);
    expect(PlacementTestPage.finished(null), isFalse);
  });
}
