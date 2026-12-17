import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/core/utils/freshness.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/inventory_item.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/leaderboard_entry.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/shop_item.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/starter_reward.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/wallet.dart';
import 'package:lexilingo_app/features/gamification/domain/repositories/gamification_repository.dart';
import 'package:lexilingo_app/features/gamification/presentation/providers/gamification_provider.dart';

class _Repo implements GamificationRepository {
  int inventoryCalls = 0;
  int walletCalls = 0;

  @override
  Future<List<InventoryItemEntity>> getInventory() async {
    inventoryCalls++;
    return [];
  }

  @override
  Future<WalletEntity> getWallet() async {
    walletCalls++;
    return WalletEntity.fromJson({'gems': 5, 'user_id': 'u'});
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => throw UnimplementedError();
}

void main() {
  test(
    'a passive reload within the window is skipped; an explicit one is not',
    () async {
      final repo = _Repo();
      final provider = GamificationProvider(repository: repo);

      await provider.loadInventory(maxAge: kPassiveReloadWindow);
      await provider.loadInventory(maxAge: kPassiveReloadWindow);
      expect(repo.inventoryCalls, 1);

      await provider.loadInventory();
      expect(
        repo.inventoryCalls,
        2,
        reason: 'no maxAge means the caller needs fresh data',
      );
    },
  );

  test('reset forgets freshness so the next account always loads', () async {
    final repo = _Repo();
    final provider = GamificationProvider(repository: repo);

    await provider.loadInventory(maxAge: kPassiveReloadWindow);
    provider.reset();
    await provider.loadInventory(maxAge: kPassiveReloadWindow);
    expect(repo.inventoryCalls, 2);
  });
}
