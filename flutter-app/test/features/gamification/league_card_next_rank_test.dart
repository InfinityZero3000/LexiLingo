import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/leaderboard_entry.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/league_card.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _Loader extends AssetLoader {
  const _Loader();

  @override
  Future<Map<String, dynamic>> load(String path, Locale locale) async => {
    'gamification': {
      'rankWeekly': 'Rank #{rank} · {xp} XP',
      'league': {
        'needsCefr': 'Certify',
        'notJoined': 'Earn XP to join',
        'lastWeek': 'Last week #{rank}',
        'lastWeekGems': 'Last week #{rank} +{gems}',
      },
    },
    'leaderboard': {'leagueName': '{rank} League'},
  };
}

/// The card says what the next tier needs: XP, or a certified CEFR level.
void main() {
  setUpAll(() async {
    TestWidgetsFlutterBinding.ensureInitialized();
    SharedPreferences.setMockInitialValues({});
    EasyLocalization.logger.enableLevels = [];
    await EasyLocalization.ensureInitialized();
  });

  Future<void> pumpCard(WidgetTester tester, LeagueStatusEntity status) async {
    await tester.pumpWidget(
      EasyLocalization(
        supportedLocales: const [Locale('en')],
        path: 'assets/i18n',
        startLocale: const Locale('en'),
        assetLoader: const _Loader(),
        child: Builder(
          builder: (context) => MaterialApp(
            locale: context.locale,
            supportedLocales: context.supportedLocales,
            localizationsDelegates: context.localizationDelegates,
            routes: {'/level-exam': (_) => const Text('level exam')},
            home: Scaffold(body: LeagueCard(status: status)),
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();
  }

  testWidgets('shows the XP still needed for the next tier', (tester) async {
    await pumpCard(
      tester,
      const LeagueStatusEntity(
        league: 'silver',
        currentRank: 1,
        xpEarned: 65,
        nextRank: 'gold',
        xpToNextRank: 600,
      ),
    );
    expect(find.textContaining('600 XP'), findsOneWidget);
    expect(find.textContaining('Certify'), findsNothing);
  });

  testWidgets('shows both when XP and a certificate are still missing', (
    tester,
  ) async {
    await pumpCard(
      tester,
      const LeagueStatusEntity(
        league: 'silver',
        currentRank: 1,
        xpEarned: 65,
        nextRank: 'gold',
        xpToNextRank: 900,
        cefrRequired: 'A2',
      ),
    );
    expect(find.textContaining('900 XP'), findsOneWidget);
    expect(find.text('Certify · A2'), findsOneWidget);
  });

  testWidgets('sends a learner blocked by CEFR to the level exam', (
    tester,
  ) async {
    await pumpCard(
      tester,
      const LeagueStatusEntity(
        league: 'silver',
        currentRank: 1,
        xpEarned: 65,
        nextRank: 'gold',
        xpToNextRank: 0,
        cefrRequired: 'A2',
        blockedByCefr: true,
      ),
    );
    await tester.tap(find.text('Certify · A2'));
    await tester.pumpAndSettle();
    expect(find.text('level exam'), findsOneWidget);
  });

  testWidgets('before the first XP of the week it says how to join', (
    tester,
  ) async {
    await pumpCard(
      tester,
      const LeagueStatusEntity(
        league: 'bronze',
        currentRank: 0,
        xpEarned: 0,
        joined: false,
      ),
    );
    expect(find.text('Earn XP to join'), findsOneWidget);
    expect(find.textContaining('Rank #'), findsNothing);
  });

  test('last week shows only once settled, with its gems', () {
    LeagueStatusEntity parse(Map<String, dynamic> lastWeek) =>
        LeagueStatusEntity.fromJson({'league': 'bronze', 'last_week': lastWeek});

    final paid = parse({'rank': 2, 'gems': 30, 'settled': true});
    expect((paid.lastWeekRank, paid.lastWeekGems), (2, 30));
    final pending = parse({'rank': null, 'gems': 0, 'settled': false});
    expect(pending.lastWeekRank, isNull);
  });

  testWidgets('shows last week\'s place and gems', (tester) async {
    await pumpCard(
      tester,
      const LeagueStatusEntity(
        league: 'bronze',
        currentRank: 4,
        xpEarned: 120,
        lastWeekRank: 2,
        lastWeekGems: 30,
      ),
    );
    expect(find.text('Last week #2 +30'), findsOneWidget);
  });
}
