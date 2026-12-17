import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';
import 'package:lexilingo_app/core/widgets/game_icon.dart';
import 'package:lexilingo_app/core/widgets/network_avatar_image.dart';
import 'package:lexilingo_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:lexilingo_app/features/games/domain/game_powerups.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/game_progress_bar.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/power_up_activation.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/inventory_item.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/shop_item.dart';
import 'package:lexilingo_app/features/gamification/presentation/providers/gamification_provider.dart';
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
    if (used) {
      AppNotifier.success('shop.inventoryUsed'.tr());
    }
  }

  Future<void> _equipAvatar(InventoryItemEntity entry) async {
    if (_usingId != null) return;
    setState(() {
      _usingId = entry.id;
      _usedSuccessfully = null;
    });
    final provider = context.read<GamificationProvider>();
    final auth = context.read<AuthProvider?>();
    final avatarUrl = await provider.equipAvatar(entry.item.id);
    if (!mounted) return;
    if (avatarUrl != null) {
      await auth?.refreshCurrentUser();
      if (!mounted) return;
      setState(() {
        _usingId = null;
        _usedSuccessfully = true;
      });
      AppNotifier.success('shop.avatarEquipped'.tr());
    } else {
      setState(() {
        _usingId = null;
        _usedSuccessfully = false;
      });
      AppNotifier.error('shop.avatarEquipFailed'.tr());
    }
  }

  void _openGames() {
    Navigator.of(context).pop();
    Navigator.of(context).pushNamed('/games');
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;
    final provider = context.watch<GamificationProvider>();
    final currentAvatarUrl = context.watch<AuthProvider?>()?.currentUser?.avatarUrl;
    final activeBoosts = provider.activeBoosts;
    final items = provider.inventory
        .where(
          (entry) =>
              entry.quantity > 0 ||
              entry.item.isAvatar ||
              activeBoosts.contains(entry),
        )
        .toList();

    return SafeArea(
      child: FractionallySizedBox(
        heightFactor: 0.76,
        widthFactor: 1,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(
                AppSpacing.lg,
                AppSpacing.lg,
                AppSpacing.lg,
                AppSpacing.sm,
              ),
              child: Row(
                children: [
                  Icon(
                    Icons.inventory_2_rounded,
                    color: AppColorRoles.primary(isDark),
                  ),
                  const SizedBox(width: AppSpacing.sm),
                  Expanded(
                    child: Text(
                      'shop.inventoryTitle'.tr(),
                      style: theme.textTheme.titleLarge?.copyWith(
                        fontWeight: FontWeight.w800,
                      ),
                    ),
                  ),
                  IconButton(
                    onPressed: () => Navigator.of(context).pop(),
                    icon: const Icon(Icons.close_rounded),
                  ),
                ],
              ),
            ),
            if (_usedSuccessfully case final bool used)
              Padding(
                padding: const EdgeInsets.symmetric(
                  horizontal: AppSpacing.lg,
                  vertical: AppSpacing.xs,
                ),
                child: Semantics(
                  liveRegion: true,
                  child: Text(
                    used
                        ? 'shop.inventoryUsed'.tr()
                        : 'games.powerUpFailed'.tr(),
                    style: theme.textTheme.bodySmall?.copyWith(
                      fontWeight: FontWeight.w700,
                      color: used
                          ? AppColors.greenSuccess
                          : AppColors.errorBright,
                    ),
                  ),
                ),
              ),
            if (provider.isLoadingInventory)
              const GameProgressBar(
                value: 0.4,
                height: 6,
                padding: EdgeInsets.symmetric(
                  horizontal: AppSpacing.lg,
                  vertical: AppSpacing.xs,
                ),
              ),
            if (provider.inventoryError != null && items.isEmpty)
              Padding(
                padding: const EdgeInsets.symmetric(horizontal: AppSpacing.lg),
                child: TextButton.icon(
                  onPressed: provider.loadInventory,
                  icon: const Icon(Icons.refresh_rounded),
                  label: Text('games.retryPowerUps'.tr()),
                ),
              )
            else if (items.isEmpty && !provider.isLoadingInventory)
              Expanded(
                child: Center(
                  child: Padding(
                    padding: const EdgeInsets.all(AppSpacing.xl),
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Icon(
                          Icons.inventory_2_outlined,
                          size: 56,
                          color: theme.colorScheme.outline,
                        ),
                        const SizedBox(height: AppSpacing.md),
                        Text(
                          'shop.inventoryEmpty'.tr(),
                          style: theme.textTheme.bodyLarge?.copyWith(
                            color: theme.colorScheme.onSurfaceVariant,
                          ),
                          textAlign: TextAlign.center,
                        ),
                      ],
                    ),
                  ),
                ),
              )
            else
              Expanded(
                child: ListView.separated(
                  padding: const EdgeInsets.all(AppSpacing.lg),
                  itemCount: items.length,
                  separatorBuilder: (_, __) =>
                      const SizedBox(height: AppSpacing.sm),
                  itemBuilder: (context, index) {
                    final entry = items[index];
                    final item = entry.item;
                    final active = activeBoosts.contains(entry);
                    final isGamePowerUp =
                        gamesUsingPowerUp(item.effectType).isNotEmpty;
                    final usableInInventory = const {
                      ShopItemEntity.effectDoubleXP,
                      ShopItemEntity.effectStreakFreeze,
                      ShopItemEntity.effectHintRefill,
                      ShopItemEntity.effectHeartRefill,
                    }.contains(item.effectType);
                    final isEquippedAvatar =
                        item.isAvatar &&
                        currentAvatarUrl != null &&
                        currentAvatarUrl == item.avatarUrl;
                    final usage = shopItemUsage(item);
                    final accent = isGamePowerUp
                        ? powerUpAccentColor(
                            item.effectType ?? '',
                            isDark: isDark,
                          )
                        : AppColorRoles.primary(isDark);
                    final gameIcon = gamePowerUpIcons[item.effectType];

                    return Container(
                      padding: const EdgeInsets.all(AppSpacing.md),
                      decoration: BoxDecoration(
                        color: isDark
                            ? theme.colorScheme.surfaceContainerLow
                            : theme.colorScheme.surface,
                        borderRadius: BorderRadius.circular(AppRadius.lg),
                        border: Border.all(
                          color: active || isEquippedAvatar
                              ? AppColors.greenSuccess.withValues(alpha: 0.6)
                              : theme.colorScheme.outlineVariant,
                        ),
                      ),
                      child: Row(
                        children: [
                          Container(
                            width: 48,
                            height: 48,
                            decoration: BoxDecoration(
                              color: accent.withValues(alpha: 0.14),
                              borderRadius: BorderRadius.circular(AppRadius.md),
                            ),
                            child: item.isAvatar && item.avatarUrl != null
                                ? ClipRRect(
                                    borderRadius: BorderRadius.circular(
                                      AppRadius.md,
                                    ),
                                    child: NetworkAvatarImage(
                                      imageUrl: item.avatarUrl,
                                      fit: BoxFit.cover,
                                    ),
                                  )
                                : Center(
                                    child: gameIcon != null
                                        ? AppGameIcon(
                                            gameIcon,
                                            size: 24,
                                            fallbackColor: accent,
                                          )
                                        : Icon(
                                            Icons.bolt_rounded,
                                            color: accent,
                                          ),
                                  ),
                          ),
                          const SizedBox(width: AppSpacing.md),
                          Expanded(
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Row(
                                  children: [
                                    Flexible(
                                      child: Text(
                                        item.name,
                                        style: theme.textTheme.titleSmall
                                            ?.copyWith(
                                              fontWeight: FontWeight.w700,
                                            ),
                                      ),
                                    ),
                                    if (!item.isAvatar) ...[
                                      const SizedBox(width: AppSpacing.xs),
                                      Container(
                                        padding: const EdgeInsets.symmetric(
                                          horizontal: 6,
                                          vertical: 2,
                                        ),
                                        decoration: BoxDecoration(
                                          color: accent.withValues(alpha: 0.15),
                                          borderRadius: AppRadius.pillAll,
                                        ),
                                        child: Text(
                                          '×${entry.quantity}',
                                          style: theme.textTheme.labelSmall
                                              ?.copyWith(
                                                fontWeight: FontWeight.w800,
                                                color: accent,
                                              ),
                                        ),
                                      ),
                                    ],
                                  ],
                                ),
                                const SizedBox(height: 2),
                                Text(
                                  [
                                    if (active) 'shop.inventoryUsed'.tr(),
                                    if (usage != null) usage,
                                  ].join(' · '),
                                  style: theme.textTheme.bodySmall?.copyWith(
                                    color: theme.colorScheme.onSurfaceVariant,
                                  ),
                                ),
                              ],
                            ),
                          ),
                          const SizedBox(width: AppSpacing.sm),
                          if (usableInInventory && !active && entry.quantity > 0)
                            FilledButton.tonal(
                              onPressed: _usingId == null
                                  ? () => _use(entry)
                                  : null,
                              style: FilledButton.styleFrom(
                                minimumSize: const Size(84, 40),
                                shape: RoundedRectangleBorder(
                                  borderRadius: AppRadius.pillAll,
                                ),
                              ),
                              child: _usingId == entry.id
                                  ? const SizedBox(
                                      width: 16,
                                      height: 16,
                                      child: CircularProgressIndicator(
                                        strokeWidth: 2,
                                      ),
                                    )
                                  : Text('shop.activateInventoryItem'.tr()),
                            )
                          else if (item.isAvatar)
                            isEquippedAvatar
                                ? Container(
                                    padding: const EdgeInsets.symmetric(
                                      horizontal: AppSpacing.md,
                                      vertical: AppSpacing.xs,
                                    ),
                                    decoration: BoxDecoration(
                                      color: AppColors.greenSuccess.withValues(
                                        alpha: 0.14,
                                      ),
                                      borderRadius: AppRadius.pillAll,
                                    ),
                                    child: Text(
                                      'shop.inventoryUsed'.tr(),
                                      style: theme.textTheme.labelMedium
                                          ?.copyWith(
                                            color: AppColors.greenSuccess,
                                            fontWeight: FontWeight.w700,
                                          ),
                                    ),
                                  )
                                : FilledButton.tonal(
                                    onPressed: _usingId == null
                                        ? () => _equipAvatar(entry)
                                        : null,
                                    style: FilledButton.styleFrom(
                                      minimumSize: const Size(84, 40),
                                      shape: RoundedRectangleBorder(
                                        borderRadius: AppRadius.pillAll,
                                      ),
                                    ),
                                    child: Text('shop.equipNow'.tr()),
                                  )
                          else if (isGamePowerUp && entry.quantity > 0)
                            OutlinedButton(
                              onPressed: _openGames,
                              style: OutlinedButton.styleFrom(
                                minimumSize: const Size(84, 40),
                                shape: RoundedRectangleBorder(
                                  borderRadius: AppRadius.pillAll,
                                ),
                              ),
                              child: Text('shop.openGames'.tr()),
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
