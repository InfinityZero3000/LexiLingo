import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/features/achievements/domain/entities/unlocked_achievement.dart';
import 'package:lexilingo_app/features/achievements/presentation/widgets/achievement_unlock_overlay.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/leaderboard_entry.dart';
import 'package:lexilingo_app/features/gamification/presentation/screens/league_ceremony_screen.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/rank_asset_icon.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/rank_up_dialog.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/reward_celebration.dart';
import 'package:lottie/lottie.dart';

Future<BuildContext> _home(WidgetTester tester) async {
  await tester.pumpWidget(const MaterialApp(home: Scaffold()));
  return tester.element(find.byType(Scaffold));
}

void _expectBurst(WidgetTester tester, String asset) {
  final player = tester.widget<LottieBuilder>(find.byType(LottieBuilder));
  expect((player.lottie as AssetLottie).assetName, asset);
  expect(player.repeat, isFalse);
  expect(player.controller, isNotNull);
}

Future<void> _continue(WidgetTester tester) async {
  final button = find.byType(FilledButton);
  await tester.ensureVisible(button);
  await tester.pump();
  await tester.tap(button);
  await tester.pump();
}

void main() {
  test('both ceremony assets decode as vector animations', () {
    for (final name in ['rank-rise', 'badge-unlock']) {
      final bytes = File('animation/$name.json').readAsBytesSync();
      final composition = LottieComposition.parseJsonBytes(bytes);
      expect(composition.layers, isNotEmpty);
      expect(composition.images, isEmpty);
      expect(composition.duration, greaterThan(Duration.zero));
    }
  });

  testWidgets('equal, aliased, unknown and lower ranks never celebrate', (
    tester,
  ) async {
    final context = await _home(tester);
    for (final (oldRank, newRank) in [
      (' GOLD ', 'gold'),
      ('diamond', 'sapphire'),
      ('sapphire', 'diamond'),
      ('unknown', 'gold'),
      ('bronze', 'unknown'),
      ('master', 'ruby'),
    ]) {
      final done = RankUpDialog.show(
        context,
        oldRank: oldRank,
        newRank: newRank,
      );
      await tester.pump();
      expect(
        find.byType(RankUpDialog),
        findsNothing,
        reason: '$oldRank to $newRank',
      );
      await done;
    }
  });

  for (final size in [const Size(320, 568), const Size(1440, 900)]) {
    testWidgets('each promotion uses its own art and accent at $size', (
      tester,
    ) async {
      await tester.binding.setSurfaceSize(size);
      addTearDown(() => tester.binding.setSurfaceSize(null));
      final context = await _home(tester);
      const ranks = LeagueStatusEntity.leagueOrder;
      for (var i = 1; i < ranks.length; i++) {
        final rank = ranks[i];
        final done = RankUpDialog.show(
          context,
          oldRank: ranks[i - 1],
          newRank: rank,
        );
        await tester.pump();
        await tester.pump(const Duration(seconds: 2));
        final reward = tester.widget<RewardCelebration>(
          find.byType(RewardCelebration),
        );
        final master = rank == LeagueStatusEntity.master;
        expect(
          reward.accent,
          master
              ? AppColors.masterGradient.first
              : rankVisualDataFor(rank).color,
          reason: rank,
        );
        expect(
          reward.highlightAccent,
          master ? AppColors.masterGradient.last : null,
          reason: rank,
        );
        final asset = AssetImage('assets/ranking/${i + 1}-$rank.png');
        final art = tester.renderObject<RenderBox>(find.image(asset));
        final icon = tester.widget<RankAssetIcon>(find.byType(RankAssetIcon));
        final crowned = const {'ruby', 'amethyst', 'master'}.contains(rank);
        expect(icon.iconScale, crowned ? 1.0 : 1.14, reason: rank);

        // The short emblems' painted center is at y=143 in a 256px canvas.
        final center = art.localToGlobal(
          Offset(
            art.size.width / 2,
            art.size.height * (crowned ? .5 : 143 / 256),
          ),
        );
        final halo = tester.getCenter(find.byKey(const ValueKey('rank-halo')));
        expect((center - halo).distance, lessThan(.1), reason: rank);
        await _continue(tester);
        await done;
        expect(tester.hasRunningAnimations, isFalse, reason: rank);
      }
    });
  }

  testWidgets('large text stacks the rank names and keeps Continue reachable', (
    tester,
  ) async {
    await tester.binding.setSurfaceSize(const Size(320, 568));
    addTearDown(() => tester.binding.setSurfaceSize(null));
    tester.platformDispatcher.textScaleFactorTestValue = 1.8;
    addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
    final done = RankUpDialog.show(
      await _home(tester),
      oldRank: 'ruby',
      newRank: 'amethyst',
    );
    await tester.pump();
    await tester.pump(const Duration(seconds: 2));
    final oldName = find.text(rankDisplayNameFor('ruby'));
    final newName = find.text(rankDisplayNameFor('amethyst'));
    expect(
      tester.getBottomLeft(oldName).dy,
      lessThan(tester.getTopLeft(newName).dy),
    );
    await _continue(tester);
    await done;
    expect(tester.hasRunningAnimations, isFalse);
  });

  for (final reduced in [false, true]) {
    testWidgets('rank orbit after reveal, reduced=$reduced', (tester) async {
      tester.platformDispatcher.accessibilityFeaturesTestValue =
          FakeAccessibilityFeatures(disableAnimations: reduced);
      addTearDown(
        tester.platformDispatcher.clearAccessibilityFeaturesTestValue,
      );
      final done = RankUpDialog.show(
        await _home(tester),
        oldRank: 'silver',
        newRank: 'gold',
      );
      await tester.pump();
      if (reduced) {
        expect(find.byType(LottieBuilder), findsNothing);
        expect(find.byKey(const ValueKey('rank-orbit')), findsNothing);
        expect(FxFrameMonitor.instance.activeEffects, 0);
      } else {
        _expectBurst(tester, 'animation/rank-rise.json');
      }
      await tester.pump(const Duration(seconds: 2));
      await tester.pump();
      expect(tester.hasRunningAnimations, !reduced);
      // Wait beyond a full orbit without replaying the one-shot reward.
      await tester.pump(const Duration(seconds: 20));
      expect(tester.hasRunningAnimations, !reduced);
      expect(find.byType(LottieBuilder), findsNothing);
      expect(
        find.image(const AssetImage('assets/ranking/3-gold.png')),
        findsOneWidget,
      );
      expect(FxFrameMonitor.instance.activeEffects, 0);
      await _continue(tester);
      await done;
      expect(find.byType(RankUpDialog), findsNothing);
      expect(tester.hasRunningAnimations, isFalse);
    });
  }

  testWidgets('stars move from frame one without resetting at the handoff', (
    tester,
  ) async {
    final done = RankUpDialog.show(
      await _home(tester),
      oldRank: 'bronze',
      newRank: 'silver',
    );
    await tester.pump();
    final player = tester.widget<LottieBuilder>(find.byType(LottieBuilder));
    expect(player.frameRate, FrameRate.max);
    expect(find.byType(FxPop), findsNothing);
    expect(find.byType(FxBurst), findsNothing);

    double haloScale() => tester
        .widget<ScaleTransition>(find.byKey(const ValueKey('rank-halo')))
        .scale
        .value;

    Offset firstStar() {
      final painter = tester
          .widget<CustomPaint>(find.byKey(const ValueKey('rank-orbit')))
          .painter!;
      final canvas = TestRecordingCanvas();
      painter.paint(canvas, const Size.square(640));
      // The first translation centers the canvas, the next places star one.
      final point = canvas.invocations
          .map((call) => call.invocation)
          .where((call) => call.memberName == #translate)
          .elementAt(1)
          .positionalArguments;
      return Offset(point.first as double, point.last as double);
    }

    final start = firstStar();
    final initial = haloScale();
    await tester.pump(const Duration(milliseconds: 16));
    expect((firstStar() - start).distance, greaterThan(0));
    await tester.pump(const Duration(milliseconds: 264));
    expect(haloScale(), inExclusiveRange(initial, 1.0));
    await tester.pump(const Duration(milliseconds: 1312));
    expect(haloScale(), 1);
    expect(find.byType(LottieBuilder), findsOneWidget);
    final before = firstStar();
    await tester.pump(const Duration(milliseconds: 16));
    expect(find.byType(LottieBuilder), findsNothing);
    expect((firstStar() - before).distance, inExclusiveRange(0.1, 2.0));
    await _continue(tester);
    await done;
  });

  testWidgets('rank sparkles pause when covered and respect motion changes', (
    tester,
  ) async {
    final done = RankUpDialog.show(
      await _home(tester),
      oldRank: 'bronze',
      newRank: 'silver',
    );
    await tester.pump();
    await tester.pump(const Duration(seconds: 2));
    await tester.pump();
    expect(tester.hasRunningAnimations, isTrue);
    final navigator = tester.state<NavigatorState>(find.byType(Navigator));
    navigator.push<void>(
      PageRouteBuilder<void>(
        opaque: false,
        transitionDuration: Duration.zero,
        reverseTransitionDuration: Duration.zero,
        pageBuilder: (_, _, _) => const SizedBox.shrink(),
      ),
    );
    await tester.pump();
    await tester.pump();
    expect(tester.hasRunningAnimations, isFalse);
    navigator.pop();
    await tester.pump();
    await tester.pump();
    expect(tester.hasRunningAnimations, isTrue);
    expect(find.byType(LottieBuilder), findsNothing);

    tester.platformDispatcher.accessibilityFeaturesTestValue =
        const FakeAccessibilityFeatures(disableAnimations: true);
    addTearDown(tester.platformDispatcher.clearAccessibilityFeaturesTestValue);
    await tester.pump();
    await tester.pump();
    expect(tester.hasRunningAnimations, isFalse);
    await _continue(tester);
    await done;
  });

  for (final type in LeagueCeremonyType.values) {
    testWidgets('weekly ${type.name} can be closed on a short viewport', (
      tester,
    ) async {
      await tester.binding.setSurfaceSize(const Size(320, 350));
      addTearDown(() => tester.binding.setSurfaceSize(null));
      tester.platformDispatcher.textScaleFactorTestValue = 1.8;
      addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
      final promotion = type == LeagueCeremonyType.promotion;
      var continued = 0;
      final done = LeagueCeremonyScreen.show(
        await _home(tester),
        previousLeague: promotion ? 'sapphire' : 'silver',
        newLeague: promotion ? 'amethyst' : 'bronze',
        type: type,
        onContinue: () => continued++,
      );
      await tester.pump();
      if (promotion) {
        _expectBurst(tester, 'animation/rank-rise.json');
      } else {
        expect(find.byType(LottieBuilder), findsNothing);
        expect(find.byKey(const ValueKey('rank-orbit')), findsNothing);
        final icon = tester.widget<RankAssetIcon>(find.byType(RankAssetIcon));
        expect(icon.iconScale, 1.0);
        expect(icon.iconOffset, Offset.zero);
      }
      await tester.pump(const Duration(seconds: 2));
      await tester.pump();
      expect(tester.hasRunningAnimations, promotion);
      expect(find.byType(LottieBuilder), findsNothing);
      expect(tester.takeException(), isNull);
      await _continue(tester);
      await tester.pumpAndSettle();
      await done;
      expect(continued, 1);
      expect(find.byType(LeagueCeremonyScreen), findsNothing);
      expect(tester.takeException(), isNull);
    });
  }

  testWidgets('badge queue replaces real art and skips zero rewards', (
    tester,
  ) async {
    var dismissed = 0;
    final done = AchievementUnlockOverlay.show(
      await _home(tester),
      achievements: [
        for (final id in ['game_champion', 'week_warrior'])
          UnlockedAchievement(
            id: id,
            name: id,
            description: 'Personal best',
            category: 'games',
            rarity: 'epic',
            xpReward: 0,
            gemsReward: 0,
          ),
      ],
      onDismiss: () => dismissed++,
    );
    await tester.pump();
    final first = find.image(
      const AssetImage('assets/badges/game-champion.png'),
    );
    expect(first, findsOneWidget);
    expect(find.byType(FxCount), findsNothing);
    _expectBurst(tester, 'animation/badge-unlock.json');
    await _continue(tester);
    expect(first, findsNothing);
    expect(
      find.image(const AssetImage('assets/badges/streak7.png')),
      findsOneWidget,
    );
    expect(dismissed, 0);
    _expectBurst(tester, 'animation/badge-unlock.json');
    await _continue(tester);
    await tester.pumpAndSettle();
    await done;
    expect(dismissed, 1);
    expect(FxFrameMonitor.instance.activeEffects, 0);
  });

  testWidgets('badge art settles after reveal without a rank orbit', (
    tester,
  ) async {
    // Disable the badge queue's own three-second dismissal ticker.
    tester.platformDispatcher.accessibilityFeaturesTestValue =
        const FakeAccessibilityFeatures(accessibleNavigation: true);
    addTearDown(tester.platformDispatcher.clearAccessibilityFeaturesTestValue);
    final done = AchievementUnlockOverlay.show(
      await _home(tester),
      achievements: const [
        UnlockedAchievement(
          id: 'week_warrior',
          name: 'Seven days',
          description: 'Study every day',
          category: 'streak',
          rarity: 'rare',
          xpReward: 0,
          gemsReward: 0,
        ),
      ],
      onDismiss: () {},
    );
    await tester.pump();
    _expectBurst(tester, 'animation/badge-unlock.json');
    await tester.pump(const Duration(seconds: 2));
    await tester.pump();
    expect(tester.hasRunningAnimations, isFalse);
    await _continue(tester);
    await done;
  });

  testWidgets('screen readers can finish reading before advancing', (
    tester,
  ) async {
    tester.platformDispatcher.accessibilityFeaturesTestValue =
        const FakeAccessibilityFeatures(
          accessibleNavigation: true,
          disableAnimations: true,
        );
    addTearDown(tester.platformDispatcher.clearAccessibilityFeaturesTestValue);
    var dismissals = 0;
    final done = AchievementUnlockOverlay.show(
      await _home(tester),
      achievements: const [
        UnlockedAchievement(
          id: 'week_warrior',
          name: 'Seven days',
          description: 'Study every day',
          category: 'streak',
          rarity: 'rare',
          xpReward: 75,
          gemsReward: 0,
        ),
      ],
      onDismiss: () => dismissals++,
    );
    await tester.pump();
    await tester.pump(const Duration(seconds: 5));
    expect(dismissals, 0);
    expect(find.text('Seven days'), findsOneWidget);
    expect(find.byType(LottieBuilder), findsNothing);
    await _continue(tester);
    await done;
    expect(dismissals, 1);
  });

  testWidgets('an empty badge queue never opens a route', (tester) async {
    final done = AchievementUnlockOverlay.show(
      await _home(tester),
      achievements: const [],
      onDismiss: () {},
    );
    await tester.pump();
    expect(find.byType(AchievementUnlockOverlay), findsNothing);
    expect(tester.takeException(), isNull);
    await done;
  });
}
