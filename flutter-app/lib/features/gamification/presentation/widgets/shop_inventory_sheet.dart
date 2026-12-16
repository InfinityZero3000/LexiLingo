import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/shop_item_icon.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/inventory_item.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/shop_item.dart';
import 'package:lexilingo_app/features/gamification/presentation/providers/gamification_provider.dart';
import 'package:lexilingo_app/features/games/domain/game_powerups.dart';
import 'package:provider/provider.dart';

String shopItemDescription(ShopItemEntity item) => switch (item.effectType) {
  ShopItemEntity.effectSkipToken => 'shop.skipTokenDescription'.tr(),
  ShopItemEntity.effectLuckyClover => 'shop.luckyCloverDescription'.tr(
    namedArgs: {'chance': '${_cloverChancePercent(item)}'},
  ),
  ShopItemEntity.effectPairSwap => 'shop.pairSwapDescription'.tr(),
  ShopItemEntity.effectScoreMultiplier =>
    'shop.scoreMultiplierDescription'.tr(),
  _ => item.description,
};

int _cloverChancePercent(ShopItemEntity item) {
  final chance = double.tryParse('${item.effects['chance']}');
  return ((chance?.isFinite == true ? chance! : 0.3).clamp(0, 1) * 100).round();
}

String? shopItemUsage(ShopItemEntity item) {
  final games = gamesUsingPowerUp(
    item.effectType,
  ).map((game) => game.displayName).join(', ');
  if (games.isNotEmpty) {
    return 'shop.usedInGames'.tr(namedArgs: {'games': games});
  }
  return switch (item.effectType) {
    ShopItemEntity.effectHintRefill ||
    ShopItemEntity.effectHeartRefill => 'shop.useInLesson'.tr(),
    ShopItemEntity.effectAvatar => 'shop.useInProfile'.tr(),
    ShopItemEntity.effectDoubleXP => 'shop.useEverywhere'.tr(),
    ShopItemEntity.effectStreakFreeze => 'shop.useForStreak'.tr(),
    _ => null,
  };
}

class ShopInventorySheet extends StatefulWidget {
  const ShopInventorySheet({super.key});

  @override
  State<ShopInventorySheet> createState() => _ShopInventorySheetState();
}

class _ShopInventorySheetState extends State<ShopInventorySheet> {
  String? _usingId;
  bool? _usedSuccessfully;

  Future<void> _use(InventoryItemEntity entry) async {
    if (_usingId != null) return;
    setState(() {
      _usingId = entry.id;
      _usedSuccessfully = null;
    });
    final used = await context.read<GamificationProvider>().useItem(entry.id);
    if (!mounted) return;
    setState(() {
      _usingId = null;
      _usedSuccessfully = used;
    });
  }

  @override
  Widget build(BuildContext context) {
    final provider = context.watch<GamificationProvider>();
    final activeBoosts = provider.activeBoosts;
    final items = provider.inventory
        .where((entry) => entry.quantity > 0 || activeBoosts.contains(entry))
        .toList();
    return SafeArea(
      child: FractionallySizedBox(
        heightFactor: 0.72,
        widthFactor: 1,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Padding(
              padding: const EdgeInsets.all(AppSpacing.lg),
              child: Text(
                'shop.inventoryTitle'.tr(),
                style: Theme.of(context).textTheme.titleLarge,
              ),
            ),
            if (_usedSuccessfully case final bool used)
              Padding(
                padding: const EdgeInsets.symmetric(horizontal: AppSpacing.lg),
                child: Semantics(
                  liveRegion: true,
                  child: Text(
                    used
                        ? 'shop.inventoryUsed'.tr()
                        : 'games.powerUpFailed'.tr(),
                  ),
                ),
              ),
            if (provider.isLoadingInventory) const LinearProgressIndicator(),
            if (provider.inventoryError != null && items.isEmpty)
              TextButton(
                onPressed: provider.loadInventory,
                child: Text('games.retryPowerUps'.tr()),
              )
            else if (items.isEmpty && !provider.isLoadingInventory)
              Padding(
                padding: const EdgeInsets.all(AppSpacing.lg),
                child: Text('shop.inventoryEmpty'.tr()),
              ),
            Expanded(
              child: ListView.separated(
                itemCount: items.length,
                separatorBuilder: (_, _) => const Divider(height: 1),
                itemBuilder: (context, index) {
                  final entry = items[index];
                  final item = entry.item;
                  final active = activeBoosts.contains(entry);
                  final usableInInventory = const {
                    ShopItemEntity.effectDoubleXP,
                    ShopItemEntity.effectStreakFreeze,
                    ShopItemEntity.effectHintRefill,
                    ShopItemEntity.effectHeartRefill,
                  }.contains(item.effectType);
                  final usage = shopItemUsage(item);
                  return ListTile(
                    leading: item.isAvatar
                        ? null
                        : ShopItemIcon(
                            item: item,
                            size: 40,
                            fallback: const Icon(Icons.card_giftcard),
                          ),
                    title: Text(item.name),
                    subtitle: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          [
                            '×${entry.quantity}',
                            if (active) 'shop.inventoryUsed'.tr(),
                            if (usage != null) usage,
                          ].join(' · '),
                        ),
                        if (usableInInventory && !active && entry.quantity > 0)
                          TextButton(
                            onPressed: _usingId == null
                                ? () => _use(entry)
                                : null,
                            child: Text('shop.activateInventoryItem'.tr()),
                          ),
                      ],
                    ),
                  );
                },
              ),
            ),
          ],
        ),
      ),
    );
  }
}
