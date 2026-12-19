import 'dart:async';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/item_activation.dart';
import 'package:lottie/lottie.dart';

class _Network extends CachingAssetBundle {
  final requests = <String, List<Completer<ByteData>>>{};

  @override
  Future<ByteData> load(String key) {
    final request = Completer<ByteData>();
    (requests[key] ??= []).add(request);
    return request.future;
  }

  void deliver(String key) {
    final bytes = File(key).readAsBytesSync();
    requests[key]!.last.complete(ByteData.sublistView(bytes));
  }
}

const _freeze = 'animation/use-time_freeze.json';
const _extra = 'animation/use-extra_time.json';

Widget _view(_Network network, Animation<double> clock, String type) =>
    DefaultAssetBundle(
      bundle: network,
      child: Directionality(
        textDirection: TextDirection.ltr,
        child: ItemActivation(
          type: type,
          timeline: clock,
          icon: null,
          fallbackColor: Colors.blue,
        ),
      ),
    );

void main() {
  setUp(() => Lottie.cache.clear());
  tearDown(() => Lottie.cache.clear());

  testWidgets(
    'cold preload and tap share one request and late art keeps progress',
    (tester) async {
      final network = _Network();
      final clock = AnimationController(
        vsync: tester,
        duration: ItemActivation.duration,
      );
      addTearDown(clock.dispose);
      await tester.pumpWidget(
        DefaultAssetBundle(bundle: network, child: const SizedBox()),
      );
      ItemActivation.warm(tester.element(find.byType(SizedBox)), [
        'time_freeze',
        'time_freeze',
      ]);
      expect(network.requests[_freeze], hasLength(1));
      clock.forward();
      await tester.pumpWidget(_view(network, clock, 'time_freeze'));
      await tester.pump(const Duration(milliseconds: 800));
      expect(find.byType(CustomPaint), findsOneWidget);
      expect(find.byType(Lottie), findsNothing);
      expect(network.requests[_freeze], hasLength(1));
      network.deliver(_freeze);
      await tester.pump();
      await tester.pump();
      final art = tester.widget<Lottie>(find.byType(Lottie));
      expect(art.controller, same(clock));
      expect(art.controller!.value, closeTo(.5, .001));
      await tester.pump(const Duration(milliseconds: 800));
      expect(clock.value, 1.0);
      // Flutter marks the ticker complete on the first frame past duration.
      await tester.pump(const Duration(milliseconds: 16));
      expect(clock.isCompleted, isTrue);
      await tester.pumpWidget(const SizedBox());
      clock.forward(from: 0);
      await tester.pumpWidget(_view(network, clock, 'time_freeze'));
      expect(find.byType(Lottie), findsOneWidget);
      expect(network.requests[_freeze], hasLength(1));
      await tester.pump(const Duration(milliseconds: 1616));
    },
  );

  testWidgets(
    'offline retry succeeds and switching items never paints old JSON',
    (tester) async {
      final network = _Network();
      const clock = AlwaysStoppedAnimation(.3);
      await tester.pumpWidget(_view(network, clock, 'time_freeze'));
      network.requests[_freeze]!.single.completeError(StateError('offline'));
      await tester.pump();
      await tester.pump();
      expect(find.byType(CustomPaint), findsOneWidget);
      await tester.pumpWidget(const SizedBox());
      await tester.pumpWidget(_view(network, clock, 'time_freeze'));
      expect(network.requests[_freeze], hasLength(2));
      network.deliver(_freeze);
      await tester.pump();
      await tester.pump();
      expect(find.byType(Lottie), findsOneWidget);
      await tester.pumpWidget(_view(network, clock, 'extra_time'));
      expect(find.byType(Lottie), findsNothing);
      expect(find.byType(CustomPaint), findsOneWidget);
      await tester.pumpWidget(const SizedBox());
      await tester.pump(const Duration(seconds: 4));
      network.deliver(_extra);
      await tester.pump();
      await tester.pump();
      expect(find.byType(Lottie), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );
}
