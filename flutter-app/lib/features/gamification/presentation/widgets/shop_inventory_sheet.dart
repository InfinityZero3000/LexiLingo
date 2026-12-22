import 'package:lexilingo_app/core/widgets/skeleton_loading.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/item_activation.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/widgets/app_icon_tile.dart';
import 'package:lexilingo_app/core/widgets/list_sheet.dart';
import 'package:lexilingo_app/core/widgets/network_avatar_image.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/shop_item_icon.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/inventory_item.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/shop_item.dart';
import 'package:lexilingo_app/features/gamification/presentation/providers/gamification_provider.dart';
import 'package:lexilingo_app/features/games/domain/game_powerups.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/power_up_activation.dart';
import 'package:provider/provider.dart';

int _effectInt(ShopItemEntity item, String key, int fallback) =>
    int.tryParse('${item.effects[key]}') ?? fallback;

/// A translation, or [fallback] while the key has none in this language.
String _trOr(String key, String fallback, [Map<String, String>? args]) {
  final text = key.tr(namedArgs: args);
  return text == key ? fallback : text;
}

/// The item's name in the app language. The server sends one English name per
/// item; a type with variants (pack size, hours) is rebuilt from `effects`.
String shopItemName(ShopItemEntity item) {
  final type = item.effectType;
  switch (type) {
    case ShopItemEntity.effectHintRefill:
      return _trOr('shop.itemNames.hintPack', item.name, {
        'count': '${_effectInt(item, 'quantity', 1)}',
      });
    case ShopItemEntity.effectHeartRefill:
      return _trOr('shop.itemNames.heartRefill', item.name);
    case ShopItemEntity.effectDoubleXP:
      return _trOr('shop.itemNames.xpBoost', item.name, {
        'multiplier': '${_effectInt(item, 'multiplier', 2)}',
        'hours': '${_effectInt(item, 'duration_hours', 1)}',
      });
    case ShopItemEntity.effectStreakFreeze:
      final count = _effectInt(item, 'quantity', 1);
      return count > 1
          ? _trOr('shop.itemNames.streakFreezePack', item.name, {
              'count': '$count',
            })
          : _trOr('shop.itemNames.streakFreeze', item.name);
    case null:
      return item.name;
    default:
      return powerUpDisplayName(
        type,
        fallbackName: item.name,
        effects: item.effects,
      );
  }
}

String shopItemDescription(ShopItemEntity item) => switch (item.effectType) {
  ShopItemEntity.effectHintRefill => _trOr(
    'shop.itemDescriptions.hintPack',
    item.description,
    {'count': '${_effectInt(item, 'quantity', 1)}'},
  ),
  ShopItemEntity.effectHeartRefill => _trOr(
    'shop.itemDescriptions.heartRefill',
    item.description,
    {'hearts': '${_effectInt(item, 'hearts', 3)}'},
  ),
  ShopItemEntity.effectDoubleXP =>
    _trOr('shop.itemDescriptions.xpBoost', item.description, {
      'multiplier': '${_effectInt(item, 'multiplier', 2)}',
      'hours': '${_effectInt(item, 'duration_hours', 1)}',
    }),
  ShopItemEntity.effectStreakFreeze => _trOr(
    'shop.itemDescriptions.streakFreeze',
    item.description,
    {'count': '${_effectInt(item, 'quantity', 1)}'},
  ),
  ShopItemEntity.effectSkipToken => 'shop.skipTokenDescription'.tr(),
  ShopItemEntity.effectLuckyClover => 'shop.luckyCloverDescription'.tr(
    namedArgs: {'chance': '${_cloverChancePercent(item)}'},
  ),
  ShopItemEntity.effectPairSwap => 'shop.pairSwapDescription'.tr(),
  ShopItemEntity.effectScoreMultiplier when item.effects['multiplier'] != 3 =>
    'shop.scoreMultiplierDescription'.tr(),
  final type? => powerUpShortDescription(
    type,
    fallbackDescription: item.description,
    effects: item.effects,
  ),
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
    ShopItemEntity.effectDoubleXP => 'shop.useEverywhere'.tr(
      namedArgs: {'multiplier': '${item.effects['multiplier'] ?? 2}'},
    ),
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
  int _attempt = 0;
  String? _resultId;
  bool _equipped = false;

  Future<void> _equip(InventoryItemEntity entry) async {
    if (_usingId != null) return;
    ItemActivation.warm(context, [entry.item.effectType]);
    setState(() => _usingId = entry.id);
    final auth = context.read<AuthProvider>();
    final url = await context.read<GamificationProvider>().equipAvatar(
      entry.item.id,
    );
    if (url != null) await auth.refreshCurrentUser();
    if (!mounted) return;
    setState(() {
      _resultId = '${entry.id}:${++_attempt}';
      _usingId = null;
      _equipped = true;
      _usedSuccessfully = url != null;
    });
  }

  Future<void> _use(InventoryItemEntity entry) async {
    if (_usingId != null) return;
    setState(() => _usingId = entry.id);
    final used = await context.read<GamificationProvider>().useItem(entry.id);
    if (!mounted) return;
    if (used) {
      ItemActivation.show(context, entry.item.effectType, entry.item.effects);
    }
    setState(() {
      _resultId = '${entry.id}:${++_attempt}';
      _usingId = null;
      _equipped = false;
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
    return Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        if (_usedSuccessfully case final bool used)
          FxNudge(
            eventId: used ? null : _resultId,
            animateInitial: true,
            child: FxPop(
              eventId: used ? _resultId : null,
              animateInitial: true,
              child: Semantics(
                liveRegion: true,
                child: Text(
                  !used
                      ? (_equipped
                                ? 'shop.avatarEquipFailed'
                                : 'games.powerUpFailed')
                            .tr()
                      : _equipped
                      ? 'shop.avatarEquipped'.tr()
                      : 'shop.inventoryUsed'.tr(),
                  style: TextStyle(
                    color: used
                        ? context.status.success
                        : Theme.of(context).colorScheme.error,
                  ),
                ),
              ),
            ),
          ),
        Flexible(
          child: ListSheet(
            title: 'shop.inventoryTitle'.tr(),
            children: [
              if (provider.isLoadingInventory && items.isEmpty)
                for (var i = 0; i < 3; i++)
                  const SkeletonPanel(
                    padding: EdgeInsets.all(AppSpacing.md),
                    child: SkeletonRow(trailing: 32),
                  ),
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
                _row(
                  context,
                  entry,
                  active: activeBoosts.contains(entry),
                  xpBoostRunning: activeBoosts.any(
                    (b) => b.item.effectType == ShopItemEntity.effectDoubleXP,
                  ),
                ),
            ],
          ),
        ),
      ],
    );
  }

  Widget _row(
    BuildContext context,
    InventoryItemEntity entry, {
    required bool active,
    required bool xpBoostRunning,
  }) {
    final theme = Theme.of(context);
    final item = entry.item;
    const fallback = AppIconTile(
      icon: Icons.card_giftcard,
      color: AppColors.purple,
      size: 44,
    );
    // Hint Packs and Heart Refills are spent from inside the lesson they help;
    // from here they would land on whichever lesson was left unfinished.
    final usable = const {
      ShopItemEntity.effectDoubleXP,
      ShopItemEntity.effectStreakFreeze,
    }.contains(item.effectType);
    final inGames =
        gamesUsingPowerUp(item.effectType).isNotEmpty && entry.quantity > 0;
    final equipped =
        item.isAvatar &&
        item.avatarUrl != null &&
        item.avatarUrl ==
            context.watch<AuthProvider?>()?.currentUser?.avatarUrl;
    // Only the highest multiplier applies, so a second boost would be wasted.
    final blocked =
        item.effectType == ShopItemEntity.effectDoubleXP && xpBoostRunning;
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
      title: shopItemName(item),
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
      footer: inGames
          ? OutlinedButton(
              style: OutlinedButton.styleFrom(
                minimumSize: const Size.fromHeight(kMinTapTarget),
              ),
              onPressed: () => Navigator.of(context)
                ..pop()
                ..pushNamed('/games'),
              child: Text('shop.openGames'.tr()),
            )
          : (usable && !active && entry.quantity > 0) || item.isAvatar
          ? FilledButton.tonal(
              style: FilledButton.styleFrom(
                minimumSize: const Size.fromHeight(kMinTapTarget),
              ),
              onPressed: _usingId != null || blocked || equipped
                  ? null
                  : () => item.isAvatar ? _equip(entry) : _use(entry),
              child: Text(
                equipped
                    ? 'shop.equipped'.tr()
                    : item.isAvatar
                    ? 'shop.equipNow'.tr()
                    : blocked
                    ? 'shop.boostAlreadyActive'.tr()
                    : 'shop.activateInventoryItem'.tr(),
              ),
            )
          : null,
    );
  }
}
