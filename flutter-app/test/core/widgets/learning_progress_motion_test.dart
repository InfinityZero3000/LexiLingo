import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/widgets/learning_progress_motion.dart';

void main() {
  testWidgets('progress animates changes within a scope only', (tester) async {
    double shown = -1;
    Future<void> show(String id, double value, {bool reduced = false}) =>
        tester.pumpWidget(
          MediaQuery(
            data: MediaQueryData(disableAnimations: reduced),
            child: LearningProgressMotion(
              scopeId: id,
              value: value,
              builder: (_, fraction) {
                shown = fraction;
                return const SizedBox();
              },
            ),
          ),
        );

    await show('a', .25);
    expect(shown, .25);
    await show('a', .75);
    await tester.pump(const Duration(milliseconds: 160));
    expect(shown, allOf(greaterThan(.25), lessThan(.75)));
    await show('a', .75);
    await tester.pump(const Duration(milliseconds: 300));
    expect(shown, .75);
    await show('b', .1);
    expect(shown, closeTo(.1, .0001));
    await show('b', 2, reduced: true);
    expect(shown, 1);
    await show('b', double.nan, reduced: true);
    expect(shown, 0);
    expect(tester.hasRunningAnimations, isFalse);
  });
}
