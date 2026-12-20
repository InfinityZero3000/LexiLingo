import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/fx/engagement_cue.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lottie/lottie.dart';

class _MissingBundle extends CachingAssetBundle {
  final attempts = <String>[];

  @override
  Future<ByteData> load(String key) async {
    attempts.add(key);
    throw FlutterError('Asset unavailable');
  }
}

const _fallback = Icon(Icons.check);

Widget _host(EngagementCue cue, {bool reduced = false}) => MediaQuery(
  data: MediaQueryData(size: const Size(320, 568), disableAnimations: reduced),
  child: Directionality(
    textDirection: TextDirection.ltr,
    child: Center(
      child: FxMilestoneScope(
        child: cue == EngagementCue.deck
            ? FxCelebrationStage(
                eventId: 'review',
                animateInitial: true,
                duration: cue.duration,
                artBuilder: cue.art,
                hero: _fallback,
                body: const Text('Complete'),
              )
            : FxBurst(
                eventId: cue,
                animateInitial: true,
                duration: cue.duration,
                artBuilder: cue.art,
                child: _fallback,
              ),
      ),
    ),
  ),
);

void main() {
  for (final cue in EngagementCue.values) {
    testWidgets('${cue.name} uses the parent timeline exactly once', (
      tester,
    ) async {
      // Decode real bundled bytes before advancing the simulated widget clock.
      final composition = await tester.runAsync(
        () => AssetLottie(cue.path).load(),
      );
      expect(composition?.duration, cue.duration);
      await tester.pumpWidget(_host(cue));
      await tester.pump(cue.duration ~/ 2);
      final art = tester.widget<Lottie>(find.byType(Lottie));
      expect(art.composition, same(composition));
      expect(art.repeat, isFalse);
      expect(art.controller?.value, closeTo(.5, .001));
      expect(FxFrameMonitor.instance.activeEffects, 1);
      await tester.pump(cue.duration ~/ 2);
      await tester.pumpWidget(_host(cue));
      expect(find.byType(LottieBuilder), findsNothing);
      expect(find.byIcon(Icons.check), findsOneWidget);
      expect(FxFrameMonitor.instance.activeEffects, 0);
      expect(tester.hasRunningAnimations, isFalse);
    });
  }

  testWidgets(
    'streak takes the deck artwork and releasing it does not replay',
    (tester) async {
      await tester.pumpWidget(_host(EngagementCue.deck));
      await tester.pump(const Duration(milliseconds: 320));
      expect(find.byType(LottieBuilder), findsOneWidget);
      final scope = tester.state<FxMilestoneScopeState>(
        find.byType(FxMilestoneScope),
      );
      final lease = scope.tryClaim(FxMilestonePriority.streak)!;
      await tester.pump(const Duration(milliseconds: 16));
      expect(find.byType(LottieBuilder), findsNothing);
      expect(find.byIcon(Icons.check), findsOneWidget);
      expect(find.text('Complete'), findsOneWidget);
      lease.release();
      await tester.pump(const Duration(milliseconds: 16));
      expect(find.byType(LottieBuilder), findsNothing);
      await tester.pumpAndSettle();
      expect(FxFrameMonitor.instance.activeEffects, 0);
    },
  );

  testWidgets('failed asset keeps the confirmation for the full burst', (
    tester,
  ) async {
    Lottie.cache.clear();
    final bundle = _MissingBundle();
    await tester.pumpWidget(
      DefaultAssetBundle(bundle: bundle, child: _host(EngagementCue.saved)),
    );
    await tester.pump(const Duration(milliseconds: 200));
    expect(bundle.attempts, [EngagementCue.saved.path]);
    expect(find.byIcon(Icons.check), findsOneWidget);
    expect(find.byType(Lottie), findsNothing);
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
    expect(FxFrameMonitor.instance.activeEffects, 0);
  });

  testWidgets(
    'turning reduced motion on ends a cue and switching it off stays still',
    (tester) async {
      await tester.pumpWidget(_host(EngagementCue.mastered));
      expect(find.byType(LottieBuilder), findsOneWidget);
      await tester.pumpWidget(_host(EngagementCue.mastered, reduced: true));
      expect(find.byType(LottieBuilder), findsNothing);
      expect(find.byIcon(Icons.check), findsOneWidget);
      expect(FxFrameMonitor.instance.activeEffects, 0);
      await tester.pumpWidget(_host(EngagementCue.mastered));
      expect(find.byType(LottieBuilder), findsNothing);
      expect(tester.hasRunningAnimations, isFalse);
    },
  );
}
