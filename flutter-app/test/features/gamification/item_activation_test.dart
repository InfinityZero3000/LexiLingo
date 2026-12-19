import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/shop_item.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/item_activation.dart';

class _SlowBundle extends CachingAssetBundle {
  final bytes = Completer<ByteData>();

  @override
  Future<ByteData> load(String key) => bytes.future;
}

void main() {
  testWidgets('cold and failed game assets still paint a full-screen burst', (
    tester,
  ) async {
    final bundle = _SlowBundle();
    await tester.pumpWidget(
      DefaultAssetBundle(
        bundle: bundle,
        child: const Directionality(
          textDirection: TextDirection.ltr,
          child: ItemActivation(
            type: 'slow_test',
            timeline: AlwaysStoppedAnimation(.3),
            icon: null,
            fallbackColor: Colors.blue,
          ),
        ),
      ),
    );
    final painted = find.descendant(
      of: find.byType(ItemActivation),
      matching: find.byType(CustomPaint),
    );
    expect(painted, findsOneWidget);
    expect(
      tester.getSize(painted),
      tester.getSize(find.byType(ItemActivation)),
    );
    bundle.bytes.completeError(StateError('offline'));
    await tester.pump();
    await tester.pump();
    expect(painted, findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  test('all consumable types and bundles have a one-shot composition', () {
    for (final type in ShopItemEntity.appSupportedTypes) {
      if (type == ShopItemEntity.effectAvatar) continue;
      final file = File('animation/use-$type.json');
      final data = jsonDecode(file.readAsStringSync()) as Map<String, dynamic>;
      expect(data['layers'], isNotEmpty, reason: type);
      final frames = (data['op'] as num) - (data['ip'] as num);
      expect(
        frames * 1000 / (data['fr'] as num),
        ItemActivation.duration.inMilliseconds,
        reason: type,
      );
    }
  });

  testWidgets('overlay fills the viewport, permits taps and retires once', (
    tester,
  ) async {
    var taps = 0;
    await tester.pumpWidget(
      MaterialApp(
        home: GestureDetector(
          onTap: () => taps++,
          child: const Center(child: Text('answer')),
        ),
      ),
    );
    final answer = find.text('answer');
    ItemActivation.show(tester.element(answer), 'double_xp', {'multiplier': 3});
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 400));

    final overlay = find.byType(ItemActivation);
    expect(tester.getRect(overlay), tester.getRect(find.byType(Overlay)));
    expect(
      find.image(const AssetImage('assets/shop/shop-xp3-1h.png')),
      findsOneWidget,
    );
    await tester.tap(answer);
    expect(taps, 1);

    await tester.pump(ItemActivation.duration);
    await tester.pump();
    expect(overlay, findsNothing);
    expect(FxFrameMonitor.instance.activeEffects, 0);
  });

  testWidgets(
    'a second use replaces the active overlay and resets its lifetime',
    (tester) async {
      await tester.pumpWidget(const MaterialApp(home: Scaffold()));
      final context = tester.element(find.byType(Scaffold));
      ItemActivation.show(context, 'heart_refill');
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 800));
      ItemActivation.show(context, 'hint_pack', {'quantity': 10});
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 1000));

      final active = tester.widget<ItemActivation>(find.byType(ItemActivation));
      expect(active.type, 'hint_pack');
      expect(
        find.image(const AssetImage('assets/shop/shop-hint-10.png')),
        findsOneWidget,
      );
      expect(FxFrameMonitor.instance.activeEffects, 1);

      await tester.pumpWidget(const SizedBox.shrink());
      expect(FxFrameMonitor.instance.activeEffects, 0);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('reduced motion skips the overlay and its ticker', (
    tester,
  ) async {
    await tester.pumpWidget(
      const MaterialApp(
        home: MediaQuery(
          data: MediaQueryData(disableAnimations: true),
          child: Scaffold(),
        ),
      ),
    );
    ItemActivation.show(tester.element(find.byType(Scaffold)), 'streak_freeze');
    await tester.pump();
    expect(find.byType(ItemActivation), findsNothing);
    expect(FxFrameMonitor.instance.activeEffects, 0);
    expect(tester.hasRunningAnimations, isFalse);
  });
}
