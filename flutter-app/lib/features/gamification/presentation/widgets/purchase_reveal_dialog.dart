import 'package:lexilingo_app/features/gamification/presentation/widgets/item_activation.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/shop_inventory_sheet.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/widgets/network_avatar_image.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/shop_item.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/shop_item_icon.dart';
import 'package:lexilingo_app/features/games/domain/game_powerups.dart';

/// Where the buyer goes next, chosen on the reveal.
enum PurchaseNext { equip, openGames, openInventory }

int _purchaseNonce = 0;

/// The one confirmation after any purchase: the item's art, what a bundle put
/// into the inventory, and the next step for that kind of item.
Future<PurchaseNext?> showPurchaseReveal(
  BuildContext context,
  ShopItemEntity item, {
  int quantity = 1,
}) {
  final eventId = 'purchase:${++_purchaseNonce}';
  return showGeneralDialog<PurchaseNext>(
    context: context,
    barrierDismissible: true,
    barrierLabel: MaterialLocalizations.of(context).modalBarrierDismissLabel,
    barrierColor: Theme.of(context).colorScheme.scrim.withValues(alpha: 0.48),
    transitionDuration: Duration.zero,
    pageBuilder: (_, _, _) => FxMilestoneScope(
      child: _PurchaseReveal(item: item, quantity: quantity, eventId: eventId),
    ),
  );
}

class _PurchaseReveal extends StatelessWidget {
  const _PurchaseReveal({
    required this.item,
    required this.quantity,
    required this.eventId,
  });

  final String eventId;
  final ShopItemEntity item;
  final int quantity;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isDark = theme.brightness == Brightness.dark;

    final count = item.contents.fold(0, (sum, part) => sum + part.quantity);
    final next = _next(item);

    final content = SafeArea(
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
                  child: FxCelebrationStage(
                    eventId: eventId,
                    animateInitial: true,
                    intensity: item.contents.isEmpty
                        ? FxIntensity.standard
                        : FxIntensity.grand,
                    hero: ExcludeSemantics(child: _hero(item)),
                    body: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        const SizedBox(height: AppSpacing.lg),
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
                                      'count': '${count * quantity}',
                                    },
                                  )
                                : quantity > 1
                                ? 'shop.addedManyToInventory'.tr(
                                    namedArgs: {
                                      'name': shopItemName(item),
                                      'count': '$quantity',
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
                        if (item.contents.isNotEmpty) ...[
                          const SizedBox(height: AppSpacing.lg),
                          for (final part in item.contents)
                            BundleContentRow(part: part, packs: quantity),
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
      ),
    );
    if (item.effectType != ShopItemEntity.effectBundle) return content;
    return Stack(
      fit: StackFit.expand,
      children: [
        if (!FxPolicy.reduced(context) && !FxPolicy.isLite)
          ItemActivation.bundleBurst()
        else
          const SizedBox.shrink(),
        content,
      ],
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
