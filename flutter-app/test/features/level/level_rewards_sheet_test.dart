import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/widgets/skeleton_loading.dart';
import 'package:lexilingo_app/core/network/api_client.dart';
import 'package:lexilingo_app/features/achievements/presentation/widgets/achievement_widgets.dart';
import 'package:lexilingo_app/features/gamification/presentation/providers/gamification_provider.dart';
import 'package:lexilingo_app/features/level/domain/services/level_calculator.dart';
import 'package:lexilingo_app/features/level/presentation/widgets/level_rewards_sheet.dart';
import 'package:provider/provider.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:lexilingo_app/features/level/data/datasources/level_rewards_data_source.dart';

void main() {
  test('parses the overview the backend sends', () {
    final overview = LevelRewardsOverview.fromJson({
      'numeric_level': 5,
      'total_xp': 1500,
      'rewards': [
        {'level': 2, 'gems': 10, 'xp_required': 100, 'status': 'claimed'},
        {'level': 5, 'gems': 30, 'xp_required': 1118, 'status': 'claimable'},
        {'level': 10, 'gems': 50, 'xp_required': 3162, 'status': 'locked'},
      ],
    });
    expect(overview.numericLevel, 5);
    expect(overview.rewards.map((r) => r.status), [
      LevelRewardStatus.claimed,
      LevelRewardStatus.claimable,
      LevelRewardStatus.locked,
    ]);
    expect(
      overview.rewards[1].copyWith(status: LevelRewardStatus.claimed).status,
      LevelRewardStatus.claimed,
    );
  });

  test('an unknown status never reads as claimable', () {
    final reward = LevelReward.fromJson({
      'level': 3,
      'gems': 10,
      'xp_required': 300,
      'status': 'something-new',
    });
    expect(reward.status, LevelRewardStatus.locked);
  });

  test(
    'combines gem rewards and actual badges, including badge-only levels',
    () {
      final overview = _overview();
      expect(overview.xpInLevel, 549);
      expect(overview.xpForNextLevel, 800);
      expect(overview.remainingXp, 251);
      expect(overview.progress, closeTo(0.68625, 0.000001));
      expect(overview.milestones.map((m) => m.level), [2, 3, 4, 5, 25, 100]);
      expect(overview.nextBadge?.level, 25);
      final badgeOnly = overview.milestones.last;
      expect(badgeOnly.reward, isNull);
      expect(badgeOnly.isClaimable, isFalse);
      final combined = overview.milestones.firstWhere((m) => m.level == 25);
      expect(combined.reward?.gems, 100);
      expect(combined.badges.single.isUnlocked, isFalse);
      final claimed = overview.withClaimed(25);
      expect(
        claimed.milestones.firstWhere((m) => m.level == 25).isComplete,
        isFalse,
      );
      expect(claimed.nextBadge?.level, 25);
    },
  );

  test('missing badge field is distinct from an empty catalog', () {
    final json = <String, dynamic>{'total_xp': 0, 'rewards': []};
    expect(LevelRewardsOverview.fromJson(json).badges, isNull);
    expect(
      LevelRewardsOverview.fromJson({...json, 'level_badges': []}).badges,
      isEmpty,
    );
  });

  test('claim must be confirmed for the requested level', () async {
    final api = _ClaimApi();
    final source = LevelRewardsDataSource(api);
    api.response = {
      'success': true,
      'data': {'level': 3, 'gems_awarded': 10},
    };
    expect(await source.claim(3), 10);
    api.response = {'level': 3, 'gems_awarded': 0, 'already_claimed': true};
    expect(await source.claim(3), 0);
    for (final invalid in [
      {'level': 3, 'gems_awarded': 0},
      {'level': 4, 'gems_awarded': 10},
      {'level': 3, 'gems_awarded': -10},
      {
        'success': false,
        'data': {'level': 3, 'gems_awarded': 10},
      },
    ]) {
      api.response = invalid;
      await expectLater(source.claim(3), throwsFormatException);
    }
  });

  testWidgets('mobile journey previews badges and filters milestones', (
    tester,
  ) async {
    final source = _Source(_overview());
    await _open(
      tester,
      source,
      _Wallet(),
      locale: const Locale('vi'),
      size: const Size(320, 568),
      brightness: Brightness.dark,
    );
    expect(find.text('Hành trình cấp độ'), findsOneWidget);
    await _reveal(tester, find.text('Huy hiệu tiếp theo'));
    expect(find.text('Huy hiệu cấp 25'), findsWidgets);
    expect(
      find.image(
        ResizeImage(const AssetImage('assets/badges/lv25.png'), width: 96),
      ),
      findsWidgets,
    );
    await tester.tap(find.text('Huy hiệu').hitTestable());
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('claim-3')), findsNothing);
    await _reveal(tester, find.byKey(const ValueKey('milestone-100')));
    expect(find.byKey(const ValueKey('claim-100')), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'confirmed claim updates before slow wallet refresh and prevents overlap',
    (tester) async {
      final source = _Source(_overview());
      final wallet = _Wallet();
      await _open(tester, source, wallet);
      final claim3 = find.byKey(const ValueKey('claim-3'));
      final claim4 = find.byKey(const ValueKey('claim-4'));
      await _reveal(tester, claim3);
      await tester.tap(claim3);
      await tester.pump();
      expect(tester.widget<FilledButton>(claim4).onPressed, isNull);
      expect(source.claimCalls, 1);
      source.claimResult.complete(10);
      await tester.pumpAndSettle();
      expect(find.text('+10 gems added to your wallet'), findsOneWidget);
      expect(claim3, findsNothing);
      expect(wallet.loads, 1);
      wallet.result.complete();
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('account switch dismisses stale popup before a claim can start', (
    tester,
  ) async {
    final source = _Source(_overview());
    final wallet = _Wallet();
    await _open(tester, source, wallet);
    final claim = find.byKey(const ValueKey('claim-3'));
    await _reveal(tester, claim);
    // Switch while the old button is still painted; the callback must refuse.
    wallet.switchAccount();
    await tester.tap(claim);
    await tester.pumpAndSettle();
    expect(source.claimCalls, 0);
    expect(find.byType(LevelRewardsSheet), findsNothing);
  });

  testWidgets('account switch during claim cannot update the new wallet', (
    tester,
  ) async {
    final source = _Source(_overview());
    final wallet = _Wallet();
    await _open(tester, source, wallet);
    final claim = find.byKey(const ValueKey('claim-3'));
    await _reveal(tester, claim);
    await tester.tap(claim);
    await tester.pump();
    wallet.switchAccount();
    await tester.pumpAndSettle();
    source.claimResult.complete(10);
    await tester.pumpAndSettle();
    expect(find.byType(LevelRewardsSheet), findsNothing);
    expect(wallet.loads, 0);
    expect(tester.takeException(), isNull);
  });

  testWidgets('old server badge lookup does not block gem claim or erase it', (
    tester,
  ) async {
    final modern = _overview();
    final source = _Source(
      LevelRewardsOverview(
        numericLevel: modern.numericLevel,
        totalXp: modern.totalXp,
        rewards: modern.rewards,
      ),
    );
    final wallet = _Wallet();
    await _open(tester, source, wallet, settle: false);
    final claim = find.byKey(const ValueKey('claim-3'));
    // The pending legacy request keeps the badge card's place.
    expect(find.byType(SkeletonPanel), findsOneWidget);
    await tester.ensureVisible(claim);
    await tester.pump(const Duration(milliseconds: 400));
    await tester.tap(claim);
    await tester.pump();
    source.claimResult.complete(10);
    await tester.pump();
    source.legacyResult.complete(modern.badges!);
    await tester.pumpAndSettle();
    expect(claim, findsNothing);
    expect(find.text('+10 gems added to your wallet'), findsOneWidget);
    // The claim row was scrolled to, so the card is above it.
    await tester.drag(find.byType(ListView), const Offset(0, 600));
    await tester.pumpAndSettle();
    expect(find.byType(SkeletonPanel), findsNothing);
    expect(find.text('Next badge'), findsOneWidget);
    expect(find.byType(AchievementBadge), findsWidgets);
    wallet.result.complete();
  });

  testWidgets('long localized claim fits below milestone at large text size', (
    tester,
  ) async {
    await _open(
      tester,
      _Source(_overview()),
      _Wallet(),
      locale: const Locale('fr'),
      size: const Size(320, 568),
      textScale: 1.6,
    );
    final claim = find.byKey(const ValueKey('claim-3'));
    await _reveal(tester, claim);
    final title = find.text('Niveau 3');
    expect(title, findsOneWidget);
    expect(
      tester.getRect(title).bottom,
      lessThanOrEqualTo(tester.getRect(claim).top),
    );
    expect(tester.getSize(title).width, greaterThan(140));
    expect(tester.takeException(), isNull);
  });

  testWidgets('desktop sheet respects readable width', (tester) async {
    await _open(
      tester,
      _Source(_overview()),
      _Wallet(),
      size: const Size(1440, 900),
    );
    expect(
      tester.getSize(find.byType(LevelRewardsSheet)).width,
      lessThanOrEqualTo(560),
    );
    expect(tester.takeException(), isNull);
  });

  testWidgets('failed claim remains available for retry', (tester) async {
    final source = _Source(_overview());
    await _open(tester, source, _Wallet());
    final claim = find.byKey(const ValueKey('claim-3'));
    await _reveal(tester, claim);
    await tester.tap(claim);
    await tester.pump();
    source.claimResult.completeError(StateError('network'));
    await tester.pumpAndSettle();
    expect(tester.widget<FilledButton>(claim).onPressed, isNotNull);
    expect(find.text('Could not claim this reward. Try again.'), findsWidgets);
    expect(tester.takeException(), isNull);
  });
}

LevelRewardsOverview _overview() => LevelRewardsOverview.fromJson({
  'numeric_level': 4,
  'total_xp': 1450,
  'rewards': [
    for (final (level, gems, status) in [
      (2, 10, 'claimed'),
      (3, 10, 'claimable'),
      (4, 15, 'claimable'),
      (5, 30, 'locked'),
      (25, 100, 'locked'),
    ])
      {
        'level': level,
        'gems': gems,
        'status': status,
        'xp_required': LevelCalculator.totalXpForLevel(level),
      },
  ],
  'level_badges': [
    for (final level in [100, 25])
      {
        'achievement': {
          'id': 'badge-$level',
          'slug': 'level_$level',
          'name': 'Level $level',
          'description': 'Level milestone',
          'condition_type': 'numeric_level',
          'condition_value': level,
          'category': 'level',
          'rarity': 'rare',
          'xp_reward': 40,
          'gems_reward': 20,
        },
        'xp_required': LevelCalculator.totalXpForLevel(level),
        'is_unlocked': false,
      },
  ],
});

class _ClaimApi extends Fake implements ApiClient {
  Map<String, dynamic> response = {};
  @override
  Future<Map<String, dynamic>> post(
    String path, {
    Map<String, String>? headers,
    Object? body,
    Duration? timeout,
  }) async => response;
}

class _Source extends LevelRewardsDataSource {
  _Source(this.overview) : super(_ClaimApi());
  final LevelRewardsOverview overview;
  final claimResult = Completer<int>();
  final legacyResult = Completer<List<LevelRewardBadge>>();
  @override
  Future<List<LevelRewardBadge>> fetchLegacyBadges() => legacyResult.future;
  int claimCalls = 0;
  @override
  Future<LevelRewardsOverview> fetch() async => overview;
  @override
  Future<int> claim(int level) {
    claimCalls++;
    return claimResult.future;
  }
}

class _Wallet extends Fake with ChangeNotifier implements GamificationProvider {
  @override
  int sessionEpoch = 0;
  void switchAccount() {
    sessionEpoch++;
    notifyListeners();
  }

  final result = Completer<void>();
  int loads = 0;
  @override
  Future<void> loadWallet({Duration? maxAge}) {
    loads++;
    return result.future;
  }
}

class _FileLoader extends AssetLoader {
  @override
  Future<Map<String, dynamic>> load(String path, Locale locale) async =>
      jsonDecode(
            File('assets/i18n/${locale.languageCode}.json').readAsStringSync(),
          )
          as Map<String, dynamic>;
}

Future<void> _open(
  WidgetTester tester,
  _Source source,
  _Wallet wallet, {
  Locale locale = const Locale('en'),
  Size size = const Size(390, 844),
  Brightness brightness = Brightness.light,
  double textScale = 1.0,
  bool settle = true,
}) async {
  SharedPreferences.setMockInitialValues({});
  await EasyLocalization.ensureInitialized();
  EasyLocalization.logger.enableLevels = [];
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(
    ChangeNotifierProvider<GamificationProvider>.value(
      value: wallet,
      child: EasyLocalization(
        supportedLocales: const [
          Locale('en'),
          Locale('vi'),
          Locale('fr'),
          Locale('es'),
          Locale('ja'),
          Locale('ko'),
          Locale('zh'),
        ],
        path: 'assets/i18n',
        assetLoader: _FileLoader(),
        startLocale: locale,
        fallbackLocale: const Locale('en'),
        saveLocale: false,
        child: Builder(
          builder: (context) => MaterialApp(
            theme: ThemeData(useMaterial3: true, brightness: brightness),
            locale: context.locale,
            supportedLocales: context.supportedLocales,
            localizationsDelegates: context.localizationDelegates,
            builder: (context, child) => MediaQuery(
              data: MediaQuery.of(
                context,
              ).copyWith(textScaler: TextScaler.linear(textScale)),
              child: child!,
            ),
            home: Scaffold(
              body: Builder(
                builder: (context) => TextButton(
                  onPressed: () =>
                      LevelRewardsSheet.show(context, dataSource: source),
                  child: const Text('open'),
                ),
              ),
            ),
          ),
        ),
      ),
    ),
  );
  await tester.pumpAndSettle();
  await tester.tap(find.text('open'));
  if (settle) {
    await tester.pumpAndSettle();
  } else {
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 500));
  }
}

Future<void> _reveal(WidgetTester tester, Finder finder) async {
  if (finder.hitTestable().evaluate().isEmpty) {
    await tester.scrollUntilVisible(
      finder,
      160,
      scrollable: find.byType(Scrollable).first,
    );
    await tester.ensureVisible(finder);
    await tester.pumpAndSettle();
  }
}
