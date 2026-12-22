import 'dart:ui' show FrameTiming;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/fx/fx.dart';

Widget _host(Widget child, {bool reduced = false}) => MediaQuery(
  data: MediaQueryData(
    size: const Size(420, 800),
    disableAnimations: reduced,
  ),
  child: Directionality(textDirection: TextDirection.ltr, child: Center(child: child)),
);

FrameTiming _frame({int build = 1000, int raster = 1000}) => FrameTiming(
  vsyncStart: 0,
  buildStart: 0,
  buildFinish: build,
  rasterStart: build,
  rasterFinish: build + raster,
  rasterFinishWallTime: build + raster,
);

void main() {
  test('particle caps cover every tier and reduced motion wins', () {
    for (final (kind, normal, lite) in [
      (FxKind.micro, 6, 4),
      (FxKind.reward, 12, 6),
      (FxKind.milestone, 24, 10),
    ]) {
      expect(FxPolicy.particleCap(kind, lite: false), normal);
      expect(FxPolicy.particleCap(kind, lite: true), lite);
      expect(FxPolicy.particleCap(kind, reduced: true), 0);
    }
  });

  test('12-frame window crosses batches, ages out and needs a sustained slowdown', () {
    var elapsed = Duration.zero;
    final monitor = FxFrameMonitor(now: () => elapsed);
    final build = _frame(build: 17000);
    final raster = _frame(raster: 17000);
    const limit = FxFrameMonitor.slowFrameLimit;
    monitor.record(List.filled(limit - 1, build), refreshRate: 60);
    expect(monitor.isLite, isFalse, reason: 'a start-up hitch');
    monitor.record(List.filled(12, _frame()), refreshRate: 60);
    monitor.record(List.filled(limit - 1, raster), refreshRate: 60);
    expect(monitor.isLite, isFalse, reason: 'old slow frames aged out');
    monitor.record([_frame(), build], refreshRate: 60);
    expect(monitor.isLite, isTrue);
    elapsed = const Duration(milliseconds: 7999);
    expect(monitor.isLite, isTrue);
    elapsed = const Duration(seconds: 8);
    expect(monitor.isLite, isFalse);
    monitor.record([raster], refreshRate: 60);
    expect(monitor.isLite, isFalse);
  });

  test('slow means under 60 fps on fast screens, under native on slower ones', () {
    bool lite(int build, double hz) {
      final monitor = FxFrameMonitor(now: () => Duration.zero);
      monitor.record(List.filled(12, _frame(build: build)), refreshRate: hz);
      return monitor.isLite;
    }

    expect(lite(9000, 120), isFalse);
    expect(lite(17000, 120), isTrue);
    expect(lite(17000, 60), isTrue);
    expect(lite(17000, 0), isTrue);
    expect(lite(17000, 50), isFalse);
    expect(lite(21000, 50), isTrue);
  });

  testWidgets('monitor releases each active effect exactly once', (tester) async {
    await tester.pumpWidget(_host(const Text('target')));
    final context = tester.element(find.text('target'));
    final monitor = FxFrameMonitor();
    final a = monitor.begin(context);
    final b = monitor.begin(context);
    expect(monitor.activeEffects, 2);
    a();
    a();
    expect(monitor.activeEffects, 1);
    b();
    expect(monitor.activeEffects, 0);
  });

  testWidgets('event change plays once across rebuilds and remounts', (tester) async {
    var completions = 0;
    Widget stage(String? id) => _host(FxCelebrationStage(
      eventId: id,
      hero: const Text('hero'),
      body: const Text('body'),
      onComplete: () => completions++,
    ));
    await tester.pumpWidget(stage('first'));
    expect(tester.hasRunningAnimations, isFalse);
    await tester.pumpWidget(stage(null));
    expect(tester.hasRunningAnimations, isFalse);
    await tester.pumpWidget(stage('second'));
    expect(tester.hasRunningAnimations, isTrue);
    await tester.pump(const Duration(milliseconds: 500));
    await tester.pumpWidget(stage('second'));
    await tester.pump(const Duration(milliseconds: 600));
    expect(completions, 1);
    await tester.pumpWidget(stage('second'));
    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pumpWidget(stage('second'));
    expect(tester.hasRunningAnimations, isFalse);
    expect(completions, 1);
    expect(FxFrameMonitor.instance.activeEffects, 0);
  });

  testWidgets('reduced motion delivers final content and callbacks on frame one', (tester) async {
    var completions = 0;
    var arrivals = 0;
    Widget scene() => _host(
      Stack(children: [
        FxCelebrationStage(
          eventId: 'stage',
          animateInitial: true,
          hero: const Text('hero'),
          body: FxCount(
            eventId: 'xp',
            animateInitial: true,
            value: 42,
            builder: (_, n) => Text('$n XP'),
          ),
          onComplete: () => completions++,
        ),
        FxFlight(
          from: Offset.zero,
          to: const Offset(80, 90),
          renderer: (_, _, _) => fail('Reduced flight painted'),
          eventId: 'flight',
          animateInitial: true,
          onArrive: () => arrivals++,
        ),
      ]),
      reduced: true,
    );
    await tester.pumpWidget(scene());
    expect(find.text('42 XP'), findsOneWidget);
    expect(tester.hasRunningAnimations, isFalse);
    expect((completions, arrivals), (1, 1));
    await tester.pumpWidget(scene());
    await tester.pump();
    expect((completions, arrivals), (1, 1));
    expect(FxFrameMonitor.instance.activeEffects, 0);
  });

  testWidgets('cancel mid-flight without arrival, lingering ticker or monitor', (tester) async {
    var arrivals = 0;
    await tester.pumpWidget(_host(FxFlight(
      eventId: 'flight',
      animateInitial: true,
      from: Offset.zero,
      to: const Offset(60, 60),
      renderer: (_, _, _) {},
      onArrive: () => arrivals++,
    )));
    await tester.pump(const Duration(milliseconds: 100));
    expect(tester.hasRunningAnimations, isTrue);
    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pump(const Duration(seconds: 2));
    expect(arrivals, 0);
    expect(tester.hasRunningAnimations, isFalse);
    expect(FxFrameMonitor.instance.activeEffects, 0);
    expect(tester.takeException(), isNull);
  });

  testWidgets('count skips first loaded and equal values, announces only final reward', (tester) async {
    Widget count(int? value, int id, {bool reduced = false}) => _host(
      FxCount(
        value: value,
        eventId: id,
        semanticLabel: '$value XP',
        builder: (_, n) => Text('$n XP'),
      ),
      reduced: reduced,
    );
    await tester.pumpWidget(count(null, 0));
    await tester.pumpWidget(count(10, 1));
    expect(find.text('10 XP'), findsOneWidget);
    expect(tester.hasRunningAnimations, isFalse);
    await tester.pumpWidget(count(10, 2));
    expect(tester.hasRunningAnimations, isFalse);
    await tester.pumpWidget(count(100, 3));
    await tester.pump(const Duration(milliseconds: 100));
    final intermediate = tester.widget<Text>(find.byType(Text)).data!;
    expect(intermediate, isNot(anyOf('10 XP', '100 XP')));
    expect(find.bySemanticsLabel(intermediate), findsNothing);
    expect(tester.getSemantics(find.bySemanticsLabel('100 XP')),
      containsSemantics(label: '100 XP', isLiveRegion: true));
    await tester.pumpWidget(count(200, 4, reduced: true));
    expect(find.text('200 XP'), findsOneWidget);
    expect(tester.getSemantics(find.bySemanticsLabel('200 XP')),
      containsSemantics(label: '200 XP', isLiveRegion: true));
    expect(tester.hasRunningAnimations, isFalse);
  });

  testWidgets('milestone preemption has no queue or stale releases', (tester) async {
    await tester.pumpWidget(_host(const FxMilestoneScope(child: Text('scope'))));
    final scope = FxMilestoneScope.of(tester.element(find.text('scope')));
    final session = scope.tryClaim(FxMilestonePriority.session)!;
    expect(scope.tryClaim(FxMilestonePriority.questBonus), isNull);
    final achievement = scope.tryClaim(FxMilestonePriority.achievement)!;
    expect(session.isActive, isFalse);
    final streak = scope.tryClaim(FxMilestonePriority.streak)!;
    expect(achievement.isActive, isFalse);
    achievement.release();
    expect(streak.isActive, isTrue);
    expect(scope.tryClaim(FxMilestonePriority.achievement), isNull);
    streak.release();
    expect(session.isActive, isFalse);
    final bonus = scope.tryClaim(FxMilestonePriority.questBonus)!;
    await tester.pumpWidget(const SizedBox.shrink());
    expect(bonus.isActive, isFalse);
  });

  testWidgets('external progress clock is borrowed and completes once per upward crossing', (tester) async {
    final clock = AnimationController(vsync: tester);
    addTearDown(clock.dispose);
    var completed = 0;
    Widget progress(double value, int event) => _host(FxProgress(
      eventId: event,
      timeline: clock,
      value: value,
      builder: (_, n) => Text('$n'),
      onCompleted: () => completed++,
    ));
    await tester.pumpWidget(progress(.25, 1));
    clock.value = .5;
    await tester.pumpWidget(progress(1, 2));
    expect(clock.value, .5);
    expect(tester.hasRunningAnimations, isFalse);
    expect(completed, 0);
    clock.value = 1;
    await tester.pump();
    expect(completed, 1);
    clock.value = .25;
    await tester.pump();
    expect(find.text('1.0'), findsOneWidget);
    await tester.pumpWidget(progress(1, 3));
    await tester.pumpWidget(progress(.5, 4));
    expect(completed, 1);
    await tester.pumpWidget(const SizedBox.shrink());
    clock.value = 0;
    expect(clock.value, 0);
  });

  testWidgets('reduced nudge taps once, borrowed clocks stay silent', (tester) async {
    final impacts = <Object?>[];
    final messenger = tester.binding.defaultBinaryMessenger;
    messenger.setMockMethodCallHandler(SystemChannels.platform, (call) async {
      if (call.method == 'HapticFeedback.vibrate') impacts.add(call.arguments);
      return null;
    });
    addTearDown(() => messenger.setMockMethodCallHandler(SystemChannels.platform, null));
    Widget nudge(int id, {Animation<double>? timeline}) => _host(
      FxNudge(
        eventId: id,
        timeline: timeline,
        child: const Text('Answer'),
      ),
      reduced: true,
    );
    await tester.pumpWidget(nudge(1));
    await tester.pumpWidget(nudge(2));
    await tester.pumpWidget(nudge(2));
    await tester.pumpWidget(nudge(3, timeline: kAlwaysCompleteAnimation));
    expect(impacts, ['HapticFeedbackType.lightImpact']);
    expect(tester.hasRunningAnimations, isFalse);
  });

  testWidgets('preemption keeps both rewards and completions', (tester) async {
    final done = <String>[];
    Widget stage(String id, FxMilestonePriority priority) => FxCelebrationStage(
      eventId: id,
      priority: priority,
      animateInitial: true,
      hero: const Icon(Icons.star),
      body: Text(id),
      onComplete: () => done.add(id),
    );
    Widget screen(bool streak) => _host(FxMilestoneScope(
      child: Column(children: [
        stage('lesson', FxMilestonePriority.session),
        if (streak) stage('streak', FxMilestonePriority.streak),
      ]),
    ));
    await tester.pumpWidget(screen(false));
    await tester.pump(const Duration(milliseconds: 300));
    await tester.pumpWidget(screen(true));
    expect(find.text('lesson'), findsOneWidget);
    expect(find.text('streak'), findsOneWidget);
    await tester.pumpAndSettle();
    expect(done, ['lesson', 'streak']);
    final scope = FxMilestoneScope.of(tester.element(find.text('lesson')));
    expect(scope.tryClaim(FxMilestonePriority.session), isNotNull);
    expect(FxFrameMonitor.instance.activeEffects, 0);
  });
}
