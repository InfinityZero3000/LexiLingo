import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/inventory_item.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/leaderboard_entry.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/shop_item.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/starter_reward.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/wallet.dart';
import 'package:lexilingo_app/features/gamification/domain/repositories/gamification_repository.dart';
import 'package:lexilingo_app/features/gamification/presentation/providers/gamification_provider.dart';

class _DeferredLeaderboardRepository implements GamificationRepository {
  final Map<String, Completer<LeaderboardEntity>> pending = {};

  @override
  Future<LeaderboardEntity> getLeaderboard(String league) =>
      (pending[league] = Completer<LeaderboardEntity>()).future;

  @override
  Future<List<InventoryItemEntity>> getInventory() async => [];
  @override
  Future<WalletEntity> getWallet() async =>
      const WalletEntity(id: 'wallet', userId: 'learner', gems: 0);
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
  }) async => null;
  @override
  Future<String?> equipAvatar(String inventoryId) async => null;
  @override
  Future<LeagueStatusEntity> getLeagueStatus() async =>
      const LeagueStatusEntity(league: 'bronze', currentRank: 1, xpEarned: 0);
}

LeaderboardEntity _board(String league) => LeaderboardEntity(
  league: league,
  weekStart: DateTime(2026, 1, 5),
  weekEnd: DateTime(2026, 1, 11),
  entries: const [],
);

void main() {
  setUp(() => SharedPreferences.setMockInitialValues({}));
  test(
    'a slow response for a previous league does not change the selection',
    () async {
      final repo = _DeferredLeaderboardRepository();
      final provider = GamificationProvider(repository: repo);

      provider.setLeague('silver');
      provider.setLeague('gold');
      expect(provider.selectedLeague, 'gold');

      repo.pending['gold']!.complete(_board('gold'));
      await Future<void>.delayed(Duration.zero);
      repo.pending['silver']!.complete(_board('silver'));
      await Future<void>.delayed(Duration.zero);

      expect(provider.selectedLeague, 'gold');
      expect(provider.leaderboard?.league, 'gold');
      expect(provider.leaderboardFor('silver')?.league, 'silver');
      provider.dispose();
    },
  );

  test(
    'background refresh preserves a league chosen while it is loading',
    () async {
      final repo = _DeferredLeaderboardRepository();
      final provider = GamificationProvider(repository: repo);
      final bronze = provider.loadLeaderboard(league: 'bronze');
      repo.pending['bronze']!.complete(_board('bronze'));
      await bronze;
      final silver = provider.loadLeaderboard(league: 'silver');
      repo.pending['silver']!.complete(_board('silver'));
      await silver;

      final refresh = provider.refreshProgress();
      expect(provider.selectedLeague, 'silver');
      provider.setLeague('gold');
      repo.pending['gold']!.complete(_board('gold'));
      repo.pending['bronze']!.complete(_board('bronze'));
      repo.pending['silver']!.complete(_board('silver'));
      await refresh;
      await Future<void>.delayed(Duration.zero);

      expect(provider.selectedLeague, 'gold');
      expect(provider.leaderboard?.league, 'gold');
      provider.dispose();
    },
  );

  test(
    'a background refresh completing after reset restores no old league',
    () async {
      final repo = _DeferredLeaderboardRepository();
      final provider = GamificationProvider(repository: repo);
      final loaded = provider.loadLeaderboard(league: 'silver');
      repo.pending['silver']!.complete(_board('silver'));
      await loaded;
      final refresh = provider.refreshProgress();
      provider.reset();
      repo.pending['silver']!.complete(_board('silver'));
      await refresh;

      expect(provider.selectedLeague, 'bronze');
      expect(provider.leaderboard, isNull);
      expect(provider.leaderboardFor('silver'), isNull);
      provider.dispose();
    },
  );
}
