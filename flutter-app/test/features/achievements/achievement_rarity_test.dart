import 'dart:convert';
import 'dart:io';

import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/achievements/domain/entities/achievement_entity.dart';
import 'package:lexilingo_app/features/achievements/domain/entities/unlocked_achievement.dart';
import 'package:lexilingo_app/features/achievements/domain/repositories/achievement_repository.dart';
import 'package:lexilingo_app/features/achievements/presentation/providers/achievement_provider.dart';
import 'package:lexilingo_app/features/achievements/presentation/screens/achievements_screen.dart';
import 'package:lexilingo_app/features/achievements/presentation/widgets/achievement_widgets.dart';
import 'package:lexilingo_app/features/achievements/presentation/widgets/badge_rarity.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _Loader extends AssetLoader {
  const _Loader();

  @override
  Future<Map<String, dynamic>> load(String path, Locale locale) async =>
      jsonDecode(File('$path/${locale.languageCode}.json').readAsStringSync())
          as Map<String, dynamic>;
}

AchievementEntity _badge(String slug, String rarity) => AchievementEntity(
  id: slug,
  slug: slug,
  name: slug,
  description: slug,
  conditionType: 'milestone',
  conditionValue: 1,
  category: rarity == 'legendary' ? 'cefr' : 'milestone',
  xpReward: 300,
  gemsReward: 150,
  rarity: rarity,
);

class _Repo extends Fake implements AchievementRepository {
  final catalog = [
    _badge('cefr_c2', 'legendary'),
    _badge('pronunciation_master', 'legendary'),
    _badge('game_starter', 'common'),
    _badge('review_keeper', 'rare'),
    _badge('game_champion', 'epic'),
  ];

  @override
  Future<List<AchievementEntity>> getAllAchievements() async => catalog;

  @override
  Future<List<UserAchievementEntity>> getMyAchievements() async => [
    for (final badge in [...catalog, catalog.first])
      if (badge.slug != 'pronunciation_master')
        UserAchievementEntity(
          id: 'unlock-${badge.id}',
          achievement: badge,
          unlockedAt: DateTime(2026),
          progress: 1,
        ),
  ];

  @override
  Future<List<UnlockedAchievement>> checkAllAchievements() async => [];
}

Future<void> _open(
  WidgetTester tester,
  Size size, {
  double scale = 1,
  bool dark = false,
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(
    EasyLocalization(
      supportedLocales: const [Locale('vi')],
      startLocale: const Locale('vi'),
      path: 'assets/i18n',
      assetLoader: const _Loader(),
      child: Builder(
        builder: (context) => MaterialApp(
          locale: context.locale,
          supportedLocales: context.supportedLocales,
          localizationsDelegates: context.localizationDelegates,
          theme: dark ? ThemeData.dark() : ThemeData.light(),
          builder: (context, child) => MediaQuery(
            data: MediaQuery.of(
              context,
            ).copyWith(textScaler: TextScaler.linear(scale)),
            child: child!,
          ),
          home: ChangeNotifierProvider(
            create: (_) => AchievementProvider(repository: _Repo()),
            child: const AchievementsScreen(),
          ),
        ),
      ),
    ),
  );
  await tester.pumpAndSettle();
}

void main() {
  setUpAll(() async {
    SharedPreferences.setMockInitialValues({});
    await EasyLocalization.ensureInitialized();
  });

  for (final width in [320.0, 390.0, 600.0, 768.0, 1440.0]) {
    testWidgets('all four rarities fit the Vietnamese grid at ${width}px', (
      tester,
    ) async {
      await _open(
        tester,
        Size(width, 950),
        dark: width == 390 || width == 1440,
      );
      // Duplicate unlocks must not inflate the collection total.
      expect(find.text('4 / 5 thành tích'), findsOneWidget);
      expect(find.text('80%'), findsOneWidget);
      final first = tester.getTopLeft(find.text('CEFR'));
      final next = tester.getTopLeft(find.text('Cột mốc thành tích'));
      if (width >= 768) {
        expect(next.dx, greaterThan(first.dx));
        expect(next.dy, closeTo(first.dy, 1));
      } else {
        expect(next.dx, first.dx);
        expect(next.dy, greaterThan(first.dy));
      }
      for (final (name, rarity) in [
        ('Chứng nhận C2', 'Huyền thoại'),
        ('Người luyện nói bền bỉ', 'Huyền thoại'),
        ('Tân thủ trò chơi', 'Phổ biến'),
        ('Bậc thầy ôn từ', 'Hiếm'),
        ('Nhà vô địch trò chơi', 'Sử thi'),
      ]) {
        final card = find.ancestor(
          of: find.text(name),
          matching: find.byType(AchievementCard),
        );
        final label = find.descendant(of: card, matching: find.text(rarity));
        expect(label, findsOneWidget);
        expect(tester.getRect(card).contains(tester.getCenter(label)), isTrue);
        expect(
          find.descendant(of: card, matching: find.byType(LegendaryGlow)),
          name == 'Chứng nhận C2' ? findsOneWidget : findsNothing,
        );
      }
    });
  }

  testWidgets(
    'at 2x text the detail sheet preserves rarity, lock state and sharing',
    (tester) async {
      await _open(tester, const Size(320, 568), scale: 2);
      for (final unlocked in [false, true]) {
        final name = unlocked ? 'Chứng nhận C2' : 'Người luyện nói bền bỉ';
        final item = find.text(name);
        await tester.scrollUntilVisible(
          item,
          140,
          scrollable: find.byType(Scrollable).first,
        );
        await tester.pumpAndSettle();
        await tester.tap(item);
        await tester.pumpAndSettle();
        final sheet = find.byType(BottomSheet);
        Finder inside(Finder target) =>
            find.descendant(of: sheet, matching: target);
        expect(inside(find.text('Huyền thoại')), findsOneWidget);
        expect(
          inside(find.byType(LegendaryGlow)),
          unlocked ? findsOneWidget : findsNothing,
        );
        final share = inside(find.text('Chia sẻ thành tích'));
        expect(share, unlocked ? findsOneWidget : findsNothing);
        final action = unlocked
            ? share
            : inside(find.text('Hoàn thành để mở khóa thành tích này!'));
        await tester.ensureVisible(action);
        await tester.pumpAndSettle();
        expect(action.hitTestable(), findsOneWidget);
        Navigator.pop(tester.element(sheet));
        await tester.pumpAndSettle();
      }
    },
  );
}
