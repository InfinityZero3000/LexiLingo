import 'package:lexilingo_app/features/gamification/presentation/widgets/item_activation.dart';
import 'package:lexilingo_app/core/fx/fx.dart';
import 'package:lexilingo_app/core/widgets/list_sheet.dart';
import 'package:lexilingo_app/features/games/domain/game_powerups.dart';
import 'package:lexilingo_app/core/widgets/content_width.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:provider/provider.dart';
import 'package:lexilingo_app/core/theme/app_theme.dart';
import 'package:lexilingo_app/core/widgets/widgets.dart';
import 'package:lexilingo_app/features/gamification/presentation/providers/gamification_provider.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/gem_counter.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/shop_item_card.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/shop_inventory_sheet.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/shop_purchase_dialog.dart';
import 'package:lexilingo_app/features/gamification/domain/entities/shop_item.dart';
import 'package:lexilingo_app/features/gamification/presentation/screens/wallet_screen.dart';
import 'package:lexilingo_app/features/auth/presentation/providers/auth_provider.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/active_boosts_bar.dart';
import 'package:lexilingo_app/features/gamification/presentation/widgets/purchase_reveal_dialog.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';
import 'package:lexilingo_app/core/utils/freshness.dart';

/// Shop Screen
/// Browse and purchase items with gems
class ShopScreen extends StatefulWidget {
  const ShopScreen({super.key});

  @override
  State<ShopScreen> createState() => _ShopScreenState();
}

class _ShopScreenState extends State<ShopScreen>
    with SingleTickerProviderStateMixin {
  late TabController _tabController;
  String? _purchasingItemId;
  int _rejectNonce = 0;
  String? _rejectedItem;
  bool _buying = false;
  String? _usingItemId;

  final List<_CategoryTab> _categories = [
    _CategoryTab('all', 'shop.categoryAll', Icons.apps),
    _CategoryTab(
      ShopItemEntity.categoryPowerUps,
      'shop.categoryPowerUps',
      Icons.bolt,
    ),
    _CategoryTab(
      ShopItemEntity.categoryBoosts,
      'shop.categoryBoosts',
      Icons.rocket_launch,
    ),
    _CategoryTab(
      ShopItemEntity.categoryCosmetics,
      'shop.categoryCosmetics',
      Icons.palette,
    ),
    _CategoryTab(
      ShopItemEntity.categorySpecial,
      'shop.categorySpecial',
      Icons.star,
    ),
  ];

  @override
  void initState() {
    super.initState();
    final selected = context.read<GamificationProvider>().selectedCategory;
    final initialIndex = _categories.indexWhere((c) => c.id == selected);
    _tabController = TabController(
      length: _categories.length,
      vsync: this,
      initialIndex: initialIndex < 0 ? 0 : initialIndex,
    );
    _tabController.addListener(_onTabChanged);

    WidgetsBinding.instance.addPostFrameCallback((_) {
      final provider = context.read<GamificationProvider>();
      provider.loadShopItems();
      provider.loadWallet(maxAge: kPassiveReloadWindow);
      provider.loadInventory(maxAge: kPassiveReloadWindow);
    });
  }

  void _onTabChanged() {
    if (_tabController.indexIsChanging) return;
    final category = _categories[_tabController.index].id;
    context.read<GamificationProvider>().setCategory(category);
  }

  @override
  void dispose() {
    _tabController.dispose();
    super.dispose();
  }

  /// A second tap while the first purchase is still asking would stack a second
  /// confirmation, and confirming both charges twice.
  Future<void> _handlePurchase(ShopItemEntity item) async {
    if (_buying) return;
    _buying = true;
    try {
      await _purchase(item);
    } finally {
      _buying = false;
    }
  }

  Future<void> _purchase(ShopItemEntity item) async {
    final provider = context.read<GamificationProvider>();

    if (provider.wallet == null) await provider.loadWallet();
    if (!mounted) return;
    if (provider.wallet == null) {
      AppNotifier.error('errors.loadFailed'.tr());
      return;
    }

    // Check if can afford
    if (provider.gems < item.priceGems) {
      setState(() {
        _rejectedItem = item.id;
        _rejectNonce++;
      });
      _showNotEnoughGemsDialog();
      return;
    }

    // Pick quantity & confirm (multi-buy dialog)
    if (item.effectType == ShopItemEntity.effectBundle) {
      ItemActivation.warm(context, ['bundle']);
    }
    final quantity = await ShopPurchaseDialog.show(
      context,
      item: item,
      userGems: provider.gems,
      ownedQuantity: provider.ownedQuantityOfItem(item.id),
    );
    if (!mounted || quantity == null || quantity < 1) return;

    setState(() => _purchasingItemId = item.id);

    final success = await provider.purchaseItem(item.id, quantity: quantity);

    if (!mounted) return;
    setState(() => _purchasingItemId = null);

    if (success) {
      await _showPurchaseSuccess(item, quantity);
    } else if (provider.purchaseNeedsVerifiedEmail) {
      _showVerifyEmailPrompt();
    } else {
      AppNotifier.error('shop.purchaseFailed'.tr());
    }
  }

  void _showVerifyEmailPrompt() {
    final auth = context.read<AuthProvider>();
    final email = auth.currentUser?.email;
    final canResend = email != null && email.isNotEmpty;
    AppNotifier.warning(
      'shop.verifyEmailRequired'.tr(),
      duration: const Duration(seconds: 8),
      actionLabel: canResend ? 'shop.verifyEmailAction'.tr() : null,
      onAction: canResend
          ? () async {
              final sent = await auth.resendVerificationEmail(email);
              if (sent) {
                AppNotifier.success('auth.emailVerificationResendSuccess'.tr());
              } else {
                AppNotifier.error('auth.emailVerificationResendError'.tr());
              }
            }
          : null,
    );
  }

  Future<void> _showPurchaseSuccess(ShopItemEntity item, int quantity) async {
    final next = await showPurchaseReveal(context, item, quantity: quantity);
    if (!mounted) return;
    switch (next) {
      case PurchaseNext.equip:
        final auth = context.read<AuthProvider>();
        final url = await context.read<GamificationProvider>().equipAvatar(
          item.id,
        );
        if (url == null) {
          AppNotifier.error('shop.avatarEquipFailed'.tr());
          return;
        }
        await auth.refreshCurrentUser();
        AppNotifier.success('shop.avatarEquipped'.tr());
      case PurchaseNext.openGames:
        Navigator.of(context).pushNamed('/games');
      case PurchaseNext.openInventory:
        _showInventory();
      case null:
        break;
    }
  }

  Future<void> _handleUseOwned(ShopItemEntity item) async {
    if (_usingItemId != null || _purchasingItemId != null) return;
    final provider = context.read<GamificationProvider>();

    if (item.isAvatar) {
      setState(() => _usingItemId = item.id);
      final avatarUrl = await provider.equipAvatar(item.id);
      if (!mounted) return;
      if (avatarUrl != null) {
        await context.read<AuthProvider>().refreshCurrentUser();
        if (!mounted) return;
        setState(() => _usingItemId = null);
        AppNotifier.success('shop.avatarEquipped'.tr());
      } else {
        setState(() => _usingItemId = null);
        AppNotifier.error('shop.avatarEquipFailed'.tr());
      }
      return;
    }

    if (gamesUsingPowerUp(item.effectType).isNotEmpty) {
      Navigator.of(context).pushNamed('/games');
      return;
    }

    final entry = provider.usableInventoryForItem(item);
    if (entry == null) return;

    ItemActivation.warm(context, [item.effectType]);
    setState(() => _usingItemId = item.id);
    final used = await provider.useItem(entry.id);
    if (!mounted) return;
    setState(() => _usingItemId = null);
    if (used) {
      ItemActivation.show(context, item.effectType, item.effects);
      AppNotifier.success('shop.inventoryUsed'.tr());
    } else {
      AppNotifier.error('games.powerUpFailed'.tr());
    }
  }

  void _showInventory() {
    context.read<GamificationProvider>().loadInventory();
    showListSheet<void>(context, (_) => const ShopInventorySheet());
  }

  void _showNotEnoughGemsDialog() {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final primaryColor = AppColorRoles.primary(isDark);
    showDialog(
      context: context,
      builder: (context) => AlertDialog(
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(AppRadius.lg),
        ),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Container(
              width: 80,
              height: 80,
              decoration: BoxDecoration(
                color: AppColors.orange.withValues(alpha: 0.2),
                shape: BoxShape.circle,
              ),
              child: const Icon(
                Icons.diamond_outlined,
                color: AppColors.orange,
                size: 48,
              ),
            ),
            const SizedBox(height: AppSpacing.lg),
            Text(
              'shop.notEnoughGems'.tr(),
              style: Theme.of(
                context,
              ).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.bold),
            ),
            const SizedBox(height: AppSpacing.sm),
            Text(
              'shop.earnMoreGems'.tr(),
              style: TextStyle(color: AppColorRoles.textMuted(isDark)),
              textAlign: TextAlign.center,
            ),
          ],
        ),
        actions: [
          Center(
            child: FilledButton(
              onPressed: () => Navigator.pop(context),
              style: FilledButton.styleFrom(
                minimumSize: const Size(kMinTapTarget, kMinTapTarget),
                backgroundColor: primaryColor,
                foregroundColor: Theme.of(context).colorScheme.onPrimary,
                shape: RoundedRectangleBorder(borderRadius: AppRadius.mdAll),
              ),
              child: Text('shop.gotIt'.tr()),
            ),
          ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final primaryColor = AppColorRoles.primary(isDark);
    return Scaffold(
      appBar: AppBar(
        title: Text('shop.title'.tr()),
        centerTitle: true,
        actions: [
          Consumer<GamificationProvider>(
            builder: (context, provider, _) {
              final count = provider.totalInventoryBadgeCount;
              return IconButton(
                tooltip: 'shop.inventoryTitle'.tr(),
                onPressed: _showInventory,
                icon: Badge(
                  isLabelVisible: count > 0,
                  label: Text('$count'),
                  child: const Icon(Icons.inventory_2_outlined),
                ),
              );
            },
          ),
          Consumer<GamificationProvider>(
            builder: (context, provider, child) {
              return Padding(
                padding: const EdgeInsets.only(right: AppSpacing.lg),
                child: GemCounter(
                  gems: provider.wallet?.gems,
                  failed: provider.walletUnavailable,
                  onTap: () {
                    if (provider.walletUnavailable) {
                      provider.loadWallet();
                      return;
                    }
                    // Navigate to wallet
                    Navigator.push(
                      context,
                      MaterialPageRoute(
                        builder: (context) => const WalletScreen(),
                      ),
                    );
                  },
                ),
              );
            },
          ),
        ],
      ),
      body: ContentWidth(
        child: Column(
          children: [
            const ActiveBoostsBar(),
            Consumer<GamificationProvider>(
              builder: (context, provider, _) => provider.walletUnavailable
                  ? ErrorDisplayWidget.fromMessage(
                      message: 'errors.loadFailed'.tr(),
                      onRetry: provider.loadWallet,
                      compact: true,
                    )
                  : const SizedBox.shrink(),
            ),
            TabBar(
              controller: _tabController,
              isScrollable: true,
              labelColor: primaryColor,
              unselectedLabelColor: AppColors.textGrey,
              indicatorColor: primaryColor,
              tabs: _categories.map((cat) {
                return Tab(
                  child: Row(
                    children: [
                      Icon(cat.icon, size: 18),
                      const SizedBox(width: AppSpacing.sm),
                      Text(cat.label.tr()),
                    ],
                  ),
                );
              }).toList(),
            ),
            Expanded(
              child: Consumer<GamificationProvider>(
                builder: (context, provider, child) {
                  if (provider.isLoadingShop && provider.shopItems.isEmpty) {
                    return const Center(child: LottieLoadingWidget.medium());
                  }

                  if (provider.shopError != null &&
                      provider.shopItems.isEmpty) {
                    return ErrorDisplayWidget.fromMessage(
                      message: provider.shopError!,
                      onRetry: () => provider.loadShopItems(),
                    );
                  }

                  final items = provider.filteredShopItems;

                  if (items.isEmpty) {
                    return Center(
                      child: Column(
                        mainAxisAlignment: MainAxisAlignment.center,
                        children: [
                          Icon(
                            Icons.shopping_bag_outlined,
                            size: 64,
                            color: AppColors.grey400,
                          ),
                          const SizedBox(height: AppSpacing.lg),
                          Text(
                            'shop.noItemsInCategory'.tr(),
                            style: Theme.of(context).textTheme.bodyLarge
                                ?.copyWith(
                                  color: AppColorRoles.textMuted(isDark),
                                ),
                          ),
                        ],
                      ),
                    );
                  }

                  return RefreshIndicator(
                    onRefresh: () async {
                      await provider.loadShopItems();
                      await provider.loadWallet();
                    },
                    child: GridView.builder(
                      padding: const EdgeInsets.all(AppSpacing.lg),
                      gridDelegate: SliverGridDelegateWithMaxCrossAxisExtent(
                        maxCrossAxisExtent: 200,
                        // Taller cards for larger text, so the art keeps room.
                        childAspectRatio:
                            0.56 /
                            (MediaQuery.textScalerOf(context).scale(14) / 14)
                                .clamp(1.0, 1.6),
                        crossAxisSpacing: 12,
                        mainAxisSpacing: 12,
                      ),
                      itemCount: items.length,
                      itemBuilder: (context, index) {
                        final item = items[index];
                        final currentAvatar = context
                            .watch<AuthProvider?>()
                            ?.currentUser
                            ?.avatarUrl;
                        final ownedQty = provider.ownedQuantityOfItem(item.id);
                        final isOwnedAvatar =
                            item.isAvatar && provider.ownsItem(item.id);
                        final isEquippedAvatar =
                            isOwnedAvatar &&
                            currentAvatar != null &&
                            currentAvatar == item.avatarUrl;
                        // Only the highest multiplier applies.
                        final boostBlocked =
                            item.effectType == ShopItemEntity.effectDoubleXP &&
                            provider.activeBoosts.any(
                              (b) =>
                                  b.item.effectType ==
                                  ShopItemEntity.effectDoubleXP,
                            );
                        final canDirectUse =
                            isOwnedAvatar ||
                            gamesUsingPowerUp(item.effectType).isNotEmpty ||
                            const {
                              ShopItemEntity.effectDoubleXP,
                              ShopItemEntity.effectStreakFreeze,
                              // Hint and heart refills are spent inside a lesson.
                            }.contains(item.effectType);

                        return FxNudge(
                          key: ValueKey(item.id),
                          eventId: _rejectedItem == item.id ? _rejectNonce : null,
                          child: ShopItemCard(
                            item: item,
                            description: shopItemDescription(item),
                            userGems: provider.gems,
                            isOwned: isOwnedAvatar,
                            isEquipped: isEquippedAvatar,
                            ownedQuantity: ownedQty,
                            isLoading: _purchasingItemId == item.id,
                            isUsing: _usingItemId == item.id,
                            onPurchase: () => _handlePurchase(item),
                            onUseOwned: canDirectUse && !boostBlocked
                                ? () => _handleUseOwned(item)
                                : null,
                          ),
                        );
                      },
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

class _CategoryTab {
  final String id;
  final String label;
  final IconData icon;

  _CategoryTab(this.id, this.label, this.icon);
}
