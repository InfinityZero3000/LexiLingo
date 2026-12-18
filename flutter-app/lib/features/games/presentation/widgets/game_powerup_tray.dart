import 'dart:async';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';
import 'package:lexilingo_app/core/utils/freshness.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/shop_item.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/shop_item_icon.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/features/gamification/presentation/providers/gamification_provider.dart';
import 'package:lexilingo_app/features/gamification/presentation/screens/shop_screen.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/game_progress_bar.dart';
import 'package:lexilingo_app/features/games/presentation/widgets/power_up_activation.dart';

/// Horizontal dock of in-game shop power-ups (Time Freeze, Extra Time,
/// Skip Token, Magnifying Glass, Quick Translate, Shield, ...) available
/// in the current mini-game.
import 'power_up_protocol.dart';

export 'power_up_activation.dart' show PowerUpEffects;

///
/// Always displays every power-up type supported by the active game
/// ([availableTypes]):
/// - Owned items (`quantity > 0`) render as vibrant accent pills with a `×N`
///   badge and activate in one tap with [showPowerUpActivation].
/// - Unowned items (`quantity == 0`) remain visible as muted `+` slots so
///   players always discover what items exist and can tap to Quick-Buy & Use
///   without leaving their active game round.
class GamePowerUpTray extends StatefulWidget {
  final List<String> availableTypes;
  final PowerUpEffects feedback;

  /// True only if the current question actually accepted the effect.
  final FutureOr<bool> Function(String itemType, Map<String, dynamic> effects)
  onUse;
  final bool enabled;
  final String? gameSessionId;

  /// The word or question on screen: hints are worked out on the server,
  /// which holds its answer.
  final String? gameItemId;

  /// Immutable board for Word Scramble Reveal, including empty slots.
  final List<String?>? scrambleSlots;
  final ValueChanged<bool>? onUsePendingChanged;
  final Set<String> disabledTypes;

  const GamePowerUpTray({
    super.key,
    required this.availableTypes,
    required this.onUse,
    required this.feedback,
    this.enabled = true,
    this.gameSessionId,
    this.gameItemId,
    this.scrambleSlots,
    this.onUsePendingChanged,
    this.disabledTypes = const {},
  });

  @override
  State<GamePowerUpTray> createState() => _GamePowerUpTrayState();
}

class _GamePowerUpTrayState extends State<GamePowerUpTray> {
  bool _using = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) {
        context.read<GamificationProvider>().ensureInventoryLoaded();
      }
    });
  }

  List<String?>? _slotsFor(String type) =>
      type == ShopItemEntity.effectRevealHint ? widget.scrambleSlots : null;

  bool _beginUse() {
    if (!widget.enabled || _using) return false;
    setState(() => _using = true);
    return true;
  }

  /// False once the screen has moved to another session or question.
  bool Function() _roundGuard() {
    final session = widget.gameSessionId;
    final item = widget.gameItemId;
    return () =>
        mounted && widget.gameSessionId == session && widget.gameItemId == item;
  }

  Future<void> _apply(
    String type,
    Map<String, dynamic> effects,
    Offset? origin,
    bool Function() current,
  ) async {
    if (!current()) return;
    if (!validPowerUpData(type, effects)) {
      AppNotifier.error('games.powerUpFailed'.tr());
      return;
    }
    final applied = await widget.onUse(type, effects);
    if (!current()) return;
    if (applied) {
      widget.feedback.activate(type, effects, origin);
    } else {
      AppNotifier.error('games.powerUpFailed'.tr());
    }
  }

  Future<void> _openQuickBuy(String itemType) async {
    if (!widget.enabled || _using || widget.disabledTypes.contains(itemType)) {
      return;
    }
    final onPendingChanged = widget.onUsePendingChanged;
    final current = _roundGuard();
    setState(() => _using = true);
    onPendingChanged?.call(true);
    Map<String, dynamic>? appliedEffects;
    try {
      await showModalBottomSheet<void>(
        context: context,
        isScrollControlled: true,
        // A drag would close it mid-purchase, past the PopScope guard.
        enableDrag: false,
        builder: (_) => _QuickBuyPowerUpSheet(
          itemType: itemType,
          gameSessionId: widget.gameSessionId,
          gameItemId: widget.gameItemId,
          scrambleSlots: _slotsFor(itemType),
          onEffectsApplied: (effects) => appliedEffects = effects,
        ),
      );
      final effects = appliedEffects;
      if (effects != null) await _apply(itemType, effects, null, current);
    } finally {
      onPendingChanged?.call(false);
      if (mounted) setState(() => _using = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    if (widget.availableTypes.isEmpty) return const SizedBox.shrink();
    final current = _roundGuard();
    final onUsePendingChanged = widget.onUsePendingChanged;
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;

    return Consumer<GamificationProvider>(
      builder: (context, provider, _) {
        final entries = widget.availableTypes.map((type) {
          final owned = provider.powerUpsOf(type);
          final catalog = provider.shopItemForType(type);
          final quantity = owned.fold<int>(0, (sum, inv) => sum + inv.quantity);
          return (
            type: type,
            owned: owned,
            catalog: catalog,
            quantity: quantity,
          );
        }).toList();

        return Container(
          padding: const EdgeInsets.fromLTRB(
            AppSpacing.md,
            AppSpacing.sm,
            AppSpacing.md,
            AppSpacing.sm,
          ),
          decoration: BoxDecoration(
            color: isDark
                ? theme.colorScheme.surfaceContainerLow
                : theme.colorScheme.surface,
            borderRadius: BorderRadius.circular(AppRadius.lg),
            border: Border.all(
              color: theme.colorScheme.outlineVariant.withValues(
                alpha: isDark ? 0.5 : 0.7,
              ),
            ),
            boxShadow: AppShadows.softLow(theme),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min,
            children: [
              Row(
                children: [
                  Icon(
                    Icons.bolt_rounded,
                    size: 16,
                    color: AppColorRoles.primary(isDark),
                  ),
                  const SizedBox(width: AppSpacing.xs),
                  Expanded(
                    child: Text(
                      'games.powerUps'.tr(),
                      style: theme.textTheme.labelMedium?.copyWith(
                        fontWeight: FontWeight.w700,
                        color: theme.colorScheme.onSurfaceVariant,
                      ),
                    ),
                  ),
                  if (provider.inventoryError != null)
                    InkWell(
                      borderRadius: AppRadius.pillAll,
                      onTap: provider.loadInventory,
                      child: Padding(
                        padding: const EdgeInsets.symmetric(
                          horizontal: AppSpacing.xs,
                          vertical: 2,
                        ),
                        child: Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            Icon(
                              Icons.refresh_rounded,
                              size: 14,
                              color: AppColorRoles.primary(isDark),
                            ),
                            const SizedBox(width: 2),
                            Text(
                              'games.retryPowerUps'.tr(),
                              style: theme.textTheme.labelSmall?.copyWith(
                                color: AppColorRoles.primary(isDark),
                                fontWeight: FontWeight.w600,
                              ),
                            ),
                          ],
                        ),
                      ),
                    ),
                ],
              ),
              if (provider.isLoadingInventory &&
                  provider.inventory.isEmpty) ...[
                const SizedBox(height: AppSpacing.xs),
                const GameProgressBar(
                  value: 0.35,
                  height: 4,
                  padding: EdgeInsets.zero,
                ),
              ],
              SizedBox(
                // Grows with the learner's text size so the label is not cut.
                height:
                    46 +
                    AppSpacing.sm +
                    MediaQuery.textScalerOf(context).scale(16),
                child: ListView.separated(
                  scrollDirection: Axis.horizontal,
                  // Leave room for the badges inside the clipped viewport.
                  padding: const EdgeInsets.only(
                    top: AppSpacing.sm,
                    right: AppSpacing.sm,
                  ),
                  itemCount: entries.length,
                  separatorBuilder: (_, __) =>
                      const SizedBox(width: AppSpacing.sm),
                  itemBuilder: (context, index) {
                    final entry = entries[index];
                    final unavailable = widget.disabledTypes.contains(
                      entry.type,
                    );
                    if (entry.owned.isNotEmpty && entry.quantity > 0) {
                      return _PowerUpButton(
                        key: ValueKey('owned_${entry.owned.first.id}'),
                        itemType: entry.type,
                        inventoryId: entry.owned.first.id,
                        item: entry.owned.first.item,
                        unavailable: unavailable,
                        quantity: entry.quantity,
                        enabled: widget.enabled && !_using && !unavailable,
                        gameSessionId: widget.gameSessionId,
                        gameItemId: widget.gameItemId,
                        scrambleSlots: _slotsFor(entry.type),
                        tryBeginUse: _beginUse,
                        onUsed: (type, effects, origin) =>
                            _apply(type, effects, origin, current),
                        onUsePendingChanged: (pending) {
                          if (mounted && !pending) {
                            setState(() => _using = false);
                          }
                          onUsePendingChanged?.call(pending);
                        },
                      );
                    }

                    final displayName = powerUpDisplayName(
                      entry.type,
                      fallbackName: entry.catalog?.name,
                      effects: entry.catalog?.effects ?? const {},
                    );
                    return _UnownedPowerUpSlot(
                      key: ValueKey('slot_${entry.type}'),
                      itemType: entry.type,
                      itemName: displayName,
                      effects: entry.catalog?.effects ?? const {},
                      priceGems: entry.catalog?.priceGems,
                      unavailable: unavailable,
                      enabled: widget.enabled && !_using && !unavailable,
                      onTap: () => _openQuickBuy(entry.type),
                    );
                  },
                ),
              ),
            ],
          ),
        );
      },
    );
  }
}

Widget _powerUpIcon(String type, Map<String, dynamic> effects, double size) {
  final asset = shopItemAsset(type, effects);
  // The bundled multiplier badge has a literal x2 on it.
  return asset == null
      ? Icon(
          Icons.trending_up_rounded,
          size: size,
          color: powerUpAccentColor(type),
        )
      : Builder(
          builder: (context) => Image.asset(
            asset,
            width: size,
            height: size,
            frameBuilder: (_, child, frame, sync) => AnimatedOpacity(
              opacity: sync || frame != null ? 1 : 0,
              duration: MediaQuery.disableAnimationsOf(context)
                  ? Duration.zero
                  : const Duration(milliseconds: 160),
              child: child,
            ),
          ),
        );
}

class _PowerUpButton extends StatefulWidget {
  final String itemType;
  final String inventoryId;
  final ShopItemEntity item;
  final bool unavailable;
  final int quantity;
  final bool enabled;
  final String? gameSessionId;
  final String? gameItemId;
  final List<String?>? scrambleSlots;
  final Future<void> Function(
    String itemType,
    Map<String, dynamic> effects,
    Offset? origin,
  )
  onUsed;
  final ValueChanged<bool>? onUsePendingChanged;
  final bool Function() tryBeginUse;

  const _PowerUpButton({
    super.key,
    required this.itemType,
    required this.inventoryId,
    required this.item,
    required this.unavailable,
    required this.quantity,
    required this.enabled,
    required this.gameSessionId,
    required this.gameItemId,
    required this.scrambleSlots,
    required this.onUsed,
    required this.onUsePendingChanged,
    required this.tryBeginUse,
  });

  @override
  State<_PowerUpButton> createState() => _PowerUpButtonState();
}

class _PowerUpButtonState extends State<_PowerUpButton> {
  bool _isUsing = false;

  Future<void> _handleTap() async {
    if (_isUsing || !widget.enabled || !widget.tryBeginUse()) return;
    setState(() => _isUsing = true);
    final itemType = widget.itemType;
    final onUsed = widget.onUsed;
    final box = context.findRenderObject();
    final origin = box is RenderBox && box.hasSize
        ? box.localToGlobal(box.size.center(Offset.zero))
        : null;
    final onPendingChanged = widget.onUsePendingChanged;
    onPendingChanged?.call(true);
    try {
      final effects = await context
          .read<GamificationProvider>()
          .useItemWithEffects(
            widget.inventoryId,
            gameSessionId: widget.gameSessionId,
            gameItemId: widget.gameItemId,
            scrambleSlots: widget.scrambleSlots,
          );
      if (effects != null) {
        await onUsed(itemType, effects, origin);
      } else if (mounted) {
        AppNotifier.error('games.powerUpFailed'.tr());
      }
    } finally {
      onPendingChanged?.call(false);
      if (mounted) setState(() => _isUsing = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final canUse = widget.enabled && !_isUsing;
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;
    final accent = powerUpAccentColor(widget.itemType, isDark: isDark);
    final badgeText = powerUpInk(accent);
    final shortLabel = powerUpDisplayName(
      widget.itemType,
      fallbackName: widget.item.name,
      effects: widget.item.effects,
    );

    return Opacity(
      opacity: canUse || _isUsing ? 1.0 : 0.48,
      child: Tooltip(
        message: widget.unavailable
            ? '${widget.item.name} · ${'games.powerUpUnavailable'.tr()}'
            : widget.item.name,
        child: Semantics(
          button: true,
          enabled: canUse,
          label: '${widget.item.name} (${widget.quantity})',
          child: GestureDetector(
            onTap: canUse ? _handleTap : null,
            child: Stack(
              clipBehavior: Clip.none,
              children: [
                AnimatedContainer(
                  duration: const Duration(milliseconds: 180),
                  constraints: const BoxConstraints(
                    minWidth: 68,
                    minHeight: 56,
                  ),
                  padding: const EdgeInsets.symmetric(
                    horizontal: AppSpacing.sm,
                    vertical: 6,
                  ),
                  decoration: BoxDecoration(
                    color: accent.withValues(alpha: isDark ? 0.20 : 0.12),
                    borderRadius: BorderRadius.circular(AppRadius.md),
                    border: Border.all(
                      color: accent.withValues(alpha: isDark ? 0.55 : 0.42),
                      width: 1.5,
                    ),
                  ),
                  child: Column(
                    mainAxisAlignment: MainAxisAlignment.center,
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      SizedBox.square(
                        dimension: 28,
                        child: Stack(
                          fit: StackFit.expand,
                          children: [
                            AnimatedScale(
                              scale: _isUsing ? .74 : 1,
                              duration: MediaQuery.disableAnimationsOf(context)
                                  ? Duration.zero
                                  : const Duration(milliseconds: 180),
                              curve: _isUsing
                                  ? Curves.easeOut
                                  : Curves.easeOutBack,
                              child: _powerUpIcon(
                                widget.itemType,
                                widget.item.effects,
                                28,
                              ),
                            ),
                            if (_isUsing)
                              CircularProgressIndicator(
                                strokeWidth: 2,
                                color: accent,
                                value: MediaQuery.disableAnimationsOf(context)
                                    ? 1
                                    : null,
                              ),
                          ],
                        ),
                      ),
                      const SizedBox(height: 3),
                      ConstrainedBox(
                        constraints: const BoxConstraints(maxWidth: 76),
                        child: Text(
                          shortLabel,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          textAlign: TextAlign.center,
                          style: theme.textTheme.labelSmall?.copyWith(
                            fontSize: 10.5,
                            fontWeight: FontWeight.w700,
                            color: theme.colorScheme.onSurface,
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
                Positioned(
                  right: -4,
                  top: -5,
                  child: Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 6,
                      vertical: 1.5,
                    ),
                    decoration: BoxDecoration(
                      color: accent,
                      borderRadius: AppRadius.pillAll,
                      boxShadow: [
                        BoxShadow(
                          color: accent.withValues(alpha: 0.35),
                          blurRadius: 4,
                          offset: const Offset(0, 1),
                        ),
                      ],
                    ),
                    child: Text(
                      '${widget.quantity}',
                      style: theme.textTheme.labelSmall?.copyWith(
                        fontWeight: FontWeight.w800,
                        color: badgeText,
                        fontSize: 10.5,
                      ),
                    ),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _UnownedPowerUpSlot extends StatelessWidget {
  final String itemType;
  final String itemName;
  final Map<String, dynamic> effects;
  final int? priceGems;
  final bool unavailable;
  final bool enabled;
  final VoidCallback onTap;

  const _UnownedPowerUpSlot({
    super.key,
    required this.itemType,
    required this.itemName,
    required this.effects,
    required this.priceGems,
    required this.unavailable,
    required this.enabled,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;

    return Opacity(
      opacity: enabled ? 0.88 : 0.42,
      child: Tooltip(
        message: unavailable
            ? '$itemName · ${'games.powerUpUnavailable'.tr()}'
            : '$itemName · ${'shop.buy'.tr()}',
        child: Semantics(
          button: true,
          enabled: enabled,
          label: '$itemName (${'shop.buy'.tr()})',
          child: GestureDetector(
            onTap: enabled ? onTap : null,
            child: Stack(
              clipBehavior: Clip.none,
              children: [
                Container(
                  constraints: const BoxConstraints(
                    minWidth: 68,
                    minHeight: 56,
                  ),
                  padding: const EdgeInsets.symmetric(
                    horizontal: AppSpacing.sm,
                    vertical: 6,
                  ),
                  decoration: BoxDecoration(
                    color: theme.colorScheme.surfaceContainerHighest.withValues(
                      alpha: isDark ? 0.45 : 0.55,
                    ),
                    borderRadius: BorderRadius.circular(AppRadius.md),
                    border: Border.all(color: theme.colorScheme.outlineVariant),
                  ),
                  child: Column(
                    mainAxisAlignment: MainAxisAlignment.center,
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Opacity(
                        opacity: 0.6,
                        child: _powerUpIcon(itemType, effects, 28),
                      ),
                      const SizedBox(height: 3),
                      ConstrainedBox(
                        constraints: const BoxConstraints(maxWidth: 76),
                        child: Text(
                          itemName,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          textAlign: TextAlign.center,
                          style: theme.textTheme.labelSmall?.copyWith(
                            fontSize: 10.5,
                            fontWeight: FontWeight.w600,
                            color: theme.colorScheme.onSurfaceVariant,
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
                Positioned(
                  right: -4,
                  top: -5,
                  child: Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 5,
                      vertical: 1.5,
                    ),
                    decoration: BoxDecoration(
                      color: AppColors.purple,
                      borderRadius: AppRadius.pillAll,
                    ),
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        if (priceGems != null) ...[
                          const Icon(
                            Icons.diamond_rounded,
                            size: 10,
                            color: AppColors.textInverted,
                          ),
                          const SizedBox(width: 2),
                          Text(
                            '$priceGems',
                            style: theme.textTheme.labelSmall?.copyWith(
                              color: AppColors.textInverted,
                              fontWeight: FontWeight.w800,
                              fontSize: 10,
                            ),
                          ),
                        ] else
                          const Icon(
                            Icons.add_rounded,
                            size: 12,
                            color: AppColors.textInverted,
                          ),
                      ],
                    ),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _QuickBuyPowerUpSheet extends StatefulWidget {
  final String itemType;
  final String? gameSessionId;
  final String? gameItemId;
  final List<String?>? scrambleSlots;
  final ValueChanged<Map<String, dynamic>> onEffectsApplied;

  const _QuickBuyPowerUpSheet({
    required this.itemType,
    required this.gameSessionId,
    required this.gameItemId,
    required this.scrambleSlots,
    required this.onEffectsApplied,
  });

  @override
  State<_QuickBuyPowerUpSheet> createState() => _QuickBuyPowerUpSheetState();
}

class _QuickBuyPowerUpSheetState extends State<_QuickBuyPowerUpSheet> {
  bool _submitting = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      final provider = context.read<GamificationProvider>();
      provider.ensureShopItemsLoaded();
      provider.loadWallet(maxAge: kPassiveReloadWindow);
    });
  }

  Future<void> _buyAndUse(ShopItemEntity item) async {
    if (_submitting) return;
    HapticFeedback.lightImpact();
    setState(() => _submitting = true);
    final provider = context.read<GamificationProvider>();
    final result = await provider.purchaseAndUseGamePowerUp(
      item,
      gameSessionId: widget.gameSessionId,
      gameItemId: widget.gameItemId,
      scrambleSlots: widget.scrambleSlots,
    );
    if (!mounted) return;
    setState(() => _submitting = false);
    final effects = result.effects;
    if (effects != null) widget.onEffectsApplied(effects);
    if (result.held) {
      Navigator.of(context).pop();
      if (effects == null) AppNotifier.warning('games.boughtNotUsed'.tr());
    } else if (provider.purchaseNeedsVerifiedEmail) {
      AppNotifier.warning('shop.verifyEmailRequired'.tr());
    } else {
      AppNotifier.error('shop.purchaseFailed'.tr());
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;
    final accent = powerUpAccentColor(widget.itemType, isDark: isDark);

    return PopScope(
      canPop: !_submitting,
      child: Consumer<GamificationProvider>(
        builder: (context, provider, _) {
          final item = provider.shopItemForType(widget.itemType);
          final title = powerUpDisplayName(
            widget.itemType,
            fallbackName: item?.name,
            effects: item?.effects ?? const {},
          );
          final desc = powerUpShortDescription(
            widget.itemType,
            fallbackDescription: item?.description,
            effects: item?.effects ?? const {},
          );
          final gems = provider.gems;
          final canAfford = item != null && gems >= item.priceGems;

          return SafeArea(
            child: Padding(
              padding: const EdgeInsets.fromLTRB(
                AppSpacing.xl,
                AppSpacing.sm,
                AppSpacing.xl,
                AppSpacing.xl,
              ),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Row(
                    children: [
                      Container(
                        width: 56,
                        height: 56,
                        decoration: BoxDecoration(
                          color: accent.withValues(alpha: isDark ? 0.22 : 0.14),
                          borderRadius: BorderRadius.circular(AppRadius.lg),
                          border: Border.all(
                            color: accent.withValues(alpha: 0.5),
                            width: 1.5,
                          ),
                        ),
                        child: Center(
                          child: _powerUpIcon(
                            widget.itemType,
                            item?.effects ?? const {},
                            40,
                          ),
                        ),
                      ),
                      const SizedBox(width: AppSpacing.md),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              title,
                              style: theme.textTheme.titleMedium?.copyWith(
                                fontWeight: FontWeight.w800,
                              ),
                            ),
                            const SizedBox(height: 2),
                            Text(
                              desc,
                              style: theme.textTheme.bodySmall?.copyWith(
                                color: theme.colorScheme.onSurfaceVariant,
                              ),
                            ),
                          ],
                        ),
                      ),
                      Container(
                        padding: const EdgeInsets.symmetric(
                          horizontal: AppSpacing.md,
                          vertical: AppSpacing.xs,
                        ),
                        decoration: BoxDecoration(
                          color: AppColors.purple.withValues(alpha: 0.12),
                          borderRadius: AppRadius.pillAll,
                        ),
                        child: Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            const Icon(
                              Icons.diamond_rounded,
                              size: 16,
                              color: AppColors.purple,
                            ),
                            const SizedBox(width: 4),
                            Text(
                              provider.wallet == null ? '—' : '$gems',
                              style: theme.textTheme.labelLarge?.copyWith(
                                color: AppColors.purple,
                                fontWeight: FontWeight.w800,
                              ),
                            ),
                          ],
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: AppSpacing.lg),
                  if (!provider.isLoadingShop &&
                      !provider.isLoadingWallet &&
                      (provider.walletUnavailable ||
                          (item == null && provider.shopError != null)))
                    TextButton.icon(
                      onPressed: () {
                        provider.loadShopItems();
                        provider.loadWallet();
                      },
                      icon: const Icon(Icons.refresh_rounded),
                      label: Text('common.retry'.tr()),
                    ),
                  if (provider.isLoadingShop && item == null)
                    const Padding(
                      padding: EdgeInsets.symmetric(vertical: AppSpacing.md),
                      child: GameProgressBar(
                        value: 0.4,
                        height: 6,
                        padding: EdgeInsets.zero,
                      ),
                    )
                  else if (item != null) ...[
                    if (!canAfford && provider.wallet != null)
                      Padding(
                        padding: const EdgeInsets.only(bottom: AppSpacing.md),
                        child: Text(
                          '${'shop.notEnoughGems'.tr()} · ${'shop.earnMoreGems'.tr()}',
                          style: theme.textTheme.bodySmall?.copyWith(
                            color: AppColors.orange,
                            fontWeight: FontWeight.w600,
                          ),
                          textAlign: TextAlign.center,
                        ),
                      ),
                    FilledButton.icon(
                      onPressed: canAfford && !_submitting
                          ? () => _buyAndUse(item)
                          : null,
                      style: FilledButton.styleFrom(
                        minimumSize: const Size(double.infinity, 48),
                        backgroundColor: AppColors.greenSuccessBright,
                        foregroundColor: AppColors.surfaceLight,
                        shape: RoundedRectangleBorder(
                          borderRadius: BorderRadius.circular(AppRadius.md),
                        ),
                      ),
                      icon: _submitting
                          ? const SizedBox(
                              width: 18,
                              height: 18,
                              child: CircularProgressIndicator(
                                strokeWidth: 2,
                                color: AppColors.surfaceLight,
                              ),
                            )
                          : const Icon(Icons.flash_on_rounded, size: 20),
                      label: Wrap(
                        alignment: WrapAlignment.center,
                        crossAxisAlignment: WrapCrossAlignment.center,
                        spacing: AppSpacing.xs,
                        children: [
                          Text(
                            'games.buyAndUseNow'.tr(),
                            style: theme.textTheme.bodyLarge?.copyWith(
                              fontWeight: FontWeight.w800,
                              color: canAfford
                                  ? AppColors.surfaceLight
                                  : theme.colorScheme.onSurfaceVariant,
                            ),
                          ),
                          Row(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              const Icon(Icons.diamond_rounded, size: 16),
                              const SizedBox(width: AppSpacing.xs),
                              Text(
                                '${item.priceGems}',
                                style: theme.textTheme.bodyLarge?.copyWith(
                                  fontWeight: FontWeight.w800,
                                  color: canAfford
                                      ? AppColors.surfaceLight
                                      : theme.colorScheme.onSurfaceVariant,
                                ),
                              ),
                            ],
                          ),
                        ],
                      ),
                    ),
                  ] else
                    OutlinedButton.icon(
                      // A direct pop would get past the PopScope guard.
                      onPressed: _submitting
                          ? null
                          : () {
                              Navigator.of(context).pop();
                              Navigator.of(context).push(
                                MaterialPageRoute<void>(
                                  builder: (_) => const ShopScreen(),
                                ),
                              );
                            },
                      style: OutlinedButton.styleFrom(
                        minimumSize: const Size(double.infinity, 48),
                        shape: RoundedRectangleBorder(
                          borderRadius: BorderRadius.circular(AppRadius.md),
                        ),
                      ),
                      icon: const Icon(Icons.storefront_rounded),
                      label: Text('shop.title'.tr()),
                    ),
                ],
              ),
            ),
          );
        },
      ),
    );
  }
}

/// Persistent pill shown while an "armed" power-up (one that waits for the
/// next relevant game event rather than applying instantly, e.g. Mistake
/// Shield or Lucky Clover) is still active, so the player knows it's primed.
class ActivePowerUpBadge extends StatelessWidget {
  final String itemType;
  final String label;

  const ActivePowerUpBadge({
    super.key,
    required this.itemType,
    required this.label,
  });

  @override
  Widget build(BuildContext context) {
    final badge = _badge(context);
    if (MediaQuery.disableAnimationsOf(context)) return badge;
    // Pops in once when armed; no endless pulse on a screen kept open.
    return TweenAnimationBuilder<double>(
      tween: Tween(begin: 0.8, end: 1),
      duration: const Duration(milliseconds: 350),
      curve: Curves.easeOutBack,
      builder: (_, scale, child) => Transform.scale(scale: scale, child: child),
      child: badge,
    );
  }

  Widget _badge(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final accent = powerUpAccentColor(itemType, isDark: isDark);
    return Container(
      padding: const EdgeInsets.symmetric(
        horizontal: AppSpacing.md,
        vertical: AppSpacing.sm,
      ),
      decoration: BoxDecoration(
        color: accent.withValues(alpha: isDark ? 0.18 : 0.12),
        borderRadius: AppRadius.pillAll,
        border: Border.all(
          color: accent.withValues(alpha: isDark ? 0.45 : 0.35),
        ),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          CustomPaint(
            size: const Size.square(18),
            painter: PowerUpGlyph(
              itemType,
              Theme.of(context).colorScheme.onSurface,
            ),
          ),
          const SizedBox(width: AppSpacing.sm),
          Flexible(
            child: Text(
              label,
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
              style: Theme.of(context).textTheme.bodySmall?.copyWith(
                fontWeight: FontWeight.bold,
                color: Theme.of(context).colorScheme.onSurface,
              ),
            ),
          ),
        ],
      ),
    );
  }
}
