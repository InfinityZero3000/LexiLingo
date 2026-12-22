import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/achievements/domain/entities/achievement_entity.dart';
import 'package:lexilingo_app/features/achievements/domain/repositories/achievement_repository.dart';
import 'package:lexilingo_app/features/achievements/domain/usecases/get_recent_badges_usecase.dart';
import 'package:lexilingo_app/features/achievements/presentation/widgets/achievement_widgets.dart';
import 'package:lexilingo_app/features/achievements/presentation/widgets/badge_rarity.dart';
import 'package:lexilingo_app/features/profile/presentation/providers/profile_provider.dart';
import 'package:lexilingo_app/features/profile/presentation/widgets/profile_page/recent_badges_section.dart';
import 'package:lexilingo_app/features/user/domain/repositories/user_repository.dart';
import 'package:lexilingo_app/features/user/domain/usecases/get_user_stats_usecase.dart';
import 'package:lexilingo_app/features/user/domain/usecases/get_weekly_activity_usecase.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _Users extends Fake implements UserRepository {}

UserAchievementEntity _earned(
  int day, {
  String category = 'lessons',
  String rarity = 'common',
}) => UserAchievementEntity(
  id: 'unlock-$day',
  unlockedAt: DateTime(2026, 1, day),
  progress: day,
  achievement: AchievementEntity(
    id: '$day',
    slug: 'first_steps',
    name: 'Badge $day',
    description: 'Complete $day lessons',
    conditionType: 'lessons',
    conditionValue: day,
    category: category,
    xpReward: 10,
    gemsReward: 0,
    rarity: rarity,
  ),
);

class _Achievements extends Fake implements AchievementRepository {
  final earned = [
    for (var i = 1; i <= 12; i++) _earned(i),
    _earned(12),
    _earned(13, category: 'XP'),
  ];

  @override
  Future<List<UserAchievementEntity>> getMyAchievements() async => earned;
}

List<String> _displayed(WidgetTester tester) => tester
    .widgetList<AchievementBadge>(find.byType(AchievementBadge))
    .map((badge) => badge.achievement.id)
    .toList();

Future<void> _tap(WidgetTester tester, String key) async {
  if (key == 'edit-pins') return _openPicker(tester);
  final target = find.byKey(ValueKey(key));
  await tester.ensureVisible(target);
  await tester.pumpAndSettle();
  await tester.tap(target);
  await tester.pumpAndSettle();
}

Future<void> _openPicker(WidgetTester tester) async {
  final context = tester.element(find.byType(Scaffold).first);
  final userId = tester
      .widget<RecentBadgesSection>(find.byType(RecentBadgesSection))
      .userId;
  Navigator.of(context).push(
    MaterialPageRoute<void>(
      builder: (_) => Scaffold(
        body: SingleChildScrollView(
          child: RecentBadgesSection(userId: userId, picking: true),
        ),
      ),
    ),
  );
  await tester.pumpAndSettle();
}

void main() {
  late ProfileProvider profile;
  late _Achievements repository;

  setUp(() async {
    SharedPreferences.setMockInitialValues({});
    EasyLocalization.logger.enableLevels = [];
    final users = _Users();
    repository = _Achievements();
    profile = ProfileProvider(
      getUserStatsUseCase: GetUserStatsUseCase(users),
      getWeeklyActivityUseCase: GetWeeklyActivityUseCase(users),
      getRecentBadgesUseCase: GetRecentBadgesUseCase(repository: repository),
    );
    await profile.loadRecentBadges();
  });
  tearDown(() => profile.dispose());

  Future<void> show(WidgetTester tester, String userId) async {
    await tester.pumpWidget(
      ChangeNotifierProvider.value(
        value: profile,
        child: MaterialApp(
          home: Scaffold(
            body: SingleChildScrollView(
              child: RecentBadgesSection(userId: userId),
            ),
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();
  }

  testWidgets('the shelf and picker keep rarity visible while pinning', (
    tester,
  ) async {
    final legendary = _earned(14, rarity: 'legendary');
    repository.earned.add(legendary);
    await profile.loadRecentBadges();
    await show(tester, 'alice');

    void expectLegendary() {
      final tile = find.byKey(const ValueKey('badge-14'));
      expect(
        find.descendant(
          of: tile,
          matching: find.text(legendary.achievement.rarityDisplayName),
        ),
        findsOneWidget,
      );
      expect(
        find.descendant(of: tile, matching: find.byType(LegendaryGlow)),
        findsOneWidget,
      );
    }

    expectLegendary();
    await _openPicker(tester);
    await _tap(tester, 'badge-14');
    expectLegendary();
    await _tap(tester, 'save-pins');
    expectLegendary();
    expect(find.byIcon(Icons.push_pin_rounded), findsOneWidget);
  });

  testWidgets(
    'showcase includes older unlocks, excludes XP and caps pins at three',
    (tester) async {
      await show(tester, 'alice');
      expect(_displayed(tester), ['12', '11', '10']);
      await _tap(tester, 'edit-pins');
      expect(_displayed(tester), List.generate(12, (i) => '${12 - i}'));
      for (final id in [1, 3, 2, 4]) {
        await _tap(tester, 'badge-$id');
      }
      await _tap(tester, 'save-pins');
      expect(_displayed(tester), ['1', '3', '2']);
      expect(find.byIcon(Icons.push_pin_rounded), findsNWidgets(3));

      // Losing an unlock must immediately remove its pin and backfill the row.
      repository.earned.removeWhere((badge) => badge.achievement.id == '3');
      await profile.loadRecentBadges();
      await tester.pumpAndSettle();
      expect(_displayed(tester), ['1', '2', '12']);
      expect(find.byIcon(Icons.push_pin_rounded), findsNWidgets(2));
    },
  );

  testWidgets(
    'switching accounts discards edits and restores only that account’s saved pins',
    (tester) async {
      tester.view.physicalSize = const Size(320, 568);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);

      await show(tester, 'alice');
      await _tap(tester, 'edit-pins');
      await _tap(tester, 'badge-1');
      await _tap(tester, 'save-pins');
      await _tap(tester, 'edit-pins');
      await _tap(tester, 'badge-2');
      tester.state<NavigatorState>(find.byType(Navigator)).pop();
      await tester.pumpAndSettle();
      await show(tester, 'bob');
      expect(_displayed(tester), ['12', '11', '10']);
      expect(find.byIcon(Icons.push_pin_rounded), findsNothing);
      await _tap(tester, 'edit-pins');
      await _tap(tester, 'badge-7');
      await _tap(tester, 'save-pins');
      await show(tester, 'alice');
      expect(_displayed(tester), ['1', '12', '11']);
      await show(tester, 'bob');
      expect(_displayed(tester), ['7', '12', '11']);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('a revoked badge frees its slot during editing', (tester) async {
    await show(tester, 'alice');
    await _tap(tester, 'edit-pins');
    for (final id in [1, 2, 3]) {
      await _tap(tester, 'badge-$id');
    }
    repository.earned.removeWhere((b) => b.achievement.id == '2');
    await profile.loadRecentBadges();
    await tester.pumpAndSettle();
    await _tap(tester, 'badge-4');
    await _tap(tester, 'save-pins');
    expect(_displayed(tester), ['1', '3', '4']);
  });

  testWidgets('opening the editor reads changes saved by another view', (
    tester,
  ) async {
    await show(tester, 'alice');
    final prefs = await SharedPreferences.getInstance();
    await prefs.setStringList('profile.pins.v1.alice', ['1', '2']);
    await _tap(tester, 'edit-pins');
    await _tap(tester, 'badge-3');
    await _tap(tester, 'save-pins');
    expect(_displayed(tester), ['1', '2', '3']);
  });
}
