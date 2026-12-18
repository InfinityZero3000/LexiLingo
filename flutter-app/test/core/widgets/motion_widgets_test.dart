import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/widgets/celebration_widget.dart';
import 'package:lexilingo_app/core/widgets/custom_animations.dart';
import 'package:lexilingo_app/core/widgets/stagger_list.dart';

Widget _host(Widget child, {bool reduced = false, bool enabled = true}) =>
    MaterialApp(
      home: MediaQuery(
        data: MediaQueryData(disableAnimations: reduced),
        child: TickerMode(enabled: enabled, child: Scaffold(body: child)),
      ),
    );

void main() {
  const rows = [Text('first'), Text('next'), Text('last')];

  for (final sliver in [false, true]) {
    Widget list() => sliver
        ? const CustomScrollView(slivers: [SliverStaggeredList(children: rows)])
        : const StaggeredList(children: rows);

    testWidgets('stagger shares one ticking clock, sliver=$sliver', (
      tester,
    ) async {
      await tester.pumpWidget(_host(list()));
      final first = tester.getTopLeft(find.text('first'));
      final last = tester.getTopLeft(find.text('last'));
      await tester.pump(const Duration(milliseconds: 40));
      expect(tester.getTopLeft(find.text('first')).dy, lessThan(first.dy));
      expect(tester.getTopLeft(find.text('last')), last);
      await tester.pump(const Duration(milliseconds: 200));
      expect(tester.getTopLeft(find.text('last')).dy, lessThan(last.dy));
      expect(tester.binding.transientCallbackCount, 1);
      await tester.pumpWidget(const SizedBox.shrink());
      expect(tester.hasRunningAnimations, isFalse);
    });

    testWidgets('stagger skips motion on frame one, sliver=$sliver', (
      tester,
    ) async {
      await tester.pumpWidget(_host(list(), reduced: true));
      expect(find.text('last').hitTestable(), findsOneWidget);
      expect(tester.hasRunningAnimations, isFalse);
    });
  }

  testWidgets('standalone entrance honors a delay beyond the list cap', (tester) async {
    await tester.pumpWidget(_host(const StaggeredEntrance(index: 8, child: Text('late'))));
    final start = tester.getTopLeft(find.text('late'));
    await tester.pump(const Duration(milliseconds: 600));
    expect(tester.getTopLeft(find.text('late')), start);
    await tester.pump(const Duration(milliseconds: 100));
    expect(tester.getTopLeft(find.text('late')).dy, lessThan(start.dy));
  });

  testWidgets('disposing during the entrance delay cancels pending work', (
    tester,
  ) async {
    const item = StaggeredEntrance(index: 4, child: Text('item'));
    await tester.pumpWidget(_host(item, reduced: true));
    expect(find.text('item').hitTestable(), findsOneWidget);
    expect(tester.hasRunningAnimations, isFalse);
    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pumpWidget(_host(item));
    await tester.pumpWidget(const SizedBox.shrink());
    expect(tester.hasRunningAnimations, isFalse);
  });

  testWidgets('overlay completes once per reduced motion activation', (
    tester,
  ) async {
    var completed = 0;
    Widget overlay(bool show) => _host(
      CelebrationOverlay(
        show: show,
        onComplete: () => completed++,
        child: const Text('reward'),
      ),
      reduced: true,
    );
    await tester.pumpWidget(overlay(true));
    expect(find.text('reward'), findsOneWidget);
    expect(completed, 1);
    expect(tester.hasRunningAnimations, isFalse);
    await tester.pumpWidget(overlay(true));
    expect(completed, 1);
    await tester.pumpWidget(overlay(false));
    await tester.pumpWidget(overlay(true));
    expect(completed, 2);
  });

  testWidgets('disposed overlay never completes a pending celebration', (
    tester,
  ) async {
    var completed = 0;
    await tester.pumpWidget(
      _host(
        CelebrationOverlay(
          show: true,
          onComplete: () => completed++,
          child: const Text('reward'),
        ),
      ),
    );
    await tester.pump(const Duration(milliseconds: 80));
    await tester.pumpWidget(const SizedBox.shrink());
    expect(tester.hasRunningAnimations, isFalse);
    expect(completed, 0);
  });

  testWidgets('reduced celebration screen exposes its action immediately', (
    tester,
  ) async {
    var taps = 0;
    await tester.pumpWidget(
      _host(
        CelebrationScreen(title: 'Success', onContinue: () => taps++),
        reduced: true,
      ),
    );
    expect(find.text('Success'), findsOneWidget);
    expect(tester.hasRunningAnimations, isFalse);
    await tester.tap(find.byType(ElevatedButton));
    expect(taps, 1);
  });

  testWidgets('custom animations respect motion and TickerMode changes', (
    tester,
  ) async {
    const decorations = Stack(
      fit: StackFit.expand,
      children: [
        PulseAnimation(child: Text('pulse')),
        ShimmerEffect(child: Text('shimmer')),
        WaveAnimation(),
        FloatingParticles(),
        BreathingGlow(child: Text('glow')),
        AnimatedGradientBorder(child: Text('border')),
        AnimatedProgressRing(progress: .6),
      ],
    );
    await tester.pumpWidget(_host(decorations, reduced: true));
    expect(find.text('shimmer'), findsOneWidget);
    final particles = find.descendant(
      of: find.byType(FloatingParticles),
      matching: find.byType(CustomPaint),
    );
    expect(tester.widget<CustomPaint>(particles).painter, isNull);
    expect(tester.hasRunningAnimations, isFalse);
    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pumpWidget(_host(decorations));
    expect(tester.hasRunningAnimations, isTrue);
    await tester.pump(const Duration(seconds: 30));
    expect(tester.hasRunningAnimations, isFalse);
    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pumpWidget(_host(decorations));
    await tester.pumpWidget(_host(decorations, enabled: false));
    expect(tester.hasRunningAnimations, isFalse);
    await tester.pumpWidget(_host(decorations, reduced: true));
    expect(tester.hasRunningAnimations, isFalse);
  });

  testWidgets('reduced motion preserves taps and checkmark completion', (
    tester,
  ) async {
    var taps = 0;
    var completed = 0;
    await tester.pumpWidget(
      _host(
        Column(
          children: [
            AnimatedCheckmark(onComplete: () => completed++),
            RippleEffect(onTap: () => taps++, child: const Text('tap')),
          ],
        ),
        reduced: true,
      ),
    );
    expect(completed, 1);
    await tester.tap(find.text('tap'));
    await tester.pump();
    expect(taps, 1);
    expect(completed, 1);
    expect(tester.hasRunningAnimations, isFalse);
  });
}
