import 'dart:async';

import 'package:dartz/dartz.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/error/failures.dart';
import 'package:lexilingo_app/features/progress/data/models/streak_model.dart';
import 'package:lexilingo_app/features/progress/domain/entities/streak_entity.dart';
import 'package:lexilingo_app/features/progress/domain/repositories/progress_repository.dart';
import 'package:lexilingo_app/features/progress/presentation/providers/streak_provider.dart';

class _Repository extends Fake implements ProgressRepository {
  final StreakUpdateResult result;
  Completer<void>? gate;

  _Repository(this.result);

  @override
  Future<Either<Failure, StreakUpdateResult>> updateStreak() async {
    await gate?.future;
    return Right(result);
  }

  @override
  Future<Either<Failure, StreakEntity>> getMyStreak() async => Right(
    StreakEntity(
      currentStreak: 4,
      longestStreak: 4,
      totalDaysActive: 4,
      freezeCount: 0,
      isActiveToday: false,
      streakAtRisk: true,
      weeklyActivity: List.generate(7, (i) => i != DateTime.now().weekday - 1),
    ),
  );
}

StreakUpdateResult _result({
  int days = 4,
  String? date,
  bool increased = false,
  bool active = false,
}) => StreakUpdateResult(
  currentStreak: days,
  lastActivityDate: date,
  isActiveToday: active,
  longestStreak: 4,
  totalDaysActive: 4,
  freezeCount: 0,
  streakIncreased: increased,
  streakSaved: false,
);

void main() {
  for (final increased in [false, true]) {
    test('today counts with positive streak and today date, increased=$increased', () async {
      final date = DateTime.now().toIso8601String().substring(0, 10);
      final provider = StreakProvider(
        repository: _Repository(_result(date: date, increased: increased, active: true)),
      );
      addTearDown(provider.dispose);
      await provider.loadStreak();
      expect(await provider.updateStreak(), isTrue);
      expect(provider.isActiveToday, isTrue);
      expect(provider.streak!.lastActivityDate, date);
      expect(provider.streak!.weeklyActivity, everyElement(isTrue));
      expect(provider.streakAtRisk, isFalse);
    });
  }

  for (final date in [null, 'invalid', '2000-01-01']) {
    test('uncounted update preserves other weekdays and does not mark today: $date', () async {
      final provider = StreakProvider(repository: _Repository(_result(date: date)));
      addTearDown(provider.dispose);
      await provider.loadStreak();
      final before = List<bool>.from(provider.streak!.weeklyActivity);
      expect(await provider.updateStreak(), isTrue);
      expect(provider.streak!.weeklyActivity, before);
      expect(provider.isActiveToday, isFalse);
      expect(provider.streakAtRisk, isTrue);
      expect(provider.milestoneJustReached, isFalse);
    });
  }

  test('uncredited response with zero streak and no date stays inactive', () async {
    final provider = StreakProvider(
      repository: _Repository(_result(days: 0)),
    );
    addTearDown(provider.dispose);

    expect(await provider.updateStreak(), isTrue);

    expect(provider.currentStreak, 0);
    expect(provider.isActiveToday, isFalse);
    expect(provider.streak!.weeklyActivity, everyElement(isFalse));
    expect(provider.streak!.lastActivityDate, isNull);
  });

  test('zero streak does not count even if last activity date is today', () async {
    final provider = StreakProvider(
      repository: _Repository(_result(days: 0, date: DateTime.now().toIso8601String(), active: true)),
    );
    addTearDown(provider.dispose);
    await provider.updateStreak();
    expect(provider.isActiveToday, isFalse);
    expect(provider.streak!.weeklyActivity, everyElement(isFalse));
    expect(provider.streakAtRisk, isFalse);
  });

  test('update response after reset is ignored', () async {
    final repository = _Repository(_result(date: DateTime.now().toIso8601String()))
      ..gate = Completer<void>();
    final provider = StreakProvider(repository: repository);
    addTearDown(provider.dispose);
    final pending = provider.updateStreak();
    provider.reset();
    repository.gate!.complete();
    expect(await pending, isFalse);
    expect(provider.streak, isNull);
    expect(provider.lastUpdateResult, isNull);
  });

  test('update model carries last activity date into the domain entity', () {
    final entity = StreakUpdateResultModel.fromJson({
      'current_streak': 4,
      'last_activity_date': '2026-12-11',
      'is_active_today': true,
      'streak_increased': false,
    }).toEntity();
    expect(entity.lastActivityDate, '2026-12-11');
    expect(entity.isActiveToday, isTrue);
    expect(entity.currentStreak, 4);
    expect(entity.streakIncreased, isFalse);
    expect(StreakUpdateResultModel.fromJson({}).toEntity().lastActivityDate, isNull);
  });
}
