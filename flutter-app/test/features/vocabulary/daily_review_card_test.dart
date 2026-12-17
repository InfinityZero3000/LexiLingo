import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/vocabulary/presentation/widgets/daily_review_card.dart';

void main() {
  testWidgets('a late reply does not bring a finished queue back', (
    tester,
  ) async {
    final replies = <Completer<int?>>[];
    Widget app(int revision) => MaterialApp(
      home: Scaffold(
        body: DailyReviewCard(
          revision: revision,
          loadDueCount: () {
            replies.add(Completer<int?>());
            return replies.last.future;
          },
        ),
      ),
    );

    await tester.pumpWidget(app(0));
    await tester.pumpWidget(app(1));
    replies[1].complete(0);
    replies[0].complete(3);
    await tester.pumpAndSettle();
    expect(find.byType(InkWell), findsNothing);
  });

  testWidgets('returning to the page counts again', (tester) async {
    var due = 2;
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(body: DailyReviewCard(loadDueCount: () async => due)),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.byType(InkWell), findsOneWidget);

    final navigator = tester.state<NavigatorState>(find.byType(Navigator));
    navigator.push(MaterialPageRoute<void>(builder: (_) => const Scaffold()));
    await tester.pumpAndSettle();
    due = 0;
    navigator.pop();
    await tester.pumpAndSettle();
    expect(find.byType(InkWell), findsNothing);
  });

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
