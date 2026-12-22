import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/leaderboard_entry.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/leaderboard_podium.dart';

void main() {
  // These are remaining canvas sizes after browser chrome, league card
  // and tabs. Testing only full phone heights misses the overlap on Safari.
  const sizes = [
    Size(320, 250),
    Size(320, 520),
    Size(360, 320),
    Size(360, 560),
    Size(390, 390),
    Size(390, 410),
    Size(390, 700),
    Size(412, 860),
    Size(768, 900),
  ];

  test('all three nameplates fit above the collapsed panel', () {
    for (final size in sizes) {
      for (final scale in [1.0, 1.4, 2.0]) {
        final layout = PodiumLayout(size, TextScaler.linear(scale));
        final sheetTop = size.height * (1 - layout.minExtent);
        expect(layout.listOnly, isFalse);
        for (var rank = 1; rank <= 3; rank++) {
          final slot = layout.slot(rank);
          final bottom = slot.top + slot.diameter +
              PodiumLayout.labelGap + layout.labelHeight;
          expect(slot.top, greaterThanOrEqualTo(0));
          expect(sheetTop - bottom, greaterThanOrEqualTo(9.99), reason: '$size');
        }
        expect(layout.maxExtent, greaterThan(layout.minExtent));
        expect(layout.maxExtent, lessThanOrEqualTo(1));
      }
    }
  });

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

  testWidgets('rank two and three remain visible and tappable on resize', (
    tester,
  ) async {
    addTearDown(tester.view.reset);
    tester.view.devicePixelRatio = 1;
    int? selected;
    for (final size in sizes) {
      tester.view.physicalSize = size;
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: LeaderboardPodium(
              league: 'bronze',
              topThree: entries.take(3).toList(),
              entries: entries,
              totalParticipants: 6,
              onEntrySelected: (entry) => selected = entry?.rank,
            ),
          ),
        ),
      );
      await tester.pump();
      final panel = find.byKey(const ValueKey('ranking-panel'));
      for (final rank in [2, 3]) {
        final label = find.byKey(ValueKey('podium-name-$rank'));
        expect(
          tester.getBottomLeft(label).dy,
          lessThan(tester.getTopLeft(panel).dy),
          reason: '$size, rank $rank',
        );
        await tester.tap(label);
        await tester.pump();
        expect(selected, rank);
      }
      expect(tester.takeException(), isNull, reason: '$size');
    }
  });

  testWidgets('tied places share a badge number on the podium', (tester) async {
    addTearDown(tester.view.reset);
    tester.view.devicePixelRatio = 1;
    tester.view.physicalSize = const Size(390, 700);
    final tied = [
      for (final (i, place) in [(1, 1), (2, 1), (3, 3)])
        LeaderboardEntryEntity(
          rank: place,
          userId: 't$i',
          username: 'tied$i',
          displayName: 'Tied $i',
          xpEarned: 50,
        ),
    ];
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: LeaderboardPodium(
            league: 'bronze',
            topThree: tied,
            entries: tied,
            totalParticipants: 3,
          ),
        ),
      ),
    );
    await tester.pump();
    // Podium badges and list rows alike: 1, 1, 3 — never a "2" for a tie.
    expect(find.text('1'), findsAtLeastNWidgets(2));
    expect(find.text('2'), findsNothing);
  });
}
