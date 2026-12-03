import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/features/level/data/datasources/proficiency_data_source.dart';
import 'package:lexilingo_app/features/level/presentation/pages/placement_test_page.dart';
import 'package:lexilingo_app/features/level/presentation/providers/placement_test_provider.dart';
import 'package:provider/provider.dart';

class _Finished extends PlacementTestProvider {
  _Finished()
    : super(
        dataSource: ProficiencyDataSource(
          apiClient: ApiClient(enableLogging: false),
        ),
      );

  @override
  Map<String, dynamic>? get result => {
    'assessed_level': 'B1',
    'score_percentage': 60,
    'correct_count': 12,
    'total_questions': 20,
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
}
