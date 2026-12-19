import 'dart:async';

import 'package:lexilingo_app/features/gamification/presentation/widgets/item_activation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/game_powerup_tray.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/game_progress_bar.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/inventory_item.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/leaderboard_entry.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/shop_item.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/starter_reward.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/wallet.dart';
import 'package:lexilingo_app/features/gamification/domain/repositories/gamification_repository.dart';
import 'package:lexilingo_app/features/gamification/presentation/providers/gamification_provider.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/shop_item_card.dart';
import 'package:provider/provider.dart';

class _FakeRepository implements GamificationRepository {
  _FakeRepository({
    List<InventoryItemEntity> items = const [],
    this.shopItems = const [],
    this.useItemEffects,
  }) : _items = List<InventoryItemEntity>.of(items);

  final List<InventoryItemEntity> _items;
  final List<ShopItemEntity> shopItems;
  final Map<String, dynamic>? useItemEffects;
  String? lastUsedInventoryId;
  List<String?>? lastScrambleSlots;
  String? lastPurchasedItemId;
  bool failInventoryAfterPurchase = false;
  Completer<void>? consumption;
  Completer<void>? refresh;
  int useCalls = 0;

  @override
  Future<List<InventoryItemEntity>> getInventory() async {
    if (refresh != null) await refresh!.future;
    if (failInventoryAfterPurchase && lastPurchasedItemId != null) {
      throw Exception('offline');
    }
    return List<InventoryItemEntity>.unmodifiable(_items);
  }

  @override
  Future<Map<String, dynamic>?> useItem(
    String inventoryId, {
    String? gameSessionId,
    String? gameItemId,
    List<String?>? scrambleSlots,
    String? lessonAttemptId,
  }) async {
    useCalls++;
    lastUsedInventoryId = inventoryId;
    if (consumption != null) await consumption!.future;
    lastScrambleSlots = scrambleSlots;
    return useItemEffects;
  }

  @override
  Future<WalletEntity> getWallet() async =>
      const WalletEntity(id: 'w1', userId: 'u1', gems: 100);

  @override
  Future<List<WalletTransactionEntity>> getTransactions({
    int limit = 50,
    int offset = 0,
  }) async => [];

  @override
  Future<StarterRewardEntity?> getPendingStarterReward() async => null;

  @override
  Future<bool> acknowledgeStarterReward() async => false;

  @override
  Future<List<ShopItemEntity>> getShopItems() async => shopItems;

  @override
  Future<bool> purchaseItem(String itemId, {int quantity = 1}) async {
    lastPurchasedItemId = itemId;
    final match = shopItems.where((s) => s.id == itemId).firstOrNull;
    if (match != null) {
      _items.add(
        _powerUpItem(
          id: 'purchased_${match.id}',
          itemType: match.effectType ?? ShopItemEntity.effectTimeFreeze,
          quantity: quantity,
        ),
      );
    }
    return true;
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

InventoryItemEntity _powerUpItem({
  required String id,
  required String itemType,
  required int quantity,
}) => InventoryItemEntity.fromJson({
  'id': id,
  'item': {
    'id': 'item_$id',
    'name': 'Test Power-Up',
    'description': 'desc',
    'category': 'power_ups',
    'price_gems': 10,
    'icon_url': '',
    'effect_type': itemType,
    'effects': {'seconds': 10},
    'is_available': true,
  },
  'quantity': quantity,
  'is_active': false,
  'purchased_at': DateTime.now().toIso8601String(),
});

Widget _wrap(GamificationProvider provider, GamePowerUpTray child) =>
    ChangeNotifierProvider<GamificationProvider>.value(
      value: provider,
      child: MaterialApp(home: child.feedback.wrap(Scaffold(body: child))),
    );

void main() {
  const freeze = ShopItemEntity(
    id: 'shop_tf',
    name: 'Time Freeze',
    description: '',
    category: ShopItemEntity.categoryPowerUps,
    priceGems: 10,
    iconUrl: '',
    effectType: ShopItemEntity.effectTimeFreeze,
  );

  testWidgets(
    'confirmed use plays while inventory is pending, without a spinner or repeat charge',
    (tester) async {
      final repo = _FakeRepository(
        items: [
          _powerUpItem(
            id: 'a',
            itemType: ShopItemEntity.effectTimeFreeze,
            quantity: 2,
          ),
        ],
        useItemEffects: const {'seconds': 10},
      );
      final provider = GamificationProvider(repository: repo);
      await provider.loadInventory();
      final fx = PowerUpEffects();
      await tester.pumpWidget(
        _wrap(
          provider,
          GamePowerUpTray(
            feedback: fx,
            availableTypes: const [ShopItemEntity.effectTimeFreeze],
            onUse: (_, _) => true,
          ),
        ),
      );
      await tester.pump();
      repo.consumption = Completer<void>();
      repo.refresh = Completer<void>();
      final button = find.byKey(const ValueKey('owned_a'));
      await tester.tap(button);
      await tester.pump();
      expect(
        find.descendant(
          of: button,
          matching: find.byType(CircularProgressIndicator),
        ),
        findsNothing,
      );
      expect(find.byType(ItemActivation), findsNothing);
      repo.consumption!.complete();
      await tester.pump();
      await tester.pump();
      expect(find.byType(ItemActivation), findsOneWidget);
      expect(provider.isLoadingInventory, isTrue);
      expect(provider.isUsingInventory('a'), isTrue);
      expect(await provider.useItemWithEffects('a'), isNull);
      expect(repo.useCalls, 1);
      repo.refresh!.complete();
      await tester.pump();
      expect(provider.isUsingInventory('a'), isFalse);
      await tester.pump(const Duration(seconds: 2));
      expect(find.byType(ItemActivation), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'a confirmed skip triggers one full-screen Skip Token activation',
    (tester) async {
      const type = ShopItemEntity.effectSkipToken;
      final repo = _FakeRepository(
        items: [_powerUpItem(id: 'skip', itemType: type, quantity: 1)],
        useItemEffects: const {
          'item_type': type,
          'skip_result': {
            'resolved': true,
            'correct': false,
            'reveal': {'word': 'cat'},
          },
        },
      );
      final provider = GamificationProvider(repository: repo);
      await provider.loadInventory();
      final fx = PowerUpEffects();
      var applies = 0;
      await tester.pumpWidget(
        _wrap(
          provider,
          GamePowerUpTray(
            feedback: fx,
            availableTypes: const [type],
            onUse: (itemType, _) {
              expect(itemType, type);
              applies++;
              return true;
            },
          ),
        ),
      );
      await tester.pump();
      await tester.tap(find.byKey(const ValueKey('owned_skip')));
      await tester.pump();
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 400));
      final burst = find.byType(ItemActivation);
      expect(tester.widget<ItemActivation>(burst).type, type);
      expect(tester.getSize(burst), tester.getSize(find.byType(Scaffold)));
      expect(fx.pausesCountdown, isTrue);
      await tester.pump(const Duration(milliseconds: 1250));
      expect(burst, findsNothing);
      expect(fx.pausesCountdown, isFalse);
      expect(applies, 1);
      expect(repo.useCalls, 1);
      expect(tester.takeException(), isNull);
    },
  );

  test('quick-buy uses an owned copy instead of selling another', () async {
    final repo = _FakeRepository(
      items: [
        _powerUpItem(
          id: 'had',
          itemType: ShopItemEntity.effectTimeFreeze,
          quantity: 1,
        ),
      ],
      shopItems: const [freeze],
      useItemEffects: const {'seconds': 10},
    );
    final result = await GamificationProvider(
      repository: repo,
    ).purchaseAndUseGamePowerUp(freeze);

    expect(repo.lastPurchasedItemId, isNull);
    expect(repo.lastUsedInventoryId, 'had');
    expect(result.effects, isNotNull);
  });

  test(
    'a paid copy that cannot be listed is not offered for sale again',
    () async {
      final repo = _FakeRepository(shopItems: const [freeze])
        ..failInventoryAfterPurchase = true;
      final result = await GamificationProvider(
        repository: repo,
      ).purchaseAndUseGamePowerUp(freeze);

      expect(repo.lastPurchasedItemId, 'shop_tf');
      expect(result.held, isTrue);
      expect(result.effects, isNull);
    },
  );

  test(
    'quick-buy sells nothing when a newer refresh replaced its own',
    () async {
      final repo = _FakeRepository(shopItems: const [freeze]);
      final provider = GamificationProvider(repository: repo);
      final buy = provider.purchaseAndUseGamePowerUp(freeze);
      final background = provider.loadInventory();

      expect((await buy).held, isFalse);
      await background;
      expect(repo.lastPurchasedItemId, isNull);
    },
  );

  testWidgets(
    'keeps available power-up slots visible for quick-buy even when none are owned',
    (tester) async {
      final repo = _FakeRepository(
        shopItems: [
          ShopItemEntity.fromJson({
            'id': 'shop_tf',
            'name': 'Time Freeze',
            'description': 'Pause timer',
            'category': 'power_ups',
            'price_gems': 10,
            'effect_type': ShopItemEntity.effectTimeFreeze,
          }),
        ],
        useItemEffects: {'seconds': 10, 'item_type': 'time_freeze'},
      );
      final provider = GamificationProvider(repository: repo);
      await provider.loadInventory();
      await provider.loadShopItems();
      await provider.loadWallet();

      String? activatedType;
      await tester.pumpWidget(
        _wrap(
          provider,
          GamePowerUpTray(
            feedback: PowerUpEffects(),
            availableTypes: const [ShopItemEntity.effectTimeFreeze],
            scrambleSlots: const ['C', null, null],
            onUse: (type, _) {
              activatedType = type;
              return true;
            },
          ),
        ),
      );
      await tester.pump();

      // Unowned slot displays catalog price badge and item label
      expect(find.text('10'), findsOneWidget);
      expect(find.text('Time Freeze'), findsOneWidget);

      // Tapping opens quick-buy bottom sheet and allows Buy & Use Now
      await tester.tap(find.text('Time Freeze'));
      await tester.pumpAndSettle();

      await tester.tap(find.byIcon(Icons.flash_on_rounded));
      await tester.pumpAndSettle();

      expect(repo.lastPurchasedItemId, 'shop_tf');
      expect(repo.lastUsedInventoryId, 'purchased_shop_tf');
      expect(repo.lastScrambleSlots, isNull);
      expect(activatedType, ShopItemEntity.effectTimeFreeze);
    },
  );

  testWidgets('quick-buy forwards the board with gaps for Reveal', (
    tester,
  ) async {
    const reveal = ShopItemEntity(
      id: 'shop_reveal',
      name: 'Reveal',
      description: 'Reveal next letter',
      category: ShopItemEntity.categoryPowerUps,
      priceGems: 10,
      iconUrl: '',
      effectType: ShopItemEntity.effectRevealHint,
    );
    final repo = _FakeRepository(
      shopItems: const [reveal],
      useItemEffects: const {
        'reveal': {'position': 1, 'letter': 'A'},
      },
    );
    final provider = GamificationProvider(repository: repo);
    await provider.loadInventory();
    await provider.loadShopItems();
    await provider.loadWallet();
    const slots = ['W', null, 'T', null, null];
    await tester.pumpWidget(
      _wrap(
        provider,
        GamePowerUpTray(
          feedback: PowerUpEffects(),
          availableTypes: const [ShopItemEntity.effectRevealHint],
          gameSessionId: 'ws-1',
          gameItemId: 'water',
          scrambleSlots: slots,
          onUse: (_, _) => true,
        ),
      ),
    );
    await tester.pump();
    await tester.tap(find.byKey(const ValueKey('slot_reveal_hint')));
    await tester.pumpAndSettle();
    await tester.tap(find.byIcon(Icons.flash_on_rounded));
    await tester.pumpAndSettle();
    expect(repo.lastUsedInventoryId, 'purchased_shop_reveal');
    expect(repo.lastScrambleSlots, slots);
  });

  testWidgets('shows the owned quantity badge for an available power-up', (
    tester,
  ) async {
    final provider = GamificationProvider(
      repository: _FakeRepository(
        items: [
          _powerUpItem(
            id: 'a',
            itemType: ShopItemEntity.effectTimeFreeze,
            quantity: 3,
          ),
        ],
      ),
    );
    await provider.loadInventory();

    await tester.pumpWidget(
      _wrap(
        provider,
        GamePowerUpTray(
          feedback: PowerUpEffects(),
          availableTypes: const [ShopItemEntity.effectTimeFreeze],
          onUse: (_, __) => true,
        ),
      ),
    );
    await tester.pump();

    expect(find.text('3'), findsOneWidget);
  });

  testWidgets('omits power-up types that are owned but not in availableTypes', (
    tester,
  ) async {
    final provider = GamificationProvider(
      repository: _FakeRepository(
        items: [
          _powerUpItem(
            id: 'a',
            itemType: ShopItemEntity.effectSkipToken,
            quantity: 1,
          ),
        ],
      ),
    );
    await provider.loadInventory();

    await tester.pumpWidget(
      _wrap(
        provider,
        GamePowerUpTray(
          feedback: PowerUpEffects(),
          availableTypes: const [ShopItemEntity.effectTimeFreeze],
          onUse: (_, __) => true,
        ),
      ),
    );
    await tester.pump();

    expect(find.text('1'), findsNothing);
  });

  testWidgets('tapping an owned power-up calls onUse with effects payload', (
    tester,
  ) async {
    final repository = _FakeRepository(
      items: [
        _powerUpItem(
          id: 'a',
          itemType: ShopItemEntity.effectTimeFreeze,
          quantity: 1,
        ),
      ],
      useItemEffects: {'seconds': 10, 'item_type': 'time_freeze'},
    );
    final provider = GamificationProvider(repository: repository);
    await provider.loadInventory();

    String? usedType;
    Map<String, dynamic>? usedEffects;

    await tester.pumpWidget(
      _wrap(
        provider,
        GamePowerUpTray(
          feedback: PowerUpEffects(),
          availableTypes: const [ShopItemEntity.effectTimeFreeze],
          onUse: (type, effects) {
            usedType = type;
            usedEffects = effects;
            return true;
          },
        ),
      ),
    );
    await tester.pump();

    await tester.tap(find.byTooltip('Test Power-Up'));
    await tester.pumpAndSettle();

    expect(repository.lastUsedInventoryId, 'a');
    expect(usedType, ShopItemEntity.effectTimeFreeze);
    expect(usedEffects?['seconds'], 10);
    await tester.pump(const Duration(seconds: 2));
  });

  testWidgets('using a power-up plays a burst that then clears itself', (
    tester,
  ) async {
    final repository = _FakeRepository(
      items: [
        _powerUpItem(
          id: 'a',
          itemType: ShopItemEntity.effectExtraTime,
          quantity: 1,
        ),
      ],
      useItemEffects: {'seconds': 20, 'item_type': 'extra_time'},
    );
    final provider = GamificationProvider(repository: repository);
    await provider.loadInventory();
    await tester.pumpWidget(
      _wrap(
        provider,
        GamePowerUpTray(
          feedback: PowerUpEffects(),
          availableTypes: const [ShopItemEntity.effectExtraTime],
          onUse: (_, _) => true,
        ),
      ),
    );
    await tester.pump();

    await tester.tap(find.byTooltip('Test Power-Up'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.text('games.fx.extraTime'), findsOneWidget);

    await tester.pump(const Duration(seconds: 2));
    expect(find.text('games.fx.extraTime'), findsNothing);
  });

  testWidgets(
    'reduced motion auto-dismisses a static confirmation without interaction',
    (tester) async {
      final repository = _FakeRepository(
        items: [
          _powerUpItem(
            id: 'a',
            itemType: ShopItemEntity.effectExtraTime,
            quantity: 1,
          ),
        ],
        useItemEffects: {'seconds': 20},
      );
      final provider = GamificationProvider(repository: repository);
      await provider.loadInventory();
      var used = false;
      await tester.pumpWidget(
        MediaQuery(
          data: const MediaQueryData(disableAnimations: true),
          child: _wrap(
            provider,
            GamePowerUpTray(
              feedback: PowerUpEffects(),
              availableTypes: const [ShopItemEntity.effectExtraTime],
              onUse: (_, _) => used = true,
            ),
          ),
        ),
      );
      await tester.pump();
      await tester.tap(find.byTooltip('Test Power-Up'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 300));

      expect(used, isTrue);
      expect(find.text('games.fx.extraTime'), findsOneWidget);
      await tester.pump(const Duration(seconds: 2));
      expect(find.text('games.fx.extraTime'), findsNothing);
    },
  );

  testWidgets('tapping does not invoke onUse when the repository fails', (
    tester,
  ) async {
    final provider = GamificationProvider(
      repository: _FakeRepository(
        items: [
          _powerUpItem(
            id: 'a',
            itemType: ShopItemEntity.effectTimeFreeze,
            quantity: 1,
          ),
        ],
        useItemEffects: null,
      ),
    );
    await provider.loadInventory();

    var called = false;

    await tester.pumpWidget(
      _wrap(
        provider,
        GamePowerUpTray(
          feedback: PowerUpEffects(),
          availableTypes: const [ShopItemEntity.effectTimeFreeze],
          onUse: (_, __) => called = true,
        ),
      ),
    );
    await tester.pump();

    await tester.tap(find.byTooltip('Test Power-Up'));
    await tester.pumpAndSettle();

    expect(called, isFalse);
  });

  testWidgets('disables tapping when enabled is false', (tester) async {
    final repository = _FakeRepository(
      items: [
        _powerUpItem(
          id: 'a',
          itemType: ShopItemEntity.effectTimeFreeze,
          quantity: 1,
        ),
      ],
      useItemEffects: {'seconds': 10},
    );
    final provider = GamificationProvider(repository: repository);
    await provider.loadInventory();

    await tester.pumpWidget(
      _wrap(
        provider,
        GamePowerUpTray(
          feedback: PowerUpEffects(),
          availableTypes: const [ShopItemEntity.effectTimeFreeze],
          onUse: (_, __) => true,
          enabled: false,
        ),
      ),
    );
    await tester.pump();

    await tester.tap(find.byTooltip('Test Power-Up'));
    await tester.pumpAndSettle();

    expect(repository.lastUsedInventoryId, isNull);
  });

  testWidgets('GameProgressBar renders pill-rounded ClipRRect track and fill', (
    tester,
  ) async {
    await tester.pumpWidget(
      const MaterialApp(
        home: Scaffold(body: GameProgressBar(value: 0.6, height: 10)),
      ),
    );
    await tester.pumpAndSettle();

    final clip = tester.widget<ClipRRect>(find.byType(ClipRRect));
    expect(clip.borderRadius, BorderRadius.circular(999));
  });

  testWidgets('ShopItemCard renders owned badge and Use button when owned', (
    tester,
  ) async {
    var used = false;
    final item = ShopItemEntity.fromJson({
      'id': 'xp2',
      'name': 'Double XP',
      'description': 'Earn double XP',
      'category': 'boosts',
      'price_gems': 25,
      'effect_type': ShopItemEntity.effectDoubleXP,
    });

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: SizedBox(
            width: 190,
            height: 310,
            child: ShopItemCard(
              item: item,
              userGems: 50,
              ownedQuantity: 2,
              onPurchase: () {},
              onUseOwned: () => used = true,
            ),
          ),
        ),
      ),
    );
    await tester.pump();

    expect(find.text('×2'), findsOneWidget);
    await tester.tap(find.byIcon(Icons.play_arrow_rounded));
    await tester.pump();
    expect(used, isTrue);
  });
}
