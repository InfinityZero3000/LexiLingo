import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:lexilingo_app/core/network/api_config.dart';
import 'package:lexilingo_app/core/network/response_models.dart';
import 'package:lexilingo_app/core/services/user_scope_service.dart';
import 'package:lexilingo_app/features/gamification/domain/repositories/gamification_repository.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/shop_item.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/wallet.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/leaderboard_entry.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/inventory_item.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/starter_reward.dart';
import 'package:lexilingo_app/core/error/user_error_text.dart';
import 'package:lexilingo_app/core/utils/freshness.dart';

/// Manages Shop, Wallet, Leaderboard, and Inventory state.
class GamificationProvider extends ChangeNotifier {
  GamificationProvider({
    required GamificationRepository repository,
    bool? enableStarterReward,
  }) : _repository = repository,
       _enableStarterReward =
           enableStarterReward ?? ApiConfig.enableStarterReward;

  final GamificationRepository _repository;
  final bool _enableStarterReward;

  // ============== Wallet State ==============
  WalletEntity? _wallet;
  List<WalletTransactionEntity> _transactions = [];
  bool _isLoadingWallet = false;
  String? _walletError;

  WalletEntity? get wallet => _wallet;
  List<WalletTransactionEntity> get transactions => _transactions;
  bool get isLoadingWallet => _isLoadingWallet;
  String? get walletError => _walletError;
  int get gems => _wallet?.gems ?? 0;

  /// No balance and the last load failed: show a retry, not a fake 0.
  bool get walletUnavailable => _wallet == null && _walletError != null;
  StarterRewardEntity? _pendingStarterReward;
  bool _isLoadingStarterReward = false;

  StarterRewardEntity? get pendingStarterReward => _pendingStarterReward;
  bool get isLoadingStarterReward => _isLoadingStarterReward;

  // ============== Shop State ==============
  List<ShopItemEntity> _shopItems = [];
  bool _isLoadingShop = false;
  String? _shopError;
  String _selectedCategory = 'all';

  List<ShopItemEntity> get shopItems => _shopItems;
  bool get isLoadingShop => _isLoadingShop;
  String? get shopError => _shopError;
  String get selectedCategory => _selectedCategory;

  List<ShopItemEntity> get filteredShopItems {
    if (_selectedCategory == 'all') return _shopItems;
    return _shopItems
        .where((item) => item.category == _selectedCategory)
        .toList();
  }

  // ============== Inventory State ==============
  List<InventoryItemEntity> _inventory = [];
  bool _isLoadingInventory = false;
  bool _hasLoadedInventory = false;
  int _inventoryRequest = 0;
  String? _inventoryError;
  final Set<String> _usingInventoryIds = {};
  bool isUsingInventory(String id) => _usingInventoryIds.contains(id);

  List<InventoryItemEntity> get inventory => _inventory;

  List<InventoryItemEntity> get activeBoosts => _inventory
      .where((i) => i.isActive && !i.isExpired && i.expiresAt != null)
      .toList();

  /// Owned, usable in-game power-ups of a given [itemType] (e.g.
  /// [ShopItemEntity.effectTimeFreeze]), used by the games feature's
  /// power-up tray to show what the player can consume mid-game.
  List<InventoryItemEntity> powerUpsOf(String itemType) => _inventory
      .where((i) => i.item.effectType == itemType && i.quantity > 0)
      .toList();

  /// Total remaining quantity owned for a specific shop item ID.
  int ownedQuantityOfItem(String shopItemId) => _inventory
      .where((entry) => entry.item.id == shopItemId && entry.quantity > 0)
      .fold<int>(0, (sum, entry) => sum + entry.quantity);

  /// Total remaining quantity owned across all items of [effectType].
  int ownedQuantityOfType(String? effectType) {
    if (effectType == null) return 0;
    return _inventory
        .where(
          (entry) => entry.item.effectType == effectType && entry.quantity > 0,
        )
        .fold<int>(0, (sum, entry) => sum + entry.quantity);
  }

  /// First usable inventory entry for a given [shopItemId] or [effectType].
  InventoryItemEntity? usableInventoryForItem(ShopItemEntity item) {
    for (final entry in _inventory) {
      if (entry.item.id == item.id && entry.quantity > 0) return entry;
    }
    for (final entry in _inventory) {
      if (entry.item.effectType == item.effectType && entry.quantity > 0) {
        return entry;
      }
    }
    return null;
  }

  /// Cheapest available catalog item matching [effectType], if loaded.
  ShopItemEntity? shopItemForType(String effectType) {
    ShopItemEntity? best;
    for (final item in _shopItems) {
      if (item.effectType == effectType &&
          item.isAvailable &&
          !item.isOutOfStock &&
          (best == null || item.priceGems < best.priceGems)) {
        best = item;
      }
    }
    return best;
  }

  /// Total count of usable items + active boosts currently in inventory.
  int get totalInventoryBadgeCount {
    final activeIds = activeBoosts.map((e) => e.id).toSet();
    var total = 0;
    for (final entry in _inventory) {
      if (entry.quantity > 0) {
        total += entry.item.isAvatar ? 1 : entry.quantity;
      } else if (activeIds.contains(entry.id)) {
        total += 1;
      }
    }
    return total;
  }

  bool get isLoadingInventory => _isLoadingInventory;
  String? get inventoryError => _inventoryError;
  bool ownsItem(String shopItemId) =>
      _inventory.any((entry) => entry.item.id == shopItemId);
  List<String> get ownedAvatarUrls => _inventory
      .where((entry) => entry.item.isAvatar)
      .map((entry) => entry.item.avatarUrl)
      .whereType<String>()
      .toSet()
      .toList();

  // ============== Leaderboard State ==============
  final Map<String, LeaderboardEntity> _leaderboards = {};
  final Set<String> _loadingLeaderboardLeagues = {};
  LeagueStatusEntity? _leagueStatus;
  bool _isLoadingLeagueStatus = false;
  String? _leagueStatusError;
  String? get leagueStatusError => _leagueStatusError;
  String? _leaderboardError;
  String _selectedLeague = 'bronze';

  String? _leagueChangedFrom;
  String? _leagueChangedTo;

  LeaderboardEntity? get leaderboard =>
      _leaderboards[_selectedLeague.toLowerCase()];
  LeaderboardEntity? leaderboardFor(String league) =>
      _leaderboards[league.toLowerCase()];
  LeagueStatusEntity? get leagueStatus => _leagueStatus;
  bool get isLoadingLeagueStatus => _isLoadingLeagueStatus;
  bool get isLoadingLeaderboard => _loadingLeaderboardLeagues.isNotEmpty;
  bool isLoadingLeaderboardFor(String league) =>
      _loadingLeaderboardLeagues.contains(league.toLowerCase());
  String? get leaderboardError => _leaderboardError;
  String get selectedLeague => _selectedLeague;

  String? get leagueChangedFrom => _leagueChangedFrom;
  String? get leagueChangedTo => _leagueChangedTo;

  void clearLeagueChange() {
    _leagueChangedFrom = null;
    _leagueChangedTo = null;
    notifyListeners();
  }

  // ============== Session ==============
  /// Bumped by [reset]; a response that started before it belongs to the
  /// previous account and is dropped.
  int _epoch = 0;

  /// Identifies the account associated with an in-flight wallet action.
  int get sessionEpoch => _epoch;

  @override
  void dispose() {
    _epoch++;
    super.dispose();
  }

  /// Drops every per-user value so the next account never sees the last one's.
  void reset() {
    _epoch++;
    _usingInventoryIds.clear();
    _walletRequest++;
    _walletFreshness.invalidate();
    _inventoryFreshness.invalidate();
    _purchaseNeedsVerifiedEmail = false;
    _wallet = null;
    _transactions = [];
    _isLoadingWallet = false;
    _walletError = null;
    _pendingStarterReward = null;
    _isLoadingStarterReward = false;
    _shopItems = [];
    _isLoadingShop = false;
    _shopError = null;
    _selectedCategory = 'all';
    _inventory = [];
    _isLoadingInventory = false;
    _hasLoadedInventory = false;
    _inventoryError = null;
    _leaderboards.clear();
    _loadingLeaderboardLeagues.clear();
    _leagueStatus = null;
    _isLoadingLeagueStatus = false;
    _leagueStatusError = null;
    _leaderboardError = null;
    _selectedLeague = 'bronze';
    _leagueChangedFrom = null;
    _leagueChangedTo = null;
    notifyListeners();
  }

  // ============== Wallet Methods ==============
  int _walletRequest = 0;

  final Freshness _walletFreshness = Freshness();
  final Freshness _inventoryFreshness = Freshness();

  /// [maxAge] lets passive callers skip a reload of a balance read that recently;
  /// purchases and rewards reload without it.
  Future<void> loadWallet({Duration? maxAge}) async {
    if (_wallet != null && _walletFreshness.isFresh(maxAge)) return;
    final request = ++_walletRequest;
    _isLoadingWallet = true;
    _walletError = null;
    notifyListeners();
    try {
      final wallet = await _repository.getWallet();
      if (request == _walletRequest) {
        _wallet = wallet;
        _walletFreshness.mark();
      }
    } catch (e) {
      if (request == _walletRequest) _walletError = userErrorText(e);
      debugPrint('Error loading wallet: $e');
    } finally {
      if (request == _walletRequest) {
        _isLoadingWallet = false;
        notifyListeners();
      }
    }
  }

  /// How many rows the wallet screen shows; "See all" pages the rest.
  static const recentTransactionLimit = 10;

  Future<void> loadTransactions({int limit = recentTransactionLimit}) async {
    final epoch = _epoch;
    try {
      final transactions = await _repository.getTransactions(limit: limit);
      if (epoch != _epoch) return;
      _transactions = transactions;
      notifyListeners();
    } catch (e) {
      debugPrint('Error loading transactions: $e');
    }
  }

  /// One page of the full history, for the "See all" screen. Not stored here:
  /// the page owns its list, so the wallet's ten rows stay as they are.
  Future<List<WalletTransactionEntity>> fetchTransactionsPage({
    required int limit,
    required int offset,
  }) => _repository.getTransactions(limit: limit, offset: offset);

  Future<StarterRewardEntity?> loadPendingStarterReward() async {
    if (!_enableStarterReward) return null;
    if (_isLoadingStarterReward) return _pendingStarterReward;
    final epoch = _epoch;
    _isLoadingStarterReward = true;
    notifyListeners();
    try {
      final reward = await _repository.getPendingStarterReward();
      if (epoch != _epoch) return null;
      _pendingStarterReward = reward;
      return reward;
    } catch (e) {
      debugPrint('Error loading starter reward: $e');
      return null;
    } finally {
      if (epoch == _epoch) {
        _isLoadingStarterReward = false;
        notifyListeners();
      }
    }
  }

  Future<bool> acknowledgeStarterReward() async {
    if (!_enableStarterReward) return false;
    try {
      final epoch = _epoch;
      final ok = await _repository.acknowledgeStarterReward();
      if (ok && epoch == _epoch) {
        _pendingStarterReward = null;
        notifyListeners();
      }
      return ok;
    } catch (e) {
      debugPrint('Error acknowledging starter reward: $e');
      return false;
    }
  }

  // ============== Shop Methods ==============
  Future<void> ensureShopItemsLoaded() async {
    if (_shopItems.isNotEmpty || _isLoadingShop) return;
    try {
      await loadShopItems();
    } catch (_) {
      // Passive callers (e.g. in-game power-up tray) fall back gracefully.
    }
  }

  Future<void> loadShopItems() async {
    final epoch = _epoch;
    _isLoadingShop = true;
    _shopError = null;
    notifyListeners();
    try {
      final items = await _repository.getShopItems();
      if (epoch == _epoch) {
        _shopItems = items.where((item) => item.isSupportedByApp).toList();
      }
    } catch (e) {
      if (epoch == _epoch) _shopError = userErrorText(e);
      debugPrint('Error loading shop items: $e');
    } finally {
      if (epoch == _epoch) {
        _isLoadingShop = false;
        notifyListeners();
      }
    }
  }

  void setCategory(String category) {
    _selectedCategory = category;
    notifyListeners();
  }

  bool _purchaseNeedsVerifiedEmail = false;

  /// The last purchase was refused because the account's email is unverified.
  bool get purchaseNeedsVerifiedEmail => _purchaseNeedsVerifiedEmail;

  Future<bool> purchaseItem(String itemId, {int quantity = 1}) async {
    _purchaseNeedsVerifiedEmail = false;
    try {
      final ok = await _repository.purchaseItem(itemId, quantity: quantity);
      if (ok) await _reloadAfterPurchase(itemId);
      return ok;
    } catch (e) {
      _purchaseNeedsVerifiedEmail =
          e is ApiErrorException && e.details?['reason'] == 'email_unverified';
      debugPrint('Error purchasing item: $e');
      // A lost response may still have charged: show what the server holds.
      unawaited(_reloadAfterPurchase(itemId));
      return false;
    }
  }

  Future<void> _reloadAfterPurchase(String itemId) => Future.wait([
    loadWallet(),
    loadInventory(),
    if (_shopItems.any((i) => i.id == itemId && i.isLimitedStock))
      loadShopItems(),
  ]);

  ShopItemEntity? get heartRefillItem {
    for (final item in _shopItems) {
      if (item.effectType == ShopItemEntity.effectHeartRefill &&
          !item.isOutOfStock) {
        return item;
      }
    }
    return null;
  }

  /// Loads whatever the out-of-hearts sheet needs to price a refill.
  Future<void> prepareHeartRefill() async {
    await Future.wait([
      if (_shopItems.isEmpty) loadShopItems(),
      if (_wallet == null) loadWallet(),
      loadInventory(),
    ]);
  }

  /// Uses a Heart Refill on the learner's unfinished attempt, buying one
  /// first unless one is already owned (a failed earlier apply must not be
  /// charged twice).
  Future<bool> refillLessonHearts({String? lessonAttemptId}) async {
    InventoryItemEntity? owned = _ownedHeartRefill();
    if (owned == null) {
      // An earlier purchase may have gone through without this copy showing it.
      await loadInventory();
      if (_inventoryError != null) return false;
      owned = _ownedHeartRefill();
    }
    if (owned == null) {
      final refill = heartRefillItem;
      if (refill == null || gems < refill.priceGems) return false;
      if (!await purchaseItem(refill.id)) return false;
      owned = _ownedHeartRefill();
      if (owned == null) return false;
    }
    return useItem(owned.id, lessonAttemptId: lessonAttemptId);
  }

  /// Heart Refills already in the inventory: usable with no gems at all.
  int get ownedHeartRefills => _inventory
      .where(
        (entry) =>
            entry.item.effectType == ShopItemEntity.effectHeartRefill &&
            entry.quantity > 0,
      )
      .fold(0, (sum, entry) => sum + entry.quantity);

  InventoryItemEntity? _ownedHeartRefill() {
    for (final entry in _inventory) {
      if (entry.item.effectType == ShopItemEntity.effectHeartRefill &&
          entry.quantity > 0) {
        return entry;
      }
    }
    return null;
  }

  /// The cheapest Hint Pack on sale, for the out-of-hints sheet.
  ShopItemEntity? get hintPackItem {
    ShopItemEntity? cheapest;
    for (final item in _shopItems) {
      if (item.effectType == ShopItemEntity.effectHintRefill &&
          !item.isOutOfStock &&
          (cheapest == null || item.priceGems < cheapest.priceGems)) {
        cheapest = item;
      }
    }
    return cheapest;
  }

  /// Effects of the pack a refill would use: an owned one, else the one on sale.
  Map<String, dynamic> get hintPackEffects =>
      (_ownedOf(ShopItemEntity.effectHintRefill)?.item ?? hintPackItem)
          ?.effects ??
      const {};

  /// Hint Packs already in the inventory, across stacks.
  int get ownedHintPacks => _inventory
      .where(
        (entry) =>
            entry.item.effectType == ShopItemEntity.effectHintRefill &&
            entry.quantity > 0,
      )
      .fold(0, (sum, entry) => sum + entry.quantity);

  /// Adds a Hint Pack to the learner's unfinished lesson, buying one first
  /// unless one is owned. Returns the hints now left, or null on failure.
  Future<int?> refillLessonHints({String? lessonAttemptId}) async {
    InventoryItemEntity? owned = _ownedOf(ShopItemEntity.effectHintRefill);
    if (owned == null) {
      await loadInventory();
      if (_inventoryError != null) return null;
      owned = _ownedOf(ShopItemEntity.effectHintRefill);
    }
    if (owned == null) {
      final pack = hintPackItem;
      if (pack == null || gems < pack.priceGems) return null;
      if (!await purchaseItem(pack.id)) return null;
      owned = _ownedOf(ShopItemEntity.effectHintRefill);
      if (owned == null) return null;
    }
    final effects = await useItemWithEffects(
      owned.id,
      lessonAttemptId: lessonAttemptId,
    );
    final left = effects?['hints_remaining'];
    return left is num ? left.toInt() : null;
  }

  InventoryItemEntity? _ownedOf(String effectType) {
    for (final entry in _inventory) {
      if (entry.item.effectType == effectType && entry.quantity > 0) {
        return entry;
      }
    }
    return null;
  }

  // ============== Inventory Methods ==============
  Future<void> ensureInventoryLoaded() async {
    if (!_hasLoadedInventory && !_isLoadingInventory) await loadInventory();
  }

  /// False when this call applied no inventory: it failed, or a newer request
  /// or account replaced it.
  Future<bool> loadInventory({Duration? maxAge}) async {
    if (_hasLoadedInventory && _inventoryFreshness.isFresh(maxAge)) return true;
    var applied = false;
    final epoch = _epoch;
    final request = ++_inventoryRequest;
    _isLoadingInventory = true;
    _inventoryError = null;
    notifyListeners();
    try {
      final inventory = await _repository.getInventory();
      if (epoch == _epoch && request == _inventoryRequest) {
        _inventory = inventory;
        _hasLoadedInventory = true;
        _inventoryFreshness.mark();
        applied = true;
      }
    } catch (e) {
      if (epoch == _epoch && request == _inventoryRequest) {
        _inventoryError = userErrorText(e);
        _hasLoadedInventory = false;
      }
      debugPrint('Error loading inventory: $e');
    } finally {
      if (epoch == _epoch && request == _inventoryRequest) {
        _isLoadingInventory = false;
        notifyListeners();
      }
    }
    return applied;
  }

  Future<bool> useItem(String inventoryId, {String? lessonAttemptId}) async {
    final effects = await useItemWithEffects(
      inventoryId,
      lessonAttemptId: lessonAttemptId,
    );
    return effects != null;
  }

  /// Uses an inventory item and returns its applied effects payload
  /// (e.g. `{"seconds": 10}` for a Time Freeze), or null on failure.
  /// Used by the games feature's power-up tray to apply the right
  /// gameplay effect after a successful consume.
  Future<Map<String, dynamic>?> useItemWithEffects(
    String inventoryId, {
    String? gameSessionId,
    String? gameItemId,
    List<String?>? scrambleSlots,
    String? lessonAttemptId,
    bool refreshInBackground = false,
  }) async {
    // The shop card and the inventory sheet can both ask for the same copy.
    if (!_usingInventoryIds.add(inventoryId)) return null;
    final epoch = _epoch;
    var refreshing = false;
    try {
      final effects = await _repository.useItem(
        inventoryId,
        gameSessionId: gameSessionId,
        gameItemId: gameItemId,
        scrambleSlots: scrambleSlots,
        lessonAttemptId: lessonAttemptId,
      );
      if (effects != null && epoch == _epoch) {
        final refresh = loadInventory();
        if (refreshInBackground) {
          // Let the game apply the confirmed effect now. Keep the inventory
          // ID locked until its quantity has been reconciled.
          refreshing = true;
          unawaited(refresh.whenComplete(() {
            if (epoch != _epoch) return;
            _usingInventoryIds.remove(inventoryId);
            notifyListeners();
          }));
        } else {
          await refresh;
        }
      }
      return epoch == _epoch ? effects : null;
    } catch (e) {
      debugPrint('Error using item: $e');
      // The reply may be lost after the item was spent.
      if (epoch == _epoch) unawaited(loadInventory());
      return null;
    } finally {
      if (!refreshing && epoch == _epoch) _usingInventoryIds.remove(inventoryId);
    }
  }

  /// Uses a power-up in the running game, buying one first unless a copy is
  /// already owned. [held] true means the learner has paid or had one, so it
  /// must not be offered for sale again even when [effects] is null.
  Future<({bool held, Map<String, dynamic>? effects})>
  purchaseAndUseGamePowerUp(
    ShopItemEntity item, {
    String? gameSessionId,
    String? gameItemId,
    List<String?>? scrambleSlots,
  }) async {
    final type = item.effectType ?? '';
    // An earlier purchase may have gone through without this copy showing it.
    // Buying on a stale or superseded list could sell a second copy.
    if (!await loadInventory()) return (held: false, effects: null);
    var owned = _ownedOf(type);
    if (owned == null) {
      if (!await purchaseItem(item.id)) return (held: false, effects: null);
      owned = _ownedOf(type);
    }
    final effects = owned == null
        ? null
        : await useItemWithEffects(
            owned.id,
            refreshInBackground: true,
            gameSessionId: gameSessionId,
            gameItemId: gameItemId,
            scrambleSlots: scrambleSlots,
          );
    return (held: true, effects: effects);
  }

  Future<String?> equipAvatar(String shopItemId) async {
    InventoryItemEntity? inventoryItem;
    for (final entry in _inventory) {
      if (entry.item.id == shopItemId && entry.item.isAvatar) {
        inventoryItem = entry;
        break;
      }
    }
    if (inventoryItem == null) return null;
    try {
      return await _repository.equipAvatar(inventoryItem.id);
    } catch (e) {
      debugPrint('Error equipping avatar: $e');
      return null;
    }
  }

  // ============== Leaderboard Methods ==============
  Future<void> loadLeaderboard({String? league, bool select = true}) async {
    final targetLeague = league ?? _selectedLeague;
    final targetKey = targetLeague.toLowerCase();
    final epoch = _epoch;
    if (select) _selectedLeague = targetLeague;
    _loadingLeaderboardLeagues.add(targetKey);
    _leaderboardError = null;
    notifyListeners();
    try {
      final data = await _repository.getLeaderboard(targetLeague);
      if (epoch == _epoch) _leaderboards[targetKey] = data;
    } catch (e) {
      if (epoch == _epoch) _leaderboardError = userErrorText(e);
      debugPrint('Error loading leaderboard: $e');
    } finally {
      if (epoch == _epoch) {
        _loadingLeaderboardLeagues.remove(targetKey);
        notifyListeners();
      }
    }
  }

  /// Every retained league must be fresh when the learner returns to it.
  Future<void> refreshProgress() async {
    final leagues = _leaderboards.keys.toList();
    await Future.wait([
      loadWallet(),
      loadInventory(),
      loadLeagueStatus(),
      for (final league in leagues)
        loadLeaderboard(league: league, select: false),
    ]);
  }

  static const _leaguePrefKey = 'lexilingo.last_known_league';

  Future<void> loadLeagueStatus() async {
    final epoch = _epoch;
    _isLoadingLeagueStatus = true;
    _leagueStatusError = null;
    notifyListeners();
    try {
      final status = await _repository.getLeagueStatus();
      if (epoch != _epoch) return;
      _leagueStatus = status;
      await _detectLeagueChange(status.league, epoch);
    } catch (e) {
      if (epoch == _epoch) _leagueStatusError = userErrorText(e);
      debugPrint('Error loading league status: $e');
    } finally {
      if (epoch == _epoch) {
        _isLoadingLeagueStatus = false;
        notifyListeners();
      }
    }
  }

  Future<void> _detectLeagueChange(String currentLeague, int epoch) async {
    final prefs = await SharedPreferences.getInstance();
    // Per learner: a shared key is what let one account's league show up as a
    // "league changed" banner on the next, and clearing it on sign-out raced a
    // quick sign-in. A learner's own value is theirs to keep.
    final key = await UserScopeService.scopedKey(_leaguePrefKey);
    if (epoch != _epoch) return;
    final previous = prefs.getString(key);
    if (previous != null && previous != currentLeague) {
      _leagueChangedFrom = previous;
      _leagueChangedTo = currentLeague;
    }
    await prefs.setString(key, currentLeague);
  }

  void setLeague(String league) {
    if (_selectedLeague != league) {
      _selectedLeague = league;
      loadLeaderboard(league: league);
    }
  }

  // ============== Combined Methods ==============
  Future<void> loadAllGamificationData() async {
    await Future.wait([
      loadWallet(),
      loadShopItems(),
      loadInventory(),
      loadLeaderboard(),
      loadLeagueStatus(),
    ]);
  }
}
