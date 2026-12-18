import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/features/home/presentation/providers/home_provider.dart';
import 'package:lexilingo_app/features/home/presentation/widgets/home_page/streak_goal_strip.dart';
import 'package:lexilingo_app/features/progress/domain/entities/streak_entity.dart';
import 'package:lexilingo_app/features/progress/presentation/providers/streak_provider.dart';
import 'package:lexilingo_app/features/user/presentation/providers/settings_provider.dart';
import 'package:provider/provider.dart';

class _Home extends Fake with ChangeNotifier implements HomeProvider {
  @override
  int streakDays = 0;
  @override
  List<bool> get weekProgress => const [];
  @override
  bool get hasDailyXP => false;
  @override
  int get dailyXP => 0;

  void fallback(int days) {
    streakDays = days;
    notifyListeners();
  }
}

class _Settings extends Fake with ChangeNotifier implements SettingsProvider {
  @override
  int get dailyGoalXP => 50;
}

class _Streak extends Fake with ChangeNotifier implements StreakProvider {
  @override
  StreakEntity? streak;
  @override
  int get freezeCount => 0;
  @override
  bool get freezeUsedToday => false;

  void load(int days) {
    streak = StreakEntity(
      currentStreak: days,
      longestStreak: days,
      totalDaysActive: days,
      freezeCount: 0,
      isActiveToday: true,
      streakAtRisk: false,
    );
    notifyListeners();
  }
}

void main() {
  testWidgets('streak ignores fallback ordering and counts provider deltas', (tester) async {
    final home = _Home();
    final streak = _Streak();
    await tester.pumpWidget(
      MultiProvider(
        providers: [
          ChangeNotifierProvider<HomeProvider>.value(value: home),
          ChangeNotifierProvider<StreakProvider>.value(value: streak),
          ChangeNotifierProvider<SettingsProvider>.value(value: _Settings()),
        ],
        child: const MaterialApp(home: Scaffold(body: StreakGoalStrip())),
      ),
    );
    home.fallback(7);
    await tester.pump();
    streak.load(5);
    await tester.pump();
    home.fallback(11);
    await tester.pump();
    expect(tester.widget<FxCount>(find.byType(FxCount).first).value, 5);
    expect(FxFrameMonitor.instance.activeEffects, 0);
    streak.load(6);
    await tester.pump();
    expect(FxFrameMonitor.instance.activeEffects, 1);
    await tester.pumpAndSettle();
  });
}
