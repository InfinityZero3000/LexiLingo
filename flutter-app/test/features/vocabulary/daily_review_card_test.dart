import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/widgets/daily_review_card.dart';

void main() {
  testWidgets('the strip shows only when words are due', (tester) async {
    var due = 0;
    Widget app(int revision) => MaterialApp(
      home: Scaffold(
        body: DailyReviewCard(
          revision: revision,
          loadDueCount: () async => due,
        ),
      ),
    );

    await tester.pumpWidget(app(0));
    await tester.pumpAndSettle();
    expect(find.byType(InkWell), findsNothing);

    due = 12;
    await tester.pumpWidget(app(1));
    await tester.pumpAndSettle();
    expect(find.byType(InkWell), findsOneWidget);
    expect(
      tester.getSize(find.byType(InkWell)).height,
      greaterThanOrEqualTo(44),
    );
  });
}
