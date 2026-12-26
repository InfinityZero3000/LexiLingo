import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/progress/data/models/daily_challenge_model.dart';
import 'package:lexilingo_app/features/progress/presentation/widgets/day_reset_countdown.dart';

// No translations are loaded, so `.tr()` returns the key: the tests check
// which message was chosen and that it counts to the server's end of day.
void main() {
  // 01:00 Dec 31 UTC; the Hanoi learner's day ends at 17:00 UTC (midnight local).
  final now = DateTime.utc(2026, 12, 31, 1);
  final hanoiDayEnd = DateTime.parse('2026-12-31T17:00:00+00:00');

  Future<void> pump(WidgetTester tester, DateTime? endsAt) => tester.pumpWidget(
    MaterialApp(
      home: Scaffold(
        body: DayResetCountdown(endsAt: endsAt, now: () => now),
      ),
    ),
  );

  test('counts whole hours to the server day end, rounding up', () {
    expect(hoursUntil(hanoiDayEnd, now), 16);
    expect(hoursUntil(hanoiDayEnd, now.add(const Duration(minutes: 30))), 16);
    expect(hoursUntil(hanoiDayEnd, DateTime.utc(2026, 12, 31, 16, 59)), 1);
    expect(hoursUntil(hanoiDayEnd, hanoiDayEnd), isNull);
  });

  testWidgets('shows the time left until day_ends_at, not device midnight', (
    tester,
  ) async {
    await pump(tester, hanoiDayEnd);
    expect(find.text('datetime.hoursLeft'), findsOneWidget);
  });

  testWidgets('shows nothing without a day end or once it passed', (
    tester,
  ) async {
    await pump(tester, null);
    expect(find.byType(Text), findsNothing);
    await pump(tester, now.subtract(const Duration(minutes: 1)));
    expect(find.byType(Text), findsNothing);
  });

  test('the quests response carries day_ends_at as an instant', () {
    final response = DailyChallengesResponseModel.fromJson({
      'date': '2026-12-31',
      'challenges': <dynamic>[],
      'total_completed': 0,
      'total_challenges': 0,
      'bonus_xp': 50,
      'day_ends_at': '2026-12-31T17:00:00+00:00',
    });
    expect(response.dayEndsAt, hanoiDayEnd);
    expect(response.dayEndsAt!.isUtc, isTrue);
  });
}
