import 'dart:math' as math;
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/widgets/game_icon.dart';
import 'package:lexilingo_app/core/widgets/network_avatar_image.dart';
import 'package:lexilingo_app/features/games/domain/entities/game_entities.dart';
import 'package:lexilingo_app/features/games/domain/game_powerups.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/power_up_activation.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/shop_item.dart';
import 'package:lexilingo_app/features/gamification/presentation/theme/reward_palette.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/purchase_reveal_dialog.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/shop_inventory_sheet.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/shop_item_icon.dart';

/// Signature accent color for any shop item (power-ups, boosts, cosmetics).
Color shopItemAccentColor(ShopItemEntity item, {required bool isDark}) {
  final effect = item.effectType;
  if (effect != null &&
      ShopItemEntity.gamePowerUpEffectTypes.contains(effect)) {
    return powerUpAccentColor(effect, isDark: isDark);
  }
  return switch (item.category) {
    ShopItemEntity.categoryBoosts => AppColors.orange,
    ShopItemEntity.categoryCosmetics => RewardPalette.shopPink,
    ShopItemEntity.categoryPowerUps => AppColorRoles.primary(isDark),
    _ => AppColorRoles.accent(AppColors.purple, isDark),
  };
}

/// Redesigned tactile purchase dialog with multi-quantity stepper, quick-pick
/// quantity presets (`×1`, `×3`, `×5`, `×10`, `Max`), compatible game/usage
/// chips, and live gem balance breakdown.
///
/// Returns the confirmed purchase quantity (`1..99`), or `null` if cancelled.
class ShopPurchaseDialog extends StatefulWidget {
  final ShopItemEntity item;
  final int userGems;
  final int ownedQuantity;

  const ShopPurchaseDialog({
    super.key,
    required this.item,
    required this.userGems,
    this.ownedQuantity = 0,
  });

  static Future<int?> show(
    BuildContext context, {
    required ShopItemEntity item,
    required int userGems,
    int ownedQuantity = 0,
  }) {
    return showDialog<int>(
      context: context,
      builder: (_) => ShopPurchaseDialog(
        item: item,
        userGems: userGems,
        ownedQuantity: ownedQuantity,
      ),
    );
  }

  @override
  State<ShopPurchaseDialog> createState() => _ShopPurchaseDialogState();
}

class _ShopPurchaseDialogState extends State<ShopPurchaseDialog> {
  static const int _hardCap = 99;
  static const List<int> _presets = [1, 3, 5, 10];

  int _quantity = 1;

  bool get _supportsMultiQuantity => !widget.item.isAvatar;

  int get _maxByStock {
    if (!widget.item.isLimitedStock) return _hardCap;
    return math.max(1, math.min(_hardCap, widget.item.stockRemaining ?? 1));
  }

  int get _maxByGems {
    final price = widget.item.priceGems;
    if (price <= 0) return _hardCap;
    return math.max(1, math.min(_hardCap, widget.userGems ~/ price));
  }

  int get _maxQuantity =>
      _supportsMultiQuantity ? math.min(_maxByStock, _maxByGems) : 1;

  int get _totalCost => widget.item.priceGems * _quantity;

  int get _balanceAfter => widget.userGems - _totalCost;

  bool get _canConfirm =>
      _quantity >= 1 &&
      _quantity <= _maxQuantity &&
      _totalCost <= widget.userGems &&
      !widget.item.isOutOfStock;

  void _setQuantity(int next) {
    final clamped = next.clamp(1, _maxQuantity);
    if (clamped == _quantity) return;
    HapticFeedback.selectionClick();
    setState(() => _quantity = clamped);
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final isDark = theme.brightness == Brightness.dark;
    final item = widget.item;
    final accent = shopItemAccentColor(item, isDark: isDark);
    final compatibleGames = gamesUsingPowerUp(item.effectType).toList();
    final usageText = compatibleGames.isEmpty ? shopItemUsage(item) : null;
    final maxQty = _maxQuantity;
    final showMaxChip = maxQty > 1 && !_presets.contains(maxQty);

    return Dialog(
      insetPadding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.lg,
        vertical: AppSpacing.xl,
      ),
      backgroundColor: isDark ? scheme.surfaceContainerLow : scheme.surface,
      surfaceTintColor: Colors.transparent,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(AppRadius.xl),
        side: BorderSide(
          color: scheme.outlineVariant.withValues(alpha: isDark ? 0.5 : 0.7),
        ),
      ),
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 420),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Flexible(
              child: SingleChildScrollView(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    // ── Hero Stage Header ────────────────────────────────────────
                    Container(
                      padding: const EdgeInsets.fromLTRB(
                        AppSpacing.lg,
                        AppSpacing.md,
                        AppSpacing.md,
                        AppSpacing.lg,
                      ),
                      decoration: BoxDecoration(
                        gradient: LinearGradient(
                          colors: [
                            accent.withValues(alpha: isDark ? 0.24 : 0.14),
                            accent.withValues(alpha: isDark ? 0.06 : 0.03),
                          ],
                          begin: Alignment.topCenter,
                          end: Alignment.bottomCenter,
                        ),
                        borderRadius: const BorderRadius.vertical(
                          top: Radius.circular(AppRadius.xl),
                        ),
                      ),
                      child: Column(
                        children: [
                          Row(
                            children: [
                              Expanded(
                                child: Wrap(
                                  spacing: AppSpacing.xs,
                                  runSpacing: AppSpacing.xs,
                                  children: [
                              if (widget.ownedQuantity > 0 && !item.isAvatar)
                                _TopBadge(
                                  icon: Icons.inventory_2_rounded,
                                  label: 'shop.currentlyOwned'.tr(
                                    namedArgs: {
                                      'count': '${widget.ownedQuantity}',
                                    },
                                  ),
                                  color: AppColors.greenSuccess,
                                  isDark: isDark,
                                )
                              else if (item.effectDuration != null)
                                _TopBadge(
                                  icon: Icons.timer_rounded,
                                  label: '${item.effectDuration}h',
                                  color: accent,
                                  isDark: isDark,
                                )
                              else
                                _TopBadge(
                                  icon: Icons.storefront_rounded,
                                  label: 'shop.confirmPurchase'.tr(),
                                  color: accent,
                                  isDark: isDark,
                                ),
                              if (item.isLimitedStock &&
                                  !item.isOutOfStock) ...[
                                _TopBadge(
                                  icon: Icons.bolt_rounded,
                                  label: 'shop.stockLeft'.tr(
                                    namedArgs: {
                                      'count': '${item.stockRemaining}',
                                    },
                                  ),
                                  color: AppColors.orange,
                                  isDark: isDark,
                                ),
                              ],
                                  ],
                                ),
                              ),
                              IconButton(
                                onPressed: () => Navigator.of(context).pop(),
                                tooltip: 'common.cancel'.tr(),
                                visualDensity: VisualDensity.compact,
                                icon: Icon(
                                  Icons.close_rounded,
                                  color: scheme.onSurfaceVariant,
                                ),
                              ),
                            ],
                          ),
                          const SizedBox(height: AppSpacing.sm),
                          // Artwork Pedestal
                          Container(
                            width: 96,
                            height: 96,
                            padding: const EdgeInsets.all(AppSpacing.sm),
                            decoration: BoxDecoration(
                              color: isDark
                                  ? scheme.surfaceContainerHigh
                                  : scheme.surface,
                              borderRadius: BorderRadius.circular(AppRadius.xl),
                              border: Border.all(
                                color: accent.withValues(
                                  alpha: isDark ? 0.45 : 0.28,
                                ),
                                width: 1.5,
                              ),
                              boxShadow: [
                                BoxShadow(
                                  color: accent.withValues(
                                    alpha: isDark ? 0.22 : 0.16,
                                  ),
                                  blurRadius: 20,
                                  offset: const Offset(0, 8),
                                ),
                              ],
                            ),
                            child: Center(
                              child: _buildArtwork(context, accent),
                            ),
                          ),
                          const SizedBox(height: AppSpacing.md),
                          Text(
                            shopItemName(item),
                            textAlign: TextAlign.center,
                            style: theme.textTheme.titleLarge?.copyWith(
                              fontWeight: FontWeight.w800,
                              color: scheme.onSurface,
                            ),
                          ),
                          const SizedBox(height: AppSpacing.xs),
                          // Unit price pill
                          Container(
                            padding: const EdgeInsets.symmetric(
                              horizontal: AppSpacing.md,
                              vertical: 4,
                            ),
                            decoration: BoxDecoration(
                              color: AppColors.purple.withValues(
                                alpha: isDark ? 0.22 : 0.10,
                              ),
                              borderRadius: AppRadius.pillAll,
                            ),
                            child: Row(
                              mainAxisSize: MainAxisSize.min,
                              children: [
                                const Icon(
                                  Icons.diamond_rounded,
                                  size: 15,
                                  color: AppColors.purple,
                                ),
                                const SizedBox(width: 4),
                                Flexible(
                                  child: Text(
                                    _supportsMultiQuantity
                                        ? '${item.priceGems} · ${'shop.unitPriceLabel'.tr()}'
                                        : '${item.priceGems}',
                                    style: theme.textTheme.labelMedium
                                        ?.copyWith(
                                          color: isDark
                                              ? const Color(0xFFD8B4FE)
                                              : AppColors.purple,
                                          fontWeight: FontWeight.w800,
                                        ),
                                  ),
                                ),
                              ],
                            ),
                          ),
                        ],
                      ),
                    ),

                    // ── Body: Description, Usage Chips, Quantity, Summary ────────
                    Padding(
                      padding: const EdgeInsets.fromLTRB(
                        AppSpacing.lg,
                        AppSpacing.md,
                        AppSpacing.lg,
                        AppSpacing.lg,
                      ),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          Text(
                            shopItemDescription(item),
                            textAlign: TextAlign.center,
                            style: theme.textTheme.bodyMedium?.copyWith(
                              color: scheme.onSurfaceVariant,
                              height: 1.4,
                            ),
                          ),
                          if (item.contents.isNotEmpty) ...[
                            const SizedBox(height: AppSpacing.md),
                            for (final part in item.contents)
                              BundleContentRow(part: part, packs: _quantity),
                          ],
                          if (compatibleGames.isNotEmpty) ...[
                            const SizedBox(height: AppSpacing.md),
                            Wrap(
                              alignment: WrapAlignment.center,
                              spacing: 6,
                              runSpacing: 6,
                              children: [
                                for (final game in compatibleGames)
                                  _UsageGameChip(
                                    game: game,
                                    accent: accent,
                                    isDark: isDark,
                                  ),
                              ],
                            ),
                          ] else if (usageText != null) ...[
                            const SizedBox(height: AppSpacing.sm),
                            Center(
                              child: Container(
                                padding: const EdgeInsets.symmetric(
                                  horizontal: AppSpacing.md,
                                  vertical: 4,
                                ),
                                decoration: BoxDecoration(
                                  color: accent.withValues(
                                    alpha: isDark ? 0.16 : 0.08,
                                  ),
                                  borderRadius: AppRadius.pillAll,
                                ),
                                child: Text(
                                  usageText,
                                  textAlign: TextAlign.center,
                                  style: theme.textTheme.labelSmall?.copyWith(
                                    color: accent,
                                    fontWeight: FontWeight.w700,
                                  ),
                                ),
                              ),
                            ),
                          ],

                          // ── Multi-Quantity Picker ──────────────────────────────
                          if (_supportsMultiQuantity) ...[
                            const SizedBox(height: AppSpacing.lg),
                            Container(
                              padding: const EdgeInsets.all(AppSpacing.md),
                              decoration: BoxDecoration(
                                color: isDark
                                    ? scheme.surfaceContainer
                                    : scheme.surfaceContainerLowest,
                                borderRadius: BorderRadius.circular(
                                  AppRadius.lg,
                                ),
                                border: Border.all(
                                  color: scheme.outlineVariant.withValues(
                                    alpha: isDark ? 0.5 : 0.8,
                                  ),
                                ),
                              ),
                              child: Column(
                                children: [
                                  Row(
                                    children: [
                                      Expanded(
                                        child: Text(
                                          'shop.quantityLabel'.tr(),
                                          style: theme.textTheme.labelLarge
                                              ?.copyWith(
                                                fontWeight: FontWeight.w700,
                                                color: scheme.onSurface,
                                              ),
                                        ),
                                      ),

                                      Text(
                                        'shop.maxCanBuy'.tr(
                                          namedArgs: {'count': '$maxQty'},
                                        ),
                                        style: theme.textTheme.labelSmall
                                            ?.copyWith(
                                              color: scheme.onSurfaceVariant,
                                              fontWeight: FontWeight.w600,
                                            ),
                                      ),
                                    ],
                                  ),
                                  const SizedBox(height: AppSpacing.sm),
                                  Row(
                                    mainAxisAlignment: MainAxisAlignment.center,
                                    children: [
                                      _StepperButton(
                                        key: const ValueKey('shop_qty_minus'),
                                        icon: Icons.remove_rounded,
                                        enabled: _quantity > 1,
                                        accent: accent,
                                        onTap: () =>
                                            _setQuantity(_quantity - 1),
                                      ),
                                      Expanded(
                                        child: Center(
                                          child: AnimatedSwitcher(
                                            duration: const Duration(
                                              milliseconds: 140,
                                            ),
                                            transitionBuilder: (child, anim) =>
                                                ScaleTransition(
                                                  scale: anim,
                                                  child: child,
                                                ),
                                            child: Text(
                                              '×$_quantity',
                                              key: ValueKey(_quantity),
                                              style: theme
                                                  .textTheme
                                                  .headlineSmall
                                                  ?.copyWith(
                                                    fontWeight: FontWeight.w900,
                                                    color: scheme.onSurface,
                                                    fontFeatures: const [
                                                      FontFeature.tabularFigures(),
                                                    ],
                                                  ),
                                            ),
                                          ),
                                        ),
                                      ),
                                      _StepperButton(
                                        key: const ValueKey('shop_qty_plus'),
                                        icon: Icons.add_rounded,
                                        enabled: _quantity < maxQty,
                                        accent: accent,
                                        onTap: () =>
                                            _setQuantity(_quantity + 1),
                                      ),
                                    ],
                                  ),
                                  const SizedBox(height: AppSpacing.sm),
                                  Wrap(
                                    alignment: WrapAlignment.center,
                                    spacing: AppSpacing.xs,
                                    runSpacing: AppSpacing.xs,
                                    children: [
                                      for (final preset in _presets)
                                        _PresetQtyChip(
                                          key: ValueKey('shop_preset_$preset'),
                                          label: '×$preset',
                                          selected: _quantity == preset,
                                          enabled: preset <= maxQty,
                                          accent: accent,
                                          onTap: () => _setQuantity(preset),
                                        ),
                                      if (showMaxChip)
                                        _PresetQtyChip(
                                          key: const ValueKey(
                                            'shop_preset_max',
                                          ),
                                          label:
                                              '${'shop.maxShort'.tr()} (×$maxQty)',
                                          selected: _quantity == maxQty,
                                          enabled: true,
                                          accent: accent,
                                          onTap: () => _setQuantity(maxQty),
                                        ),
                                    ],
                                  ),
                                ],
                              ),
                            ),
                          ],

                          const SizedBox(height: AppSpacing.md),

                          // ── Wallet & Total Cost Ledger ─────────────────────────
                          Container(
                            padding: const EdgeInsets.symmetric(
                              horizontal: AppSpacing.md,
                              vertical: AppSpacing.md,
                            ),
                            decoration: BoxDecoration(
                              color: isDark
                                  ? scheme.surfaceContainerHigh.withValues(
                                      alpha: 0.5,
                                    )
                                  : AppColors.purple.withValues(alpha: 0.05),
                              borderRadius: BorderRadius.circular(AppRadius.lg),
                              border: Border.all(
                                color: AppColors.purple.withValues(
                                  alpha: isDark ? 0.30 : 0.18,
                                ),
                              ),
                            ),
                            child: Column(
                              children: [
                                Row(
                                  children: [
                                    Expanded(
                                      child: Text(
                                        'shop.totalCostLabel'.tr(),
                                        style: theme.textTheme.bodyMedium
                                            ?.copyWith(
                                              fontWeight: FontWeight.w700,
                                              color: scheme.onSurface,
                                            ),
                                      ),
                                    ),
                                    if (_quantity > 1) ...[
                                      const SizedBox(width: AppSpacing.xs),
                                      Text(
                                        '(${item.priceGems} × $_quantity)',
                                        style: theme.textTheme.bodySmall
                                            ?.copyWith(
                                              color: scheme.onSurfaceVariant,
                                            ),
                                      ),
                                    ],
                                    
                                    const Icon(
                                      Icons.diamond_rounded,
                                      size: 18,
                                      color: AppColors.purple,
                                    ),
                                    const SizedBox(width: 4),
                                    Text(
                                      '$_totalCost',
                                      style: theme.textTheme.titleMedium
                                          ?.copyWith(
                                            fontWeight: FontWeight.w900,
                                            color: isDark
                                                ? const Color(0xFFD8B4FE)
                                                : AppColors.purple,
                                            fontFeatures: const [
                                              FontFeature.tabularFigures(),
                                            ],
                                          ),
                                    ),
                                  ],
                                ),
                                const Padding(
                                  padding: EdgeInsets.symmetric(
                                    vertical: AppSpacing.sm,
                                  ),
                                  child: Divider(height: 1),
                                ),
                                Row(
                                  children: [
                                    Expanded(
                                      child: Text(
                                        'shop.balanceAfterLabel'.tr(),
                                        style: theme.textTheme.bodySmall
                                            ?.copyWith(
                                              color: scheme.onSurfaceVariant,
                                              fontWeight: FontWeight.w600,
                                            ),
                                      ),
                                    ),

                                    Icon(
                                      Icons.diamond_outlined,
                                      size: 14,
                                      color: scheme.onSurfaceVariant,
                                    ),
                                    const SizedBox(width: 3),
                                    Text(
                                      '${widget.userGems}',
                                      style: theme.textTheme.bodySmall
                                          ?.copyWith(
                                            color: scheme.onSurfaceVariant,
                                            fontFeatures: const [
                                              FontFeature.tabularFigures(),
                                            ],
                                          ),
                                    ),
                                    Padding(
                                      padding: const EdgeInsets.symmetric(
                                        horizontal: 6,
                                      ),
                                      child: Icon(
                                        Icons.arrow_forward_rounded,
                                        size: 14,
                                        color: scheme.onSurfaceVariant,
                                      ),
                                    ),
                                    Icon(
                                      Icons.diamond_rounded,
                                      size: 14,
                                      color: _balanceAfter >= 0
                                          ? AppColors.greenSuccess
                                          : AppColors.errorBright,
                                    ),
                                    const SizedBox(width: 3),
                                    Text(
                                      '$_balanceAfter',
                                      style: theme.textTheme.bodySmall
                                          ?.copyWith(
                                            fontWeight: FontWeight.w800,
                                            color: _balanceAfter >= 0
                                                ? AppColors.greenSuccess
                                                : AppColors.errorBright,
                                            fontFeatures: const [
                                              FontFeature.tabularFigures(),
                                            ],
                                          ),
                                    ),
                                  ],
                                ),
                              ],
                            ),
                          ),
                        ],
                      ),
                    ),
                  ],
                ),
              ),
            ),
            // Pinned, so buying never needs a scroll on a short screen.
            Padding(
              padding: const EdgeInsets.all(AppSpacing.lg),
              child: Row(
                children: [
                  OutlinedButton(
                    onPressed: () => Navigator.of(context).pop(),
                    style: OutlinedButton.styleFrom(
                      minimumSize: const Size(92, 48),
                      side: BorderSide(color: scheme.outlineVariant),
                      shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(AppRadius.md),
                      ),
                    ),
                    child: Text(
                      'common.cancel'.tr(),
                      style: TextStyle(
                        fontWeight: FontWeight.w700,
                        color: scheme.onSurfaceVariant,
                      ),
                    ),
                  ),
                  const SizedBox(width: AppSpacing.sm),
                  Expanded(
                    child: FilledButton(
                      key: const ValueKey('shop_confirm_purchase_btn'),
                      onPressed: _canConfirm
                          ? () => Navigator.of(context).pop(_quantity)
                          : null,
                      style: FilledButton.styleFrom(
                        minimumSize: const Size(kMinTapTarget, 48),
                        backgroundColor: AppColors.greenSuccessBright,
                        foregroundColor: AppColors.surfaceLight,
                        elevation: 0,
                        shape: RoundedRectangleBorder(
                          borderRadius: BorderRadius.circular(AppRadius.md),
                        ),
                      ),
                      child: FittedBox(
                        fit: BoxFit.scaleDown,
                        child: Row(
                          mainAxisSize: MainAxisSize.min,
                          mainAxisAlignment: MainAxisAlignment.center,
                          children: [
                            Padding(
                              padding: EdgeInsets.zero,
                              child: Text(
                                'shop.purchase'.tr(),
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                                style: theme.textTheme.titleSmall?.copyWith(
                                  fontWeight: FontWeight.w800,
                                  color: AppColors.surfaceLight,
                                ),
                              ),
                            ),
                            if (_quantity > 1) ...[
                              const SizedBox(width: 6),
                              Container(
                                padding: const EdgeInsets.symmetric(
                                  horizontal: 7,
                                  vertical: 2,
                                ),
                                decoration: BoxDecoration(
                                  color: Colors.black.withValues(alpha: 0.18),
                                  borderRadius: AppRadius.pillAll,
                                ),
                                child: Text(
                                  '×$_quantity',
                                  style: theme.textTheme.labelSmall?.copyWith(
                                    fontWeight: FontWeight.w900,
                                    color: AppColors.surfaceLight,
                                  ),
                                ),
                              ),
                            ],
                            const SizedBox(width: 8),
                            Container(
                              padding: const EdgeInsets.symmetric(
                                horizontal: 8,
                                vertical: 3,
                              ),
                              decoration: BoxDecoration(
                                color: Colors.white.withValues(alpha: 0.22),
                                borderRadius: AppRadius.pillAll,
                              ),
                              child: Row(
                                mainAxisSize: MainAxisSize.min,
                                children: [
                                  const Icon(
                                    Icons.diamond_rounded,
                                    size: 13,
                                    color: AppColors.surfaceLight,
                                  ),
                                  const SizedBox(width: 3),
                                  Text(
                                    '$_totalCost',
                                    style: theme.textTheme.labelSmall?.copyWith(
                                      fontWeight: FontWeight.w900,
                                      color: AppColors.surfaceLight,
                                      fontFeatures: const [
                                        FontFeature.tabularFigures(),
                                      ],
                                    ),
                                  ),
                                ],
                              ),
                            ),
                          ],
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
    );
  }

  Widget _buildArtwork(BuildContext context, Color accent) {
    final item = widget.item;
    if (item.isAvatar && item.avatarUrl != null) {
      return ClipOval(
        child: SizedBox(
          width: 76,
          height: 76,
          child: NetworkAvatarImage(
            imageUrl: item.avatarUrl,
            fit: BoxFit.cover,
          ),
        ),
      );
    }

    final gameIcon = gamePowerUpIcons[item.effectType];
    final fallbackIcon = switch (item.effectType) {
      ShopItemEntity.effectStreakFreeze => Icons.ac_unit_rounded,
      ShopItemEntity.effectDoubleXP => Icons.auto_awesome_rounded,
      ShopItemEntity.effectHeartRefill => Icons.favorite_rounded,
      ShopItemEntity.effectHintRefill => Icons.lightbulb_rounded,
      _ => Icons.card_giftcard_rounded,
    };

    return ShopItemIcon(
      item: item,
      size: 72,
      fallback: gameIcon != null
          ? AppGameIcon(gameIcon, size: 44, fallbackColor: accent)
          : Icon(fallbackIcon, size: 44, color: accent),
    );
  }
}

class _TopBadge extends StatelessWidget {
  final IconData icon;
  final String label;
  final Color color;
  final bool isDark;

  const _TopBadge({
    required this.icon,
    required this.label,
    required this.color,
    required this.isDark,
  });

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.sm,
        vertical: 4,
      ),
      decoration: BoxDecoration(
        color: color.withValues(alpha: isDark ? 0.22 : 0.12),
        borderRadius: AppRadius.pillAll,
        border: Border.all(color: color.withValues(alpha: 0.35)),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(icon, size: 13, color: color),
          const SizedBox(width: 4),
          Text(
            label,
            style: Theme.of(context).textTheme.labelSmall?.copyWith(
              fontWeight: FontWeight.w800,
              color: color,
            ),
          ),
        ],
      ),
    );
  }
}

class _UsageGameChip extends StatelessWidget {
  final GameType game;
  final Color accent;
  final bool isDark;

  const _UsageGameChip({
    required this.game,
    required this.accent,
    required this.isDark,
  });

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.sm,
        vertical: 4,
      ),
      decoration: BoxDecoration(
        color: accent.withValues(alpha: isDark ? 0.16 : 0.08),
        borderRadius: AppRadius.pillAll,
        border: Border.all(
          color: accent.withValues(alpha: isDark ? 0.36 : 0.22),
        ),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(game.icon, size: 13, color: accent),
          const SizedBox(width: 4),
          Flexible(
            child: Text(
              game.displayName,
              style: Theme.of(context).textTheme.labelSmall?.copyWith(
                fontWeight: FontWeight.w700,
                color: Theme.of(context).colorScheme.onSurface,
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _StepperButton extends StatelessWidget {
  final IconData icon;
  final bool enabled;
  final Color accent;
  final VoidCallback onTap;

  const _StepperButton({
    super.key,
    required this.icon,
    required this.enabled,
    required this.accent,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final isDark = Theme.of(context).brightness == Brightness.dark;
    return Material(
      color: Colors.transparent,
      child: InkWell(
        onTap: enabled ? onTap : null,
        borderRadius: BorderRadius.circular(AppRadius.md),
        child: AnimatedContainer(
          duration: const Duration(milliseconds: 150),
          width: kMinTapTarget,
          height: kMinTapTarget,
          decoration: BoxDecoration(
            color: enabled
                ? accent.withValues(alpha: isDark ? 0.22 : 0.12)
                : scheme.surfaceContainerHighest.withValues(alpha: 0.45),
            borderRadius: BorderRadius.circular(AppRadius.md),
            border: Border.all(
              color: enabled
                  ? accent.withValues(alpha: 0.5)
                  : scheme.outlineVariant.withValues(alpha: 0.5),
              width: 1.5,
            ),
          ),
          child: Icon(
            icon,
            size: 22,
            color: enabled
                ? accent
                : scheme.onSurfaceVariant.withValues(alpha: 0.4),
          ),
        ),
      ),
    );
  }
}

class _PresetQtyChip extends StatelessWidget {
  final String label;
  final bool selected;
  final bool enabled;
  final Color accent;
  final VoidCallback onTap;

  const _PresetQtyChip({
    super.key,
    required this.label,
    required this.selected,
    required this.enabled,
    required this.accent,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final isDark = theme.brightness == Brightness.dark;
    final onSelected =
        ThemeData.estimateBrightnessForColor(accent) == Brightness.light
        ? AppColors.textDark
        : AppColors.textInverted;

    return Opacity(
      opacity: enabled ? 1.0 : 0.38,
      child: Material(
        color: Colors.transparent,
        child: InkWell(
          onTap: enabled ? onTap : null,
          borderRadius: AppRadius.pillAll,
          child: AnimatedContainer(
            duration: const Duration(milliseconds: 150),
            padding: const EdgeInsets.symmetric(
              horizontal: AppSpacing.md,
              vertical: 6,
            ),
            decoration: BoxDecoration(
              color: selected
                  ? accent
                  : (isDark ? scheme.surfaceContainerHigh : scheme.surface),
              borderRadius: AppRadius.pillAll,
              border: Border.all(
                color: selected ? accent : scheme.outlineVariant,
                width: selected ? 1.5 : 1,
              ),
            ),
            child: Text(
              label,
              style: theme.textTheme.labelMedium?.copyWith(
                fontWeight: FontWeight.w800,
                color: selected ? onSelected : scheme.onSurface,
              ),
            ),
          ),
        ),
      ),
    );
  }
}
