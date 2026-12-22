import 'package:lexilingo_app/core/widgets/app_loader.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/shop_inventory_sheet.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/shop_item_icon.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/features/gamification/presentation/theme/reward_palette.dart';
import 'package:lexilingo_app/core/widgets/game_icon.dart';
import 'package:lexilingo_app/core/widgets/lottie_loading_widget.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/shop_item.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/widgets/network_avatar_image.dart';

/// Shop Item Card Widget
/// Displays a purchasable item in the shop
class ShopItemCard extends StatelessWidget {
  final ShopItemEntity item;
  final int userGems;
  final VoidCallback? onPurchase;
  final bool isLoading;
  final bool isOwned;
  final String? description;
  final VoidCallback? onUseOwned;
  final bool isUsing;
  final bool isEquipped;
  final int ownedQuantity;

  const ShopItemCard({
    super.key,
    required this.item,
    required this.userGems,
    this.onPurchase,
    this.isLoading = false,
    this.isOwned = false,
    this.description,
    this.onUseOwned,
    this.isUsing = false,
    this.isEquipped = false,
    this.ownedQuantity = 0,
  });

  bool get canAfford => userGems >= item.priceGems;
  bool get _canEquip =>
      item.isAvatar && isOwned && !isEquipped && onUseOwned != null;
  bool get _tappable =>
      !isLoading && !isUsing && (_canEquip || (!item.isOutOfStock && !isOwned));
  // Looks muted when unaffordable but stays tappable, to say why.
  bool get _active =>
      _canEquip || (canAfford && !item.isOutOfStock && !isOwned);

  String get _actionLabel {
    if (item.isAvatar && isOwned) {
      return (isEquipped ? 'shop.equipped' : 'shop.equipShort').tr();
    }
    if (isOwned) return 'shop.owned'.tr();
    return (item.isOutOfStock ? 'shop.sold' : 'shop.buy').tr();
  }

  @override
  Widget build(BuildContext context) {
    return Container(
      decoration: BoxDecoration(
        color: Theme.of(context).cardColor,
        borderRadius: BorderRadius.circular(AppRadius.lg),
        border: Border.all(
          color: _getCategoryColor(
            context,
            item.category,
          ).withValues(alpha: 0.2),
          width: 1.5,
        ),
        boxShadow: [
          BoxShadow(
            color: Theme.of(context).shadowColor.withValues(alpha: 0.05),
            blurRadius: 8,
            offset: const Offset(0, 4),
          ),
        ],
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          // Item Icon/Image
          Expanded(
            child: Container(
              decoration: BoxDecoration(
                gradient: LinearGradient(
                  colors: [
                    _getCategoryColor(
                      context,
                      item.category,
                    ).withValues(alpha: 0.15),
                    _getCategoryColor(
                      context,
                      item.category,
                    ).withValues(alpha: 0.05),
                  ],
                  begin: Alignment.topCenter,
                  end: Alignment.bottomCenter,
                ),
                borderRadius: const BorderRadius.vertical(
                  top: Radius.circular(AppRadius.lg),
                ),
              ),
              child: Stack(
                children: [
                  // Item Icon
                  // Shrinks with the art area when large text grows the info below.
                  Center(
                    child: FittedBox(
                      fit: BoxFit.scaleDown,
                      child: _buildItemIcon(context),
                    ),
                  ),

                  // Limited stock badge
                  if (item.isLimitedStock)
                    Positioned(
                      top: 8,
                      right: 8,
                      child: Container(
                        padding: const EdgeInsets.symmetric(
                          horizontal: AppSpacing.sm,
                          vertical: AppSpacing.xs,
                        ),
                        decoration: BoxDecoration(
                          color: item.isOutOfStock
                              ? AppColors.errorBright.withValues(alpha: 0.9)
                              : AppColors.orange.withValues(alpha: 0.9),
                          borderRadius: BorderRadius.circular(AppRadius.sm),
                        ),
                        child: Text(
                          item.isOutOfStock
                              ? 'shop.soldOut'.tr()
                              : 'shop.stockLeft'.tr(
                                  namedArgs: {
                                    'count': '${item.stockRemaining}',
                                  },
                                ),
                          style: Theme.of(context).textTheme.labelSmall
                              ?.copyWith(
                                fontWeight: FontWeight.bold,
                                color: AppColors.surfaceLight,
                              ),
                        ),
                      ),
                    ),

                  if (!item.isAvatar &&
                      ownedQuantity > 0 &&
                      !item.isLimitedStock)
                    Positioned(
                      top: 8,
                      right: 8,
                      child: Container(
                        padding: const EdgeInsets.symmetric(
                          horizontal: AppSpacing.sm,
                          vertical: AppSpacing.xs,
                        ),
                        decoration: BoxDecoration(
                          color: AppColors.greenSuccess,
                          borderRadius: AppRadius.pillAll,
                        ),
                        child: Text(
                          '×$ownedQuantity',
                          style: Theme.of(context).textTheme.labelSmall
                              ?.copyWith(
                                fontWeight: FontWeight.w800,
                                color: AppColors.surfaceLight,
                              ),
                        ),
                      ),
                    ),

                  // Effect duration badge
                  if (item.effectDuration != null)
                    Positioned(
                      top: 8,
                      left: 8,
                      child: Container(
                        padding: const EdgeInsets.symmetric(
                          horizontal: AppSpacing.sm,
                          vertical: AppSpacing.xs,
                        ),
                        decoration: BoxDecoration(
                          color: AppColorRoles.primary(
                            Theme.of(context).brightness == Brightness.dark,
                          ).withValues(alpha: 0.9),
                          borderRadius: BorderRadius.circular(AppRadius.sm),
                        ),
                        child: Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            Icon(
                              Icons.timer,
                              size: 12,
                              color: Theme.of(context).colorScheme.onPrimary,
                            ),
                            const SizedBox(width: AppSpacing.xs),
                            Text(
                              '${item.effectDuration}h',
                              style: Theme.of(context).textTheme.labelSmall
                                  ?.copyWith(
                                    fontWeight: FontWeight.bold,
                                    color: Theme.of(
                                      context,
                                    ).colorScheme.onPrimary,
                                  ),
                            ),
                          ],
                        ),
                      ),
                    ),
                ],
              ),
            ),
          ),

          // Item Info: sized by its content so the icon area absorbs the slack
          Padding(
            padding: const EdgeInsets.all(AppSpacing.md),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  shopItemName(item),
                  style: Theme.of(
                    context,
                  ).textTheme.bodyMedium?.copyWith(fontWeight: FontWeight.bold),
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                ),
                const SizedBox(height: AppSpacing.xs),
                Text(
                  description ?? item.description,
                  style: Theme.of(
                    context,
                  ).textTheme.labelSmall?.copyWith(color: AppColors.grey600),
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                ),
                const SizedBox(height: AppSpacing.sm),

                if (!item.isAvatar &&
                    ownedQuantity > 0 &&
                    onUseOwned != null) ...[
                  OutlinedButton.icon(
                    onPressed: isUsing || isLoading ? null : onUseOwned,
                    style: OutlinedButton.styleFrom(
                      minimumSize: const Size.fromHeight(AppSpacing.xxl),
                      tapTargetSize: MaterialTapTargetSize.padded,
                      foregroundColor: _getCategoryColor(
                        context,
                        item.category,
                      ),
                    ),
                    icon: isUsing
                        ? const SizedBox.square(
                            dimension: 12,
                            child: AppLoader(),
                          )
                        : const Icon(Icons.play_arrow_rounded, size: 16),
                    label: Text(
                      'shop.useNow'.tr(),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
                  const SizedBox(height: AppSpacing.xs),
                ],

                // Price and Buy Button
                // A Wrap, so large text on a narrow card drops the button to its
                // own line instead of squeezing its label away.
                SizedBox(
                  width: double.infinity,
                  child: Wrap(
                    alignment: WrapAlignment.spaceBetween,
                    crossAxisAlignment: WrapCrossAlignment.center,
                    spacing: AppSpacing.sm,
                    children: [
                      // Price
                      Container(
                        padding: const EdgeInsets.symmetric(
                          horizontal: AppSpacing.sm,
                          vertical: AppSpacing.xs,
                        ),
                        decoration: BoxDecoration(
                          color: AppColors.purple.withValues(alpha: 0.1),
                          borderRadius: BorderRadius.circular(AppRadius.sm),
                        ),
                        child: Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            const Icon(
                              Icons.diamond,
                              size: 14,
                              color: AppColors.purple,
                            ),
                            const SizedBox(width: AppSpacing.xs),
                            Flexible(
                              child: Text(
                                '${item.priceGems}',
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                                style: Theme.of(context).textTheme.bodySmall
                                    ?.copyWith(
                                      fontWeight: FontWeight.bold,
                                      color: AppColors.purple,
                                    ),
                              ),
                            ),
                          ],
                        ),
                      ),
                      // Keep the action compact while preserving a comfortable
                      // touch target around the visible button.
                      Semantics(
                        button: true,
                        enabled: _tappable,
                        child: Material(
                          color: Colors.transparent,
                          child: InkWell(
                            onTap: !_tappable
                                ? null
                                : (_canEquip ? onUseOwned : onPurchase),
                            borderRadius: BorderRadius.circular(AppRadius.sm),
                            child: ConstrainedBox(
                              constraints: const BoxConstraints(
                                minWidth: kMinTapTarget,
                                minHeight: kMinTapTarget,
                              ),
                              child: Padding(
                                padding: const EdgeInsets.symmetric(
                                  vertical:
                                      (kMinTapTarget - AppSpacing.xxl) / 2,
                                ),
                                child: Ink(
                                  decoration: BoxDecoration(
                                    color: _active
                                        ? AppColors.greenSuccessBright
                                        : Theme.of(context)
                                              .colorScheme
                                              .onSurface
                                              .withValues(alpha: 0.12),
                                    borderRadius: BorderRadius.circular(
                                      AppRadius.sm,
                                    ),
                                  ),
                                  child: Padding(
                                    padding: const EdgeInsets.symmetric(
                                      horizontal: AppSpacing.md,
                                    ),
                                    child: SizedBox(
                                      height: AppSpacing.xxl,
                                      child: Center(
                                        widthFactor: 1,
                                        child: isLoading || isUsing
                                            ? SizedBox(
                                                width: 16,
                                                height: 16,
                                                child:
                                                    LottieLoadingWidget.tiny(),
                                              )
                                            : Text(
                                                _actionLabel,
                                                maxLines: 1,
                                                overflow: TextOverflow.ellipsis,
                                                style: Theme.of(context)
                                                    .textTheme
                                                    .labelMedium
                                                    ?.copyWith(
                                                      fontWeight:
                                                          FontWeight.bold,
                                                      color: _active
                                                          ? AppColors
                                                                .surfaceLight
                                                          : Theme.of(context)
                                                                .colorScheme
                                                                .onSurface
                                                                .withValues(
                                                                  alpha: 0.38,
                                                                ),
                                                    ),
                                              ),
                                      ),
                                    ),
                                  ),
                                ),
                              ),
                            ),
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildItemIcon(BuildContext context) {
    if (item.isAvatar && item.avatarUrl != null) {
      return Container(
        width: 92,
        height: 92,
        decoration: BoxDecoration(
          shape: BoxShape.circle,
          color: _getCategoryColor(
            context,
            item.category,
          ).withValues(alpha: 0.1),
          border: Border.all(
            color: _getCategoryColor(context, item.category),
            width: 2,
          ),
        ),
        child: ClipOval(
          child: NetworkAvatarImage(
            imageUrl: item.avatarUrl,
            fit: BoxFit.cover,
          ),
        ),
      );
    }

    final gameIcon = gamePowerUpIcons[item.effectType];

    IconData icon;
    switch (item.effectType) {
      case ShopItemEntity.effectStreakFreeze:
        icon = Icons.ac_unit;
        break;
      case ShopItemEntity.effectDoubleXP:
        icon = Icons.auto_awesome;
        break;
      case ShopItemEntity.effectUnlimitedHearts:
        icon = Icons.favorite;
        break;
      case ShopItemEntity.effectHintRefill:
        icon = Icons.lightbulb;
        break;
      default:
        icon = Icons.card_giftcard;
    }

    return ShopItemIcon(
      item: item,
      size: 96,
      fallback: Container(
        width: 64,
        height: 64,
        decoration: BoxDecoration(
          gradient: LinearGradient(
            colors: [
              _getCategoryColor(context, item.category),
              _getCategoryColor(context, item.category).withValues(alpha: 0.7),
            ],
            begin: Alignment.topLeft,
            end: Alignment.bottomRight,
          ),
          borderRadius: BorderRadius.circular(AppRadius.lg),
          boxShadow: [
            BoxShadow(
              color: _getCategoryColor(
                context,
                item.category,
              ).withValues(alpha: 0.4),
              blurRadius: 12,
              offset: Offset(0, 6),
            ),
          ],
        ),
        child: Center(
          child: gameIcon != null
              ? AppGameIcon(
                  gameIcon,
                  size: 32,
                  fallbackColor: AppColors.surfaceLight,
                )
              : Icon(icon, color: AppColors.surfaceLight, size: 32),
        ),
      ),
    );
  }

  Color _getCategoryColor(BuildContext context, String category) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    switch (category) {
      case ShopItemEntity.categoryPowerUps:
        return AppColorRoles.primary(isDark);
      case ShopItemEntity.categoryCosmetics:
        return RewardPalette.shopPink;
      case ShopItemEntity.categoryBoosts:
        return AppColors.orange; // Amber
      case ShopItemEntity.categorySpecial:
        return AppColors.purple; // Purple
      default:
        return AppColors.grey500;
    }
  }
}
