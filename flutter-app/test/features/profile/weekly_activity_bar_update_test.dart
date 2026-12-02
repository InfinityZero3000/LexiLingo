import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/profile/presentation/widgets/profile_ui_components.dart';

void main() {
  Future<void> showBar(
    WidgetTester tester, {
    required double value,
    required int xp,
  }) async {
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: SizedBox(
            height: 120,
            child: AnimatedActivityBar(
              key: const ValueKey('2026-11-29'),
              label: '',
              value: value,
              xpValue: xp,
              color: Colors.teal,
              delay: Duration.zero,
            ),
          ),
        ),
      ),
    );
    await tester.pump();
    await tester.pumpAndSettle();
  }

  Finder bar() => find.byWidgetPredicate(
    (widget) =>
        widget is Container &&
        widget.constraints?.maxWidth == 32 &&
        widget.decoration is BoxDecoration &&
        (widget.decoration! as BoxDecoration).gradient != null,
  );

  testWidgets('an already mounted day grows when XP arrives', (tester) async {
    await showBar(tester, value: 0, xp: 0);
    final state = tester.state(find.byType(AnimatedActivityBar));
    expect(tester.getSize(bar()).height, 4);

    await showBar(tester, value: 1, xp: 104);

    expect(tester.state(find.byType(AnimatedActivityBar)), same(state));
    expect(tester.getSize(bar()).height, closeTo(84, 0.01));
    expect(find.text('104'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('a mounted bar shrinks when the weekly maximum changes', (
    tester,
  ) async {
    await showBar(tester, value: 1, xp: 50);
    expect(tester.getSize(bar()).height, closeTo(84, 0.01));

    await showBar(tester, value: 0.25, xp: 50);

    expect(tester.getSize(bar()).height, closeTo(24, 0.01));
    expect(tester.takeException(), isNull);
  });
}
