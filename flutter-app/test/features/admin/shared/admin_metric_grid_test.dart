import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/widgets/stat_card.dart';
import 'package:lexilingo_app/features/admin/shared/widgets/admin_metric_grid.dart';

Future<void> _pump(WidgetTester tester, double width, double textScale) async {
  tester.view.devicePixelRatio = 1;
  tester.view.physicalSize = Size(width, 900);
  addTearDown(tester.view.reset);
  await tester.pumpWidget(
    MaterialApp(
      home: MediaQuery(
        data: MediaQueryData(textScaler: TextScaler.linear(textScale)),
        child: Scaffold(
          body: SingleChildScrollView(
            child: AdminMetricGrid(
              children: [
                for (var i = 0; i < 3; i++)
                  StatCard(
                    label: 'Lessons finished today $i',
                    value: '1,000,$i',
                    note: i == 0 ? 'A note that needs room' : null,
                  ),
              ],
            ),
          ),
        ),
      ),
    ),
  );
}

void main() {
  testWidgets('a phone gets two equal columns, each row one height', (
    tester,
  ) async {
    await _pump(tester, 390, 1);
    final cards = find.byType(StatCard);
    expect(
      tester.getTopLeft(cards.at(0)).dy,
      tester.getTopLeft(cards.at(1)).dy,
    );
    expect(tester.getSize(cards.at(0)), tester.getSize(cards.at(1)));
    expect(
      tester.getSize(cards.at(2)).width,
      tester.getSize(cards.at(0)).width,
    );
    expect(tester.takeException(), isNull);
  });

  testWidgets('large text stacks the cards and never overflows', (
    tester,
  ) async {
    await _pump(tester, 320, 2);
    final cards = find.byType(StatCard);
    expect(
      tester.getTopLeft(cards.at(1)).dy,
      greaterThan(tester.getBottomLeft(cards.at(0)).dy),
    );
    expect(tester.takeException(), isNull);
  });
}
