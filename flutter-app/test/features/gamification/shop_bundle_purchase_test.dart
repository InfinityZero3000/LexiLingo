import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/inventory_item.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/shop_item.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/wallet.dart';
import 'package:lexilingo_app/features/gamification/domain/repositories/gamification_repository.dart';
import 'package:lexilingo_app/features/gamification/presentation/providers/gamification_provider.dart';
import 'package:lexilingo_app/features/gamification/presentation/screens/shop_screen.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/shop_purchase_dialog.dart';
import 'package:provider/provider.dart';

ShopItemEntity _bundle({int? stock}) => ShopItemEntity.fromJson({
  'id': 'bundle',
  'name': 'Gamer Bundle',
  'description': '3 x Time Freeze, 2 x Skip Token',
  'item_type': 'bundle',
  'price_gems': 70,
  'stock_quantity': stock,
  'effects': {'pack': 'gamer'},
  'contents': [
    {'name': 'Time Freeze', 'quantity': 3, 'item_type': 'time_freeze'},
    {'name': 'Skip Token', 'quantity': 2, 'item_type': 'skip_token'},
  ],
});

class _Repo implements GamificationRepository {
  _Repo({this.gems = 100});

  final int gems;
  int purchases = 0;

  @override
  Future<WalletEntity> getWallet() async =>
      WalletEntity(id: 'w', userId: 'u', gems: gems);
  @override
  Future<List<ShopItemEntity>> getShopItems() async => [_bundle()];
  @override
  Future<List<InventoryItemEntity>> getInventory() async => [];
  @override
  Future<bool> purchaseItem(String itemId, {int quantity = 1}) async {
    purchases++;
    return true;
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => throw UnimplementedError();
}

Future<void> _pumpShop(WidgetTester tester, _Repo repo) async {
  tester.view.physicalSize = const Size(375, 800);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(
    ChangeNotifierProvider(
      create: (_) => GamificationProvider(repository: repo),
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
  test(
    'contents are read from the shop payload, and zero stock is sold out',
    () {
      final item = _bundle(stock: 0);
      expect(item.contents.map((c) => (c.item.name, c.quantity)), [
        ('Time Freeze', 3),
        ('Skip Token', 2),
      ]);
      expect(item.isOutOfStock, isTrue);
      expect(_bundle().isOutOfStock, isFalse);
    },
  );

  testWidgets('a bundle shows its contents before and after buying, once', (
    tester,
  ) async {
    final repo = _Repo();
    await _pumpShop(tester, repo);

    // Two taps before the first confirmation is up must not stack a second one.
    await tester.tap(find.text('shop.buy'));
    await tester.tap(find.text('shop.buy'), warnIfMissed: false);
    await tester.pumpAndSettle();
    expect(find.byType(ShopPurchaseDialog), findsOneWidget);
    expect(find.text('Time Freeze'), findsOneWidget);
    // The bundle row and the "×3" quantity preset.
    expect(find.text('×3'), findsNWidgets(2));

    await tester.tap(find.text('shop.purchase'));
    await tester.pumpAndSettle();
    expect(repo.purchases, 1);
    expect(find.text('shop.bundleAdded'), findsOneWidget);
    expect(find.text('Skip Token'), findsOneWidget);
    expect(find.text('shop.inventoryTitle'), findsOneWidget);

    await tester.tap(find.text('shop.great'));
    await tester.pumpAndSettle();
    expect(find.text('shop.bundleAdded'), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('tapping an unaffordable item says why', (tester) async {
    final repo = _Repo(gems: 5);
    await _pumpShop(tester, repo);

    await tester.tap(find.text('shop.buy'));
    await tester.pumpAndSettle();
    expect(find.text('shop.notEnoughGems'), findsOneWidget);
    expect(repo.purchases, 0);
  });

  testWidgets('the reveal is complete at once with animations off', (
    tester,
  ) async {
    tester.platformDispatcher.accessibilityFeaturesTestValue =
        const FakeAccessibilityFeatures(disableAnimations: true);
    addTearDown(tester.platformDispatcher.clearAccessibilityFeaturesTestValue);
    await _pumpShop(tester, _Repo());

    await tester.tap(find.text('shop.buy'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('shop.purchase'));
    await tester.pump();
    await tester.pump();

    final fades = tester.widgetList<FadeTransition>(
      find.ancestor(
        of: find.text('Skip Token'),
        matching: find.byType(FadeTransition),
      ),
    );
    expect(fades.map((f) => f.opacity.value), everyElement(1));
  });
}
