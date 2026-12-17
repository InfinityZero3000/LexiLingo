import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/widgets/app_icon_tile.dart';
import 'package:lexilingo_app/core/widgets/list_sheet.dart';
import 'package:lexilingo_app/core/widgets/network_avatar_image.dart';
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
    ShopItemEntity.effectBundle => 'shop.useBundle'.tr(),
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
    return ListSheet(
      title: 'shop.inventoryTitle'.tr(),
      children: [
        if (_usedSuccessfully case final bool used)
          Semantics(
            liveRegion: true,
            child: Text(
              used ? 'shop.inventoryUsed'.tr() : 'games.powerUpFailed'.tr(),
              style: TextStyle(
                color: used
                    ? context.status.success
                    : Theme.of(context).colorScheme.error,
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
            padding: const EdgeInsets.symmetric(vertical: AppSpacing.xl),
            child: Text(
              'shop.inventoryEmpty'.tr(),
              textAlign: TextAlign.center,
            ),
          ),
        for (final entry in items)
          _row(context, entry, active: activeBoosts.contains(entry)),
      ],
    );
  }

  Widget _row(
    BuildContext context,
    InventoryItemEntity entry, {
    required bool active,
  }) {
    final theme = Theme.of(context);
    final item = entry.item;
    const fallback = AppIconTile(
      icon: Icons.card_giftcard,
      color: AppColors.purple,
      size: 44,
    );
    final usable = const {
      ShopItemEntity.effectDoubleXP,
      ShopItemEntity.effectStreakFreeze,
      ShopItemEntity.effectHintRefill,
      ShopItemEntity.effectHeartRefill,
    }.contains(item.effectType);
    return SheetTile(
      key: ValueKey(entry.id),
      leading: item.isAvatar
          ? ClipOval(
              child: NetworkAvatarImage(
                imageUrl: item.avatarUrl,
                width: 48,
                height: 48,
                cacheSize: 48,
                fallback: fallback,
              ),
            )
          : ShopItemIcon(item: item, size: 48, fallback: fallback),
      title: item.name,
      subtitle: shopItemUsage(item),
      trailing: Column(
        crossAxisAlignment: CrossAxisAlignment.end,
        children: [
          Text(
            '×${entry.quantity}',
            style: theme.textTheme.titleMedium?.copyWith(
              fontWeight: FontWeight.w800,
              color: theme.colorScheme.primary,
            ),
          ),
          if (active)
            Text(
              'shop.inventoryUsed'.tr(),
              style: theme.textTheme.labelSmall?.copyWith(
                color: context.status.success,
              ),
            ),
        ],
      ),
      footer: usable && !active && entry.quantity > 0
          ? FilledButton.tonal(
              style: FilledButton.styleFrom(
                minimumSize: const Size.fromHeight(kMinTapTarget),
              ),
              onPressed: _usingId == null ? () => _use(entry) : null,
              child: Text('shop.activateInventoryItem'.tr()),
            )
          : null,
    );
  }
}
