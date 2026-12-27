import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/l10n/ui_text.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';

Widget _app({bool reduceMotion = false}) => MaterialApp(
  scaffoldMessengerKey: AppNotifier.scaffoldMessengerKey,
  builder: (context, child) => MediaQuery(
    data: MediaQuery.of(context).copyWith(disableAnimations: reduceMotion),
    child: child!,
  ),
  home: const Scaffold(body: SizedBox.expand()),
);

void main() {
  setUp(AppNotifier.resetForTest);

  testWidgets(
    'local notices stay inside the admin app without displacing a learner action',
    (tester) async {
      const nested = MaterialApp(home: Scaffold(body: Text('Admin')));
      await tester.pumpWidget(
        MaterialApp(
          scaffoldMessengerKey: AppNotifier.scaffoldMessengerKey,
          home: const Scaffold(body: nested),
        ),
      );
      final admin = tester.element(find.text('Admin'));
      final local = ScaffoldMessenger.of(admin);
      expect(local, isNot(same(AppNotifier.scaffoldMessengerKey.currentState)));
      AppNotifier.info('Removed', actionLabel: 'Undo', onAction: () {});
      await tester.pumpAndSettle();
      AppNotifier.local(admin, AppNoticeKind.error, 'Admin update failed');
      await tester.pumpAndSettle();
      expect(find.text('Undo'), findsOneWidget);
      expect(find.text('Admin update failed'), findsOneWidget);
      expect(find.byType(SnackBar), findsNWidgets(2));
      local.hideCurrentSnackBar();
      await tester.pumpAndSettle();
      expect(find.text('Admin update failed'), findsNothing);
      expect(find.text('Undo'), findsOneWidget);
      AppNotifier.hide();
      await tester.pumpAndSettle();
    },
  );

  testWidgets(
    'local notices ignore blank messages and contexts after disposal',
    (tester) async {
      await tester.pumpWidget(_app());
      final ctx = tester.element(find.byType(Scaffold));
      AppNotifier.local(ctx, AppNoticeKind.info, '   ');
      await tester.pumpAndSettle();
      expect(find.byType(SnackBar), findsNothing);
      await tester.pumpWidget(const SizedBox.shrink());
      AppNotifier.local(ctx, AppNoticeKind.info, 'Late notice');
      expect(tester.takeException(), isNull);
    },
  );

  test('durations: errors last at least 5s, others 3-4s, actions 6s', () {
    expect(
      AppNotifier.defaultDuration(AppNoticeKind.error),
      greaterThanOrEqualTo(const Duration(seconds: 5)),
    );
    for (final k in [
      AppNoticeKind.success,
      AppNoticeKind.info,
      AppNoticeKind.warning,
    ]) {
      final d = AppNotifier.defaultDuration(k);
      expect(d.inSeconds, inInclusiveRange(3, 4));
    }
    expect(
      AppNotifier.defaultDuration(AppNoticeKind.success, hasAction: true),
      AppNotifier.actionMinDuration,
    );
  });

  test('does nothing before an app is mounted', () {
    expect(AppNotifier.error('x'), isNull);
  });

  testWidgets(
    'shows a message without a BuildContext and replaces the previous',
    (tester) async {
      await tester.pumpWidget(_app());
      AppNotifier.info('first');
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 300));
      expect(find.text('first'), findsOneWidget);

      AppNotifier.error(const UiText.raw('second'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 300));
      expect(find.text('first'), findsNothing);
      expect(find.text('second'), findsOneWidget);
      expect(find.byType(SnackBar), findsOneWidget);
      AppNotifier.hide();
      await tester.pumpAndSettle();
    },
  );

  testWidgets('an identical notice raised twice in a burst shows once', (
    tester,
  ) async {
    await tester.pumpWidget(_app());
    final a = AppNotifier.error('same');
    final b = AppNotifier.error('same');
    expect(a, isNotNull);
    expect(b, isNull);
    await tester.pump();
    expect(find.text('same'), findsOneWidget);
    AppNotifier.hide();
    await tester.pumpAndSettle();
  });

  testWidgets('action runs its callback and error uses the long duration', (
    tester,
  ) async {
    await tester.pumpWidget(_app());
    var taps = 0;
    AppNotifier.error('boom', actionLabel: 'Log in', onAction: () => taps++);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    final bar = tester.widget<SnackBar>(find.byType(SnackBar));
    expect(bar.duration, AppNotifier.actionMinDuration);
    expect(bar.showCloseIcon, isFalse);
    await tester.tap(find.text('Log in'));
    await tester.pump();
    expect(taps, 1);
    await tester.pumpAndSettle();
  });

  testWidgets('without an action there is a dismiss button', (tester) async {
    await tester.pumpWidget(_app());
    AppNotifier.warning('careful');
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(
      tester.widget<SnackBar>(find.byType(SnackBar)).showCloseIcon,
      isTrue,
    );
    AppNotifier.hide();
    await tester.pumpAndSettle();
  });

  testWidgets('reduced motion turns the entrance animation off', (
    tester,
  ) async {
    await tester.pumpWidget(_app(reduceMotion: true));
    final ctx = tester.element(find.byType(Scaffold));
    expect(AppNotifier.animationStyle(ctx), AnimationStyle.noAnimation);
    await tester.pumpWidget(_app());
    final ctx2 = tester.element(find.byType(Scaffold));
    expect(
      AppNotifier.animationStyle(ctx2).duration,
      AppNotifier.enterDuration,
    );
    expect(AppNotifier.animationStyle(ctx2).curve, Curves.easeOutCubic);
  });

  testWidgets('an unrelated notice waits behind one that carries an action', (
    tester,
  ) async {
    await tester.pumpWidget(_app());
    AppNotifier.info('Removed', actionLabel: 'Undo', onAction: () {});
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    AppNotifier.error('Something else');
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('Removed'), findsOneWidget);
    expect(find.text('Something else'), findsNothing);

    AppNotifier.info('Removed again', actionLabel: 'Undo', onAction: () {});
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('Removed again'), findsOneWidget);
    AppNotifier.hide();
    await tester.pumpAndSettle(const Duration(seconds: 1));
  });
}
