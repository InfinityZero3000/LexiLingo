import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/features/home/presentation/pages/today_plan_page.dart';
import 'package:lexilingo_app/features/home/presentation/widgets/home_page/today_plan_models.dart';
import 'package:lexilingo_app/features/home/presentation/widgets/home_page/today_plan_section.dart';

TodayPlanTask _task(double progress, {String id = 'reading'}) => TodayPlanTask(
  type: TodayPlanTaskType.course,
  subjectId: id,
  destination: TodayPlanDestination.courseList,
  icon: Icons.book,
  color: Colors.indigo,
  title: 'Read a short story',
  subtitle: 'Read the next chapter',
  actionLabel: 'Continue',
  metaLabel: 'Course progress',
  rewardLabel: '+12 XP',
  progress: progress,
  isCompleted: progress == 1,
);

Widget _host(Widget child, {bool reduced = false}) => MaterialApp(
  theme: ThemeData.dark(),
  home: Scaffold(
    body: MediaQuery(
      data: MediaQueryData(
        disableAnimations: reduced,
        textScaler: TextScaler.linear(2),
      ),
      child: SingleChildScrollView(child: child),
    ),
  ),
);

double _fraction(WidgetTester tester) => tester
    .widget<LinearProgressIndicator>(find.byType(LinearProgressIndicator))
    .value!;

void main() {
  testWidgets('empty and changed goal sets establish a new baseline', (
    tester,
  ) async {
    Future<void> show(List<TodayPlanTask> tasks) => tester.pumpWidget(
      _host(
        TodayPlanHero(snapshot: TodayPlanSnapshot(tasks), color: Colors.indigo),
      ),
    );
    await show([]);
    expect(find.byIcon(Icons.task_alt_rounded), findsNothing);
    await show([_task(0), _task(1, id: 'new')]);
    await show([_task(1, id: 'new')]);
    expect(FxFrameMonitor.instance.activeEffects, 0);
    await show([_task(0, id: 'new')]);
    await tester.pumpAndSettle();
    await show([_task(1, id: 'new')]);
    expect(tester.widget<FxBurst>(find.byType(FxBurst)).eventId, isNull);
    await tester.pumpAndSettle();
  });

  testWidgets('ten rapid departures retire all task tickers', (tester) async {
    for (var i = 0; i < 10; i++) {
      for (final value in [0.0, 1.0]) {
        await tester.pumpWidget(
          _host(TodayPlanTaskTile(task: _task(value), onTap: () {})),
        );
      }
      await tester.pump(const Duration(milliseconds: 16));
      await tester.pumpWidget(const SizedBox());
      expect(FxFrameMonitor.instance.activeEffects, 0);
      expect(tester.binding.transientCallbackCount, 0);
    }
  });

  testWidgets('plan completes once, opening a completed day stays still', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(320, 568);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);

    Future<void> show(int day, double progress) => tester.pumpWidget(
      _host(
        TodayPlanHero(
          key: ValueKey(day),
          snapshot: TodayPlanSnapshot([_task(progress)]),
          color: Colors.indigo,
        ),
      ),
    );

    await show(1, 0);
    expect(_fraction(tester), 0);
    expect(FxFrameMonitor.instance.activeEffects, 0);
    await show(1, 1);
    expect(find.byIcon(Icons.task_alt_rounded), findsOneWidget);
    expect(tester.widget<FxBurst>(find.byType(FxBurst)).eventId, isNotNull);
    await tester.pump(const Duration(milliseconds: 120));
    expect(_fraction(tester), inExclusiveRange(0, 1));
    await tester.pumpAndSettle();
    expect(_fraction(tester), 1);
    await show(1, 1);
    expect(FxFrameMonitor.instance.activeEffects, 0);
    await show(2, 1);
    expect(FxFrameMonitor.instance.activeEffects, 0);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'task highlight stays tappable and changing subject resets the progress',
    (tester) async {
      tester.view.physicalSize = const Size(320, 568);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      var taps = 0;
      Future<void> show(
        double value, {
        bool next = false,
        String id = 'reading',
        bool reduced = false,
      }) => tester.pumpWidget(
        _host(
          TodayPlanTaskTile(
            task: _task(value, id: id),
            isNext: next,
            onTap: () => taps++,
          ),
          reduced: reduced,
        ),
      );

      await show(.25);
      expect(_fraction(tester), .25);
      await show(.75, next: true);
      await tester.pump(const Duration(milliseconds: 120));
      expect(_fraction(tester), inExclusiveRange(.25, .75));
      await tester.tap(find.text('Read a short story'));
      expect(taps, 1);
      await show(.5, id: 'writing');
      expect(_fraction(tester), .5);
      await show(1, id: 'writing', reduced: true);
      expect(_fraction(tester), 1);
      expect(find.byIcon(Icons.check_circle_rounded), findsOneWidget);
      expect(FxFrameMonitor.instance.activeEffects, 0);
      await show(.5, id: 'writing');
      await show(1, id: 'writing');
      expect(FxFrameMonitor.instance.activeEffects, greaterThan(0));
      await tester.pumpWidget(const SizedBox());
      expect(FxFrameMonitor.instance.activeEffects, 0);
      expect(tester.takeException(), isNull);
    },
  );
}
