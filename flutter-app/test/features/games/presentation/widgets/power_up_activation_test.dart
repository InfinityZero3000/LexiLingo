import 'dart:ui' show PictureRecorder;

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/core/widgets/game_icon.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/item_activation.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/power_up_activation.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/power_up_art.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/power_up_protocol.dart';

void main() {
  for (final size in [const Size(320, 568), const Size(568, 320)]) {
    testWidgets('first tap skips the centered burst safely at $size', (
      tester,
    ) async {
      await tester.binding.setSurfaceSize(size);
      addTearDown(() => tester.binding.setSurfaceSize(null));
      final fx = PowerUpEffects();
      var taps = 0;
      await tester.pumpWidget(
        MaterialApp(
          home: fx.wrap(
            Scaffold(
              appBar: AppBar(actions: [Text('12s', key: fx.clock)]),
              body: Center(
                child: TextButton(
                  onPressed: () => taps++,
                  child: const Text('answer'),
                ),
              ),
            ),
          ),
        ),
      );
      fx.activate('time_freeze', {'seconds': 10}, Offset.zero);
      await tester.pump();
      await tester.pump(); // Start the ticker created after layout.
      await tester.pump(const Duration(milliseconds: 500));
      final burst = find.byType(ItemActivation);
      expect(tester.getSize(burst), size);
      expect(tester.widget<ItemActivation>(burst).icon, isA<Image>());
      expect(fx.pausesCountdown, isTrue);
      expect(tester.getCenter(find.byType(Image)), size.center(Offset.zero));
      final pill = tester.getRect(find.byType(FxPop));
      expect(
        pill.top,
        greaterThanOrEqualTo(tester.getBottomRight(find.byType(AppBar)).dy),
      );
      expect(
        pill.bottom,
        lessThan(tester.getTopLeft(find.byType(TextButton)).dy),
      );
      await tester.tapAt(tester.getCenter(find.text('answer')));
      await tester.pump();
      expect(taps, 0);
      expect(fx.pausesCountdown, isFalse);
      await tester.tap(find.text('answer'));
      await tester.pump();
      expect(taps, 1);
      expect(burst, findsNothing);
      expect(find.byType(FxPop), findsNothing);
      expect(FxFrameMonitor.instance.activeEffects, 0);
      expect(tester.takeException(), isNull);
    });
  }

  testWidgets('tapping the label cannot spend another item behind it', (
    tester,
  ) async {
    final fx = PowerUpEffects();
    var uses = 0;
    await tester.pumpWidget(
      MaterialApp(
        home: fx.wrap(
          GestureDetector(
            behavior: HitTestBehavior.opaque,
            onTap: () => uses++,
            child: const Scaffold(),
          ),
        ),
      ),
    );
    fx.activate('extra_time', {'seconds': 20}, Offset.zero);
    await tester.pump();
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 350));
    await tester.tapAt(tester.getCenter(find.byType(FxPop)));
    await tester.pump();
    expect(uses, 0);
    expect(find.byType(FxPop), findsNothing);
  });

  testWidgets(
    'only the 1600 ms burst pauses the clock, even with a long hint',
    (tester) async {
      final fx = PowerUpEffects();
      await tester.pumpWidget(MaterialApp(home: fx.wrap(const Scaffold())));
      fx.activate('translate_hint', {
        'translation': 'a long translation',
      }, Offset.zero);
      await tester.pump();
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 1590));
      expect(find.byType(ItemActivation), findsOneWidget);
      expect(fx.pausesCountdown, isTrue);
      await tester.pump(const Duration(milliseconds: 20));
      expect(find.byType(ItemActivation), findsNothing);
      expect(fx.pausesCountdown, isFalse);
      expect(find.byType(FxPop), findsOneWidget);
      expect(FxFrameMonitor.instance.activeEffects, 0);
      await tester.pump(const Duration(milliseconds: 700));
      expect(find.byType(FxPop), findsNothing);
    },
  );

  test('each accent has readable text in both themes', () {
    for (final type in gamePowerUpIcons.keys) {
      for (final dark in [true, false]) {
        final bg = powerUpAccentColor(type, isDark: dark);
        final values = [
          bg.computeLuminance(),
          powerUpInk(bg).computeLuminance(),
        ]..sort();
        expect(
          (values.last + .05) / (values.first + .05),
          greaterThanOrEqualTo(4.5),
          reason: type,
        );
      }
    }
  });

  test('malformed hints, mismatched effects and invalid time are rejected', () {
    expect(validPowerUpData('extra_time', {'seconds': -1}), isFalse);
    expect(validPowerUpData('skip_token', {'skip_result': null}), isFalse);
    expect(
      validPowerUpData('skip_token', {
        'skip_result': {
          'resolved': false,
          'correct': false,
          'reveal': <String, dynamic>{},
        },
      }),
      isFalse,
    );
    expect(
      validPowerUpData('skip_token', {
        'skip_result': {
          'resolved': true,
          'correct': false,
          'reveal': {'word': 'cat'},
        },
      }),
      isTrue,
    );
    expect(
      validPowerUpData('extra_time', {'item_type': 'extra_heart'}),
      isFalse,
    );
    expect(
      validPowerUpData('pair_swap', {
        'pair': {'word_id': 'a'},
      }),
      isFalse,
    );
    expect(validPowerUpData('reveal_hint', {'eliminate': []}), isFalse);
    for (final source in [-1, 0, '1']) {
      expect(
        validPowerUpData('reveal_hint', {
          'reveal': {'position': 0, 'letter': 'B', 'source_position': source},
        }),
        isFalse,
      );
    }
    expect(
      validPowerUpData('reveal_hint', {
        'reveal': {'position': 0, 'letter': 'B'},
      }),
      isTrue,
    );
    expect(
      validPowerUpData('reveal_hint', {
        'eliminate': ['a', 'b'],
      }),
      isTrue,
    );
    expect(
      validPowerUpData('reveal_hint', {
        'hangman': {
          'positions': {
            'A': [0],
            'X': <int>[], // a missed letter
          },
        },
      }),
      isTrue,
    );
    expect(validPowerUpData('lucky_clover', {'rescue': false}), isTrue);
  });

  test('each power-up has a distinct, bounded flight and fades away', () {
    const start = Offset(22, 47);
    const end = Offset(350, 630);
    final poses = <Object>{};
    for (final type in gamePowerUpIcons.keys) {
      for (final t in [0.0, .18, .46, .64, 1.0]) {
        final pose = powerUpPose(type, start, end, t);
        expect(
          pose.center.isFinite && pose.angle.isFinite,
          isTrue,
          reason: type,
        );
        expect(pose.scale, inInclusiveRange(.3, 1.5), reason: type);
        expect(pose.opacity, inInclusiveRange(0, 1), reason: type);
        if (t == 0 || t == 1) expect(pose.opacity, 0, reason: type);
        if (t == .46) poses.add(pose);
      }
    }
    expect(poses.length, gamePowerUpIcons.length);
  });

  test('all ten painters balance their canvas at keyframes', () {
    expect(gamePowerUpIcons.length, 10);
    for (final type in gamePowerUpIcons.keys) {
      for (final lite in [true, false]) {
        final recorder = PictureRecorder();
        final canvas = Canvas(recorder);
        final depth = canvas.getSaveCount();
        for (final progress in [0.0, .07, .32, .39, .55, .8, .99, 1.0]) {
          drawPowerUpFlight(
            canvas,
            type,
            Colors.blue,
            Colors.white,
            Offset.zero,
            const Offset(100, 100),
            progress,
            lite: lite,
          );
          expect(canvas.getSaveCount(), depth, reason: type);
        }
        recorder.endRecording().dispose();
      }
    }
  });

  testWidgets('a rapid reuse leaves the clock running and the next tap live', (
    tester,
  ) async {
    final fx = PowerUpEffects();
    var taps = 0;
    await tester.pumpWidget(
      MaterialApp(
        home: fx.wrap(
          Scaffold(
            body: Center(
              child: TextButton(
                onPressed: () => taps++,
                child: const Text('answer'),
              ),
            ),
          ),
        ),
      ),
    );
    fx.activate('extra_time', {'seconds': 20}, Offset.zero);
    await tester.pump();
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    fx.activate('time_freeze', {'seconds': 10}, Offset.zero);
    await tester.pump();
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.byType(ItemActivation), findsNothing);
    expect(fx.pausesCountdown, isFalse);
    await tester.tap(find.text('answer'));
    await tester.pump();
    expect(taps, 1);
  });

  testWidgets('rapid replacements cancel pending frames and old dismissals', (
    tester,
  ) async {
    final fx = PowerUpEffects();
    await tester.pumpWidget(
      MaterialApp(
        home: fx.wrap(
          Scaffold(
            body: Center(child: SizedBox(key: fx.clock, width: 20, height: 20)),
          ),
        ),
      ),
    );
    fx.activate('extra_time', {'seconds': 20}, Offset.zero);
    fx.activate('time_freeze', {'seconds': 10}, Offset.zero);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.text('games.fx.extraTime'), findsNothing);
    expect(find.text('games.fx.timeFreeze'), findsOneWidget);
    expect(
      find.image(const AssetImage('assets/shop/shop-time-freeze.png')),
      findsOneWidget,
    );
    expect(tester.widget<FxPop>(find.byType(FxPop)).timeline, isNotNull);
    expect(tester.binding.transientCallbackCount, 1);
    await tester.pump(const Duration(milliseconds: 350));
    fx.activate('extra_heart', {'lives': 1}, Offset.zero);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 950));
    expect(find.text('games.fx.timeFreeze'), findsNothing);
    expect(find.text('games.fx.extraHeart'), findsOneWidget);
    await tester.pump(const Duration(seconds: 2));
    expect(find.text('games.fx.extraHeart'), findsNothing);
    expect(FxFrameMonitor.instance.activeEffects, 0);
  });

  testWidgets('a replacement hint keeps its full deadline', (tester) async {
    final effects = PowerUpEffects();
    await tester.pumpWidget(
      MaterialApp(
        home: MediaQuery(
          data: const MediaQueryData(disableAnimations: true),
          child: effects.wrap(const Scaffold()),
        ),
      ),
    );
    effects.activate('extra_time', {}, null);
    await tester.pump();
    await tester.pump();
    await tester.pump(const Duration(seconds: 1));
    effects.activate('translate_hint', {
      'translation': 'a long translation',
    }, null);
    await tester.pump();
    await tester.pump();
    final hint = find.textContaining('a long translation');
    await tester.pump(const Duration(milliseconds: 2100));
    expect(hint, findsOneWidget);
    await tester.pump(const Duration(milliseconds: 150));
    expect(hint, findsNothing);
  });

  testWidgets('static mode, large text, reset and removal during flight', (
    tester,
  ) async {
    final fx = PowerUpEffects();
    await tester.pumpWidget(
      MaterialApp(
        home: MediaQuery(
          data: const MediaQueryData(
            size: Size(320, 568),
            disableAnimations: true,
            textScaler: TextScaler.linear(2),
          ),
          child: fx.wrap(const Scaffold()),
        ),
      ),
    );
    fx.activate('translate_hint', {'translation': 'example ' * 45}, null);
    await tester.pump();
    await tester.pump();
    expect(find.textContaining('example'), findsOneWidget);
    expect(tester.binding.transientCallbackCount, 1);
    expect(tester.widget<FxPop>(find.byType(FxPop)).timeline, isNull);
    expect(FxFrameMonitor.instance.activeEffects, 0);
    expect(tester.takeException(), isNull);
    fx.reset();
    await tester.pump();
    expect(find.textContaining('example'), findsNothing);
    expect(tester.hasRunningAnimations, isFalse);
    await tester.pumpWidget(MaterialApp(home: fx.wrap(const Scaffold())));
    fx.activate('skip_token', {}, null);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 80));
    expect(FxFrameMonitor.instance.activeEffects, greaterThan(0));
    await tester.pumpWidget(const SizedBox());
    expect(FxFrameMonitor.instance.activeEffects, 0);
    expect(tester.hasRunningAnimations, isFalse);
    await tester.pump(const Duration(seconds: 3));
    expect(tester.takeException(), isNull);
  });

  testWidgets('static banner dismisses without swallowing the next tap', (
    tester,
  ) async {
    final fx = PowerUpEffects();
    var taps = 0;
    await tester.pumpWidget(
      MaterialApp(
        home: MediaQuery(
          data: const MediaQueryData(disableAnimations: true),
          child: fx.wrap(
            GestureDetector(
              behavior: HitTestBehavior.opaque,
              onTap: () => taps++,
              child: const Center(child: Text('next')),
            ),
          ),
        ),
      ),
    );
    fx.activate('skip_token', {}, null);
    await tester.pump();
    await tester.pump();
    expect(find.text('games.fx.skip_token'), findsOneWidget);
    expect(find.byType(Image), findsNothing);
    expect(fx.pausesCountdown, isFalse);
    await tester.tap(find.text('next'));
    await tester.pump();
    expect(taps, 1);
    expect(find.text('games.fx.skip_token'), findsNothing);
  });
}
