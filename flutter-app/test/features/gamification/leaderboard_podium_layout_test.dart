import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/leaderboard_entry.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/leaderboard_podium.dart';

void main() {
  const sizes = [
    Size(320, 520),
    Size(360, 560),
    Size(390, 700),
    Size(412, 860),
    Size(768, 900),
  ];

  test('sheet starts below the lowest top-3 label on every screen size', () {
    for (final size in sizes) {
      final e = podiumSheetExtents(
        canvasWidth: size.width,
        canvasHeight: size.height,
      );
      final sheetTop = size.height * (1 - e.min);
      final floor = 96.0 / size.height;
      if (e.min > floor + 1e-9) {
        expect(
          sheetTop,
          greaterThanOrEqualTo(podiumBottom(size.width)),
          reason: '$size',
        );
      }
      expect(e.max, greaterThan(e.min), reason: '$size');
      expect(e.max, lessThanOrEqualTo(0.95), reason: '$size');
    }
  });

  testWidgets('podium builds without overflow on short screens', (
    tester,
  ) async {
    final entries = [
      for (var i = 1; i <= 6; i++)
        LeaderboardEntryEntity(
          rank: i,
          userId: 'u$i',
          username: 'user$i',
          displayName: 'User number $i',
          xpEarned: 100 - i,
        ),
    ];
    for (final size in sizes) {
      tester.view.physicalSize = size;
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: LeaderboardPodium(
              league: 'bronze',
              topThree: entries.take(3).toList(),
              entries: entries,
              totalParticipants: 6,
            ),
          ),
        ),
      );
      await tester.pump();
      expect(tester.takeException(), isNull, reason: '$size');
    }
  });
}
