import 'dart:ui' show PictureRecorder;

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/core/widgets/game_icon.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/shop_item.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/item_activation.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/power_up_activation.dart';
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
      fx.activate('time_freeze', {'seconds': 10});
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
    fx.activate('extra_time', {'seconds': 20});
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
      fx.activate('translate_hint', {'translation': 'a long translation'});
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

  test('static fallback glyphs leave the canvas balanced', () {
    for (final type in ShopItemEntity.gamePowerUpEffectTypes) {
      final recorder = PictureRecorder();
      final canvas = Canvas(recorder);
      final depth = canvas.getSaveCount();
      PowerUpGlyph(type, Colors.blue).paint(canvas, const Size.square(52));
      expect(canvas.getSaveCount(), depth, reason: type);
      recorder.endRecording().dispose();
    }
  });

  testWidgets('all game consumables use the full stage on a small phone', (
    tester,
  ) async {
    const size = Size(320, 568);
    await tester.binding.setSurfaceSize(size);
    addTearDown(() => tester.binding.setSurfaceSize(null));
    final fx = PowerUpEffects();
    await tester.pumpWidget(MaterialApp(home: fx.wrap(const Scaffold())));
    final burst = find.byType(ItemActivation);
    for (final type in ShopItemEntity.gamePowerUpEffectTypes) {
      fx.activate(type, const {});
      await tester.pump();
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 800));
      expect(burst, findsOneWidget, reason: type);
      final item = tester.widget<ItemActivation>(burst);
      expect(item.type, type);
      expect(item.timeline.value, closeTo(.5, .001), reason: type);
      expect(tester.getSize(burst), size, reason: type);
      expect(fx.pausesCountdown, isTrue, reason: type);
      await tester.pump(const Duration(milliseconds: 820));
      expect(burst, findsNothing, reason: type);
      expect(fx.pausesCountdown, isFalse, reason: type);
      expect(tester.takeException(), isNull, reason: type);
    }
    expect(FxFrameMonitor.instance.activeEffects, 0);
  });

  testWidgets(
    'a rapid skip replaces the previous burst and protects the next answer',
    (tester) async {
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
      fx.activate('extra_time', {'seconds': 20});
      await tester.pump();
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 100));
      fx.activate('skip_token', {});
      await tester.pump();
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 100));
      final burst = find.byType(ItemActivation);
      expect(tester.widget<ItemActivation>(burst).type, 'skip_token');
      expect(fx.pausesCountdown, isTrue);
      await tester.tapAt(tester.getCenter(find.text('answer')));
      await tester.pump();
      expect(taps, 0);
      expect(burst, findsNothing);
      expect(fx.pausesCountdown, isFalse);
      await tester.tap(find.text('answer'));
      await tester.pump();
      expect(taps, 1);
    },
  );

  testWidgets('expiry never starts a second flight to the timer', (
    tester,
  ) async {
    final fx = PowerUpEffects();
    await tester.pumpWidget(
      MaterialApp(
        home: fx.wrap(
          Scaffold(
            body: Center(child: Text('10', key: fx.clock)),
          ),
        ),
      ),
    );
    fx.expire('time_freeze');
    await tester.pump();
    await tester.pump();
    expect(fx.pausesCountdown, isFalse);
    expect(find.byType(ItemActivation), findsNothing);
    expect(FxFrameMonitor.instance.activeEffects, 0);
    expect(tester.hasRunningAnimations, isFalse);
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
    fx.activate('extra_time', {'seconds': 20});
    fx.activate('time_freeze', {'seconds': 10});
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
    fx.activate('extra_heart', {'lives': 1});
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
    effects.activate('extra_time', {});
    await tester.pump();
    await tester.pump();
    await tester.pump(const Duration(seconds: 1));
    effects.activate('translate_hint', {'translation': 'a long translation'});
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
    fx.activate('translate_hint', {'translation': 'example ' * 45});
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
    fx.activate('skip_token', {});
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
    fx.activate('skip_token', {});
    await tester.pump();
    await tester.pump();
    expect(find.text('games.fx.skip_token'), findsOneWidget);
    expect(find.byType(ItemActivation), findsNothing);
    expect(find.byType(Image), findsNothing);
    expect(fx.pausesCountdown, isFalse);
    await tester.tap(find.text('next'));
    await tester.pump();
    expect(taps, 1);
    expect(find.text('games.fx.skip_token'), findsNothing);
  });
}
