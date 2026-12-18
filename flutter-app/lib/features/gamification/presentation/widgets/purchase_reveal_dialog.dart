import 'package:lexilingo_app/features/gamification/presentation/widgets/shop_inventory_sheet.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/widgets/network_avatar_image.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/shop_item.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/shop_item_icon.dart';
import 'package:lexilingo_app/features/games/domain/game_powerups.dart';

/// Where the buyer goes next, chosen on the reveal.
enum PurchaseNext { equip, openGames, openInventory }

/// The one confirmation after any purchase: the item's art, what a bundle put
/// into the inventory, and the next step for that kind of item.
Future<PurchaseNext?> showPurchaseReveal(
  BuildContext context,
  ShopItemEntity item, {
  int quantity = 1,
}) {
  final still = MediaQuery.disableAnimationsOf(context);
  item.contents.isEmpty
      ? HapticFeedback.lightImpact()
      : HapticFeedback.mediumImpact();
  return showGeneralDialog<PurchaseNext>(
    context: context,
    barrierDismissible: true,
    barrierLabel: MaterialLocalizations.of(context).modalBarrierDismissLabel,
    barrierColor: Theme.of(context).colorScheme.scrim.withValues(alpha: 0.48),
    transitionDuration: still
        ? Duration.zero
        : const Duration(milliseconds: 180),
    transitionBuilder: (_, animation, _, child) {
      // drive(), not CurvedAnimation: nothing to dispose on each rebuild.
      final curved = animation.drive(CurveTween(curve: Curves.easeOutCubic));
      return FadeTransition(
        opacity: curved,
        child: ScaleTransition(
          scale: Tween(begin: 0.94, end: 1.0).animate(curved),
          child: child,
        ),
      );
    },
    pageBuilder: (_, _, _) => _PurchaseReveal(item: item, quantity: quantity),
  );
}

class _PurchaseReveal extends StatefulWidget {
  const _PurchaseReveal({required this.item, required this.quantity});

  final ShopItemEntity item;
  final int quantity;

  @override
  State<_PurchaseReveal> createState() => _PurchaseRevealState();
}

class _PurchaseRevealState extends State<_PurchaseReveal>
    with SingleTickerProviderStateMixin {
  static const _length = 640;
  late final AnimationController _controller = AnimationController(
    vsync: this,
    duration: const Duration(milliseconds: _length),
  );

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (MediaQuery.disableAnimationsOf(context)) {
      _controller.value = 1;
    } else if (_controller.status == AnimationStatus.dismissed) {
      _controller.forward();
    }
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  Animation<double> _step(int from, int to, [Curve curve = Curves.easeOut]) =>
      _controller.drive(
        CurveTween(curve: Interval(from / _length, to / _length, curve: curve)),
      );

  Widget _rise(int from, Widget child) {
    final step = _step(from, from + 200, Curves.easeOutCubic);
    return FadeTransition(
      opacity: step,
      child: SlideTransition(
        position: Tween(
          begin: const Offset(0, 0.16),
          end: Offset.zero,
        ).animate(step),
        child: child,
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;
    final item = widget.item;
    final count = item.contents.fold(0, (sum, part) => sum + part.quantity);
    final next = _next(item);

    return SafeArea(
      child: Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 360),
          child: Padding(
            padding: const EdgeInsets.all(AppSpacing.xl),
            child: Semantics(
              scopesRoute: true,
              namesRoute: true,
              explicitChildNodes: true,
              label: 'shop.purchaseSuccessful'.tr(),
              child: Material(
                color: theme.colorScheme.surface,
                borderRadius: BorderRadius.circular(AppRadius.xl),
                child: SingleChildScrollView(
                  padding: const EdgeInsets.all(AppSpacing.xl),
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      ScaleTransition(
                        scale: Tween(
                          begin: 0.82,
                          end: 1.0,
                        ).animate(_step(60, 360, Curves.easeOutBack)),
                        child: FadeTransition(
                          opacity: _step(60, 240),
                          child: ExcludeSemantics(child: _hero(item)),
                        ),
                      ),
                      const SizedBox(height: AppSpacing.lg),
                      _rise(
                        160,
                        Column(
                          children: [
                            Text(
                              'shop.purchaseSuccessful'.tr(),
                              textAlign: TextAlign.center,
                              style: theme.textTheme.titleLarge?.copyWith(
                                fontWeight: FontWeight.w800,
                              ),
                            ),
                            const SizedBox(height: AppSpacing.xs),
                            Semantics(
                              liveRegion: true,
                              child: Text(
                                item.contents.isNotEmpty
                                    ? 'shop.bundleAdded'.tr(
                                        namedArgs: {
                                          'count': '${count * widget.quantity}',
                                        },
                                      )
                                    : widget.quantity > 1
                                    ? 'shop.addedManyToInventory'.tr(
                                        namedArgs: {
                                          'name': shopItemName(item),
                                          'count': '${widget.quantity}',
                                        },
                                      )
                                    : 'shop.addedToInventory'.tr(
                                        namedArgs: {'name': shopItemName(item)},
                                      ),
                                textAlign: TextAlign.center,
                                style: theme.textTheme.bodyMedium?.copyWith(
                                  color: AppColorRoles.textMuted(isDark),
                                ),
                              ),
                            ),
                          ],
                        ),
                      ),
                      if (item.contents.isNotEmpty) ...[
                        const SizedBox(height: AppSpacing.lg),
                        for (final (index, part) in item.contents.indexed)
                          // Later rows share the fifth slot, so the end stays put.
                          _rise(
                            220 + 55 * index.clamp(0, 4),
                            BundleContentRow(part: part, packs: widget.quantity),
                          ),
                      ],
                      const SizedBox(height: AppSpacing.lg),
                      if (next case (final value, final label)) ...[
                        SizedBox(
                          width: double.infinity,
                          child: FilledButton(
                            style: FilledButton.styleFrom(
                              minimumSize: const Size.fromHeight(kMinTapTarget),
                            ),
                            onPressed: () => Navigator.of(context).pop(value),
                            child: Text(label),
                          ),
                        ),
                        const SizedBox(height: AppSpacing.xs),
                      ],
                      TextButton(
                        style: TextButton.styleFrom(
                          minimumSize: const Size(kMinTapTarget, kMinTapTarget),
                        ),
                        onPressed: () => Navigator.of(context).pop(),
                        child: Text('shop.great'.tr()),
                      ),
                    ],
                  ),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }

  Widget _hero(ShopItemEntity item) => SizedBox.square(
    dimension: 112,
    child: item.isAvatar
        ? ClipOval(child: NetworkAvatarImage(imageUrl: item.avatarUrl))
        : ShopItemIcon(
            item: item,
            size: 112,
            fallback: const Icon(
              Icons.card_giftcard,
              size: 72,
              color: AppColors.purple,
            ),
          ),
  );

  (PurchaseNext, String)? _next(ShopItemEntity item) {
    if (item.isAvatar) return (PurchaseNext.equip, 'shop.equipNow'.tr());
    if (gamesUsingPowerUp(item.effectType).isNotEmpty) {
      return (PurchaseNext.openGames, 'shop.openGames'.tr());
    }
    return (PurchaseNext.openInventory, 'shop.inventoryTitle'.tr());
  }
}

/// One item of a bundle: its art, name and how many.
class BundleContentRow extends StatelessWidget {
  const BundleContentRow({super.key, required this.part, this.packs = 1});

  final BundleContent part;
  final int packs;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return MergeSemantics(
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: AppSpacing.xs),
        child: Row(
          children: [
            ExcludeSemantics(
              child: ShopItemIcon(
                item: part.item,
                size: 36,
                fallback: const SizedBox.square(
                  dimension: 36,
                  child: Icon(Icons.card_giftcard, color: AppColors.purple),
                ),
              ),
            ),
            const SizedBox(width: AppSpacing.md),
            Expanded(
              child: Text(shopItemName(part.item), style: theme.textTheme.bodyMedium),
            ),
            const SizedBox(width: AppSpacing.sm),
            Text(
              '×${part.quantity * packs}',
              style: theme.textTheme.titleSmall?.copyWith(
                fontWeight: FontWeight.w800,
                color: theme.colorScheme.primary,
              ),
            ),
          ],
        ),
      ),
    );
  }
}
