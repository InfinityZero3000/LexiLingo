import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/inventory_item.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/leaderboard_entry.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/shop_item.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/starter_reward.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/wallet.dart';
import 'package:lexilingo_app/features/gamification/domain/repositories/gamification_repository.dart';
import 'package:lexilingo_app/features/gamification/presentation/providers/gamification_provider.dart';
import 'package:lexilingo_app/features/gamification/presentation/screens/shop_screen.dart';
import 'package:provider/provider.dart';

class _Repo implements GamificationRepository {
  _Repo(this.items);
  List<InventoryItemEntity> items;
  int inventoryCalls = 0;
  String? activatedInventoryId;
  bool failActivation = false;

  @override
  Future<List<InventoryItemEntity>> getInventory() async {
    inventoryCalls++;
    return items;
  }

  @override
  Future<WalletEntity> getWallet() async => throw UnimplementedError();
  @override
  Future<List<WalletTransactionEntity>> getTransactions({int limit = 50, int offset = 0}) async => [];
  @override
  Future<StarterRewardEntity?> getPendingStarterReward() async => null;
  @override
  Future<bool> acknowledgeStarterReward() async => false;
  @override
  Future<List<ShopItemEntity>> getShopItems() async => [];
  @override
  Future<bool> purchaseItem(String itemId, {int quantity = 1}) async => false;
  @override
  Future<Map<String, dynamic>?> useItem(
    String inventoryId, {
    String? gameSessionId,
    String? gameItemId, List<String?>? scrambleSlots, String? lessonAttemptId,
  }) async {
    activatedInventoryId = inventoryId;
    if (failActivation) return null;
    items = [_boost(DateTime.now().add(const Duration(hours: 2)), quantity: 0)];
    return {'multiplier': 2};
  }

  @override
  Future<String?> equipAvatar(String inventoryId) async => null;
  @override
  Future<LeaderboardEntity> getLeaderboard(String league) async =>
      throw UnimplementedError();
  @override
  Future<LeagueStatusEntity> getLeagueStatus() async =>
      throw UnimplementedError();
}

InventoryItemEntity _boost(
  DateTime expiresAt, {
  String id = 'inv',
  bool active = true,
  int quantity = 1,
}) => InventoryItemEntity.fromJson({
  'id': id,
  'item': {
    'id': 'item',
    'name': 'Double XP',
    'description': 'd',
    'category': 'boosts',
    'price_gems': 50,
    'icon_url': '',
    'effect_type': 'double_xp',
    'effect_duration': 24,
    'effects': {},
    'is_available': true,
  },
  'quantity': quantity,
  'is_active': active,
  'expires_at': expiresAt.toUtc().toIso8601String(),
  'activated_at': DateTime.now().toUtc().toIso8601String(),
  'purchased_at': DateTime.now().toUtc().toIso8601String(),
});

Future<void> _pumpShop(WidgetTester tester, _Repo repo, double width) async {
  tester.view.physicalSize = Size(width, 800);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  final provider = GamificationProvider(repository: repo);
  await tester.pumpWidget(
    ChangeNotifierProvider.value(
      value: provider,
      child: const MaterialApp(home: ShopScreen()),
    ),
  );
  await tester.runAsync(
    () => Future<void>.delayed(const Duration(milliseconds: 200)),
  );
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 300));
}

void main() {
  testWidgets('shop shows the active boost bar with remaining time at 375px', (
    tester,
  ) async {
    final repo = _Repo([_boost(DateTime.now().add(const Duration(hours: 2)))]);
    await _pumpShop(tester, repo, 375);
    expect(find.text('2× XP'), findsOneWidget);
    expect(find.textContaining('1h'), findsOneWidget);
    expect(find.byType(TabBar), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('shop reserves no space for the bar without active boosts', (
    tester,
  ) async {
    await _pumpShop(tester, _Repo([]), 375);
    expect(find.text('2× XP'), findsNothing);
    expect(find.byType(TabBar), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('scrolling inventory cannot replay a failed use', (tester) async {
    final repo = _Repo(List.generate(20, (i) => _boost(DateTime.now(), active: false, id: 'inv$i')))
      ..failActivation = true;
    await _pumpShop(tester, repo, 375);
    await tester.tap(find.byIcon(Icons.inventory_2_outlined));
    await tester.pumpAndSettle();
    await tester.tap(find.text('shop.activateInventoryItem').first);
    await tester.pumpAndSettle();
    final host = tester.element(find.byType(FxNudge));
    final scroll = find.byType(ListView).last;
    for (final delta in [-1500.0, 1500.0]) {
      await tester.drag(scroll, Offset(0, delta));
      await tester.pumpAndSettle();
      expect(tester.element(find.byType(FxNudge)), same(host));
      expect(tester.widget<FxNudge>(find.byType(FxNudge)).eventId, 'inv0:1');
    }
  });

  testWidgets('opens inventory and activates an owned XP boost', (
    tester,
  ) async {
    final repo = _Repo([
      _boost(DateTime.now().add(const Duration(hours: 2)), active: false),
    ]);
    await _pumpShop(tester, repo, 375);
    expect(find.text('2× XP'), findsNothing);

    await tester.tap(find.byIcon(Icons.inventory_2_outlined));
    await tester.pumpAndSettle();
    expect(find.text('Double XP'), findsOneWidget);

    repo.failActivation = true;
    await tester.tap(find.text('shop.activateInventoryItem'));
    await tester.pumpAndSettle();
    expect(tester.widget<FxNudge>(find.byType(FxNudge)).eventId, 'inv:1');
    expect(tester.widget<FxPop>(find.byType(FxPop)).eventId, isNull);

    repo.failActivation = false;
    await tester.tap(find.text('shop.activateInventoryItem'));
    await tester.pumpAndSettle();
    expect(tester.widget<FxPop>(find.byType(FxPop)).eventId, 'inv:2');
    expect(tester.widget<FxNudge>(find.byType(FxNudge)).eventId, isNull);
    expect(repo.activatedInventoryId, 'inv');
    expect(find.text('shop.activateInventoryItem'), findsNothing);
    expect(find.text('shop.inventoryUsed'), findsWidgets);
    expect(tester.takeException(), isNull);
  });
}
