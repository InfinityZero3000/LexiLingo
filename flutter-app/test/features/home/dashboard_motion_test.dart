import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/features/home/presentation/widgets/home_ui_components.dart';
import 'package:lexilingo_app/features/profile/presentation/widgets/profile_ui_components.dart';

Widget _host(Widget child, {bool reduced = false}) => MaterialApp(
  home: Scaffold(
    body: MediaQuery(
      data: MediaQueryData(disableAnimations: reduced),
      child: child,
    ),
  ),
);

void main() {
  for (final reduced in [false, true]) {
    testWidgets('five loading placeholders settle (reduced=$reduced)', (
      tester,
    ) async {
      await tester.pumpWidget(
        _host(
          const Column(
            children: [
              _placeholder,
              _placeholder,
              _placeholder,
              _placeholder,
              _placeholder,
            ],
          ),
          reduced: reduced,
        ),
      );
      if (!reduced) await tester.pump(const Duration(seconds: 4));
      expect(tester.binding.transientCallbackCount, 0);
    });
  }

  testWidgets(
    'enabling reduced motion stops live FX without replay on return',
    (tester) async {
      Future<void> show(int xp, {bool reduced = false}) => tester.pumpWidget(
        _host(
          Column(
            children: [
              _placeholder,
              CountUpText(value: xp, format: formatXp),
              SizedBox(
                height: 120,
                child: AnimatedActivityBar(
                  label: 'Tue',
                  value: xp / 100,
                  xpValue: xp,
                ),
              ),
            ],
          ),
          reduced: reduced,
        ),
      );
      await show(20);
      await show(80);
      await tester.pump(const Duration(milliseconds: 100));
      expect(FxFrameMonitor.instance.activeEffects, 2);
      await show(80, reduced: true);
      expect(find.text('80'), findsNWidgets(2));
      expect(FxFrameMonitor.instance.activeEffects, 0);
      expect(tester.binding.transientCallbackCount, 0);
      await show(80);
      expect(tester.binding.transientCallbackCount, 0);
    },
  );

  testWidgets('XP is final on first paint and animates only actual changes', (
    tester,
  ) async {
    Future<void> show(int n) =>
        tester.pumpWidget(_host(CountUpText(value: n, format: formatXp)));
    await show(86);
    expect(find.text('86'), findsOneWidget);
    await show(87);
    expect(FxFrameMonitor.instance.activeEffects, 1);
    await tester.pumpAndSettle();
    await show(87);
    expect(find.text('87'), findsOneWidget);
    expect(FxFrameMonitor.instance.activeEffects, 0);
  });

  testWidgets('profile counts have no delayed entry bounce', (tester) async {
    await tester.pumpWidget(
      _host(
        const AnimatedSocialStat(
          value: '82',
          label: 'Reviews',
          icon: Icons.book,
          color: Colors.green,
        ),
        reduced: true,
      ),
    );
    await tester.pump(const Duration(milliseconds: 210));
    expect(tester.binding.transientCallbackCount, 0);
  });

  testWidgets('weekly bar is visible during an update', (tester) async {
    Future<void> show(double value) => tester.pumpWidget(
      _host(
        SizedBox(
          height: 120,
          child: AnimatedActivityBar(label: 'Tue', value: value, xpValue: 40),
        ),
      ),
    );
    await show(.25);
    await tester.pumpAndSettle();
    await show(.75);
    expect(find.text('40'), findsOneWidget);
    final faded = find.descendant(
      of: find.byType(AnimatedActivityBar),
      matching: find.byWidgetPredicate((w) => w is Opacity && w.opacity < 1),
    );
    expect(faded, findsNothing);
    await tester.pumpAndSettle();
    expect(FxFrameMonitor.instance.activeEffects, 0);
  });
}

const _placeholder = SkeletonLoader(height: 16);
