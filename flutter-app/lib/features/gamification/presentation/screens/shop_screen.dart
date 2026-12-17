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
import 'package:lexilingo_app/features/gamification/presentation/widgets/boost_purchase_animation.dart';
import 'package:lexilingo_app/features/games/domain/game_powerups.dart';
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

  Future<void> _handlePurchase(ShopItemEntity item) async {
    if (_purchasingItemId != null) return;
    final provider = context.read<GamificationProvider>();

    if (provider.wallet == null) await provider.loadWallet();
    if (!mounted) return;
    if (provider.wallet == null) {
      AppNotifier.error('errors.loadFailed'.tr());
      return;
    }

    // Check if can afford
    if (provider.gems < item.priceGems) {
      _showNotEnoughGemsDialog();
      return;
    }

    // Pick quantity & confirm (multi-buy dialog)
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
      if (item.category == ShopItemEntity.categoryBoosts) {
        await BoostPurchaseAnimation.show(
          context,
          item: item,
          onComplete: () {},
        );
        if (!mounted) return;
      }
      _showPurchaseSuccess(item, quantity);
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

  void _showPurchaseSuccess(ShopItemEntity item, int quantity) {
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
                color: AppColors.greenSuccessBright.withValues(alpha: 0.2),
                shape: BoxShape.circle,
              ),
              child: const Icon(
                Icons.check_circle,
                color: AppColors.greenSuccessBright,
                size: 48,
              ),
            ),
            const SizedBox(height: AppSpacing.lg),
            Text(
              'shop.purchaseSuccessful'.tr(),
              style: Theme.of(
                context,
              ).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.bold),
            ),
            const SizedBox(height: AppSpacing.sm),
            Text(
              (quantity > 1
                  ? 'shop.addedManyToInventory'.tr(
                      namedArgs: {'name': item.name, 'count': '$quantity'},
                    )
                  : 'shop.addedToInventory'.tr(namedArgs: {'name': item.name})),
              style: TextStyle(color: AppColorRoles.textMuted(isDark)),
              textAlign: TextAlign.center,
            ),
          ],
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context),
            child: Text('shop.great'.tr()),
          ),
          if (item.isAvatar)
            FilledButton(
              onPressed: () async {
                final navigator = Navigator.of(context);
                final avatarUrl = await this.context
                    .read<GamificationProvider>()
                    .equipAvatar(item.id);
                if (!mounted) return;
                if (avatarUrl != null) {
                  await this.context.read<AuthProvider>().refreshCurrentUser();
                  if (!mounted) return;
                  navigator.pop();
                  AppNotifier.success('shop.avatarEquipped'.tr());
                } else {
                  AppNotifier.error('shop.avatarEquipFailed'.tr());
                }
              },
              style: FilledButton.styleFrom(
                minimumSize: const Size(kMinTapTarget, kMinTapTarget),
                backgroundColor: primaryColor,
                foregroundColor: AppColors.surfaceLight,
              ),
              child: Text('shop.equipNow'.tr()),
            ),
          if (gamesUsingPowerUp(item.effectType).isNotEmpty)
            FilledButton(
              onPressed: () {
                Navigator.pop(context);
                Navigator.of(this.context).pushNamed('/games');
              },
              child: Text('shop.openGames'.tr()),
            ),
          if (item.effectType == ShopItemEntity.effectDoubleXP ||
              item.effectType == ShopItemEntity.effectStreakFreeze)
            FilledButton(
              onPressed: () {
                Navigator.pop(context);
                _showInventory();
              },
              child: Text('shop.inventoryTitle'.tr()),
            ),
        ],
      ),
    );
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

    setState(() => _usingItemId = item.id);
    final used = await provider.useItem(entry.id);
    if (!mounted) return;
    setState(() => _usingItemId = null);
    if (used) {
      AppNotifier.success('shop.inventoryUsed'.tr());
    } else {
      AppNotifier.error('games.powerUpFailed'.tr());
    }
  }

  void _showInventory() {
    context.read<GamificationProvider>().loadInventory();
    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      builder: (_) => const ShopInventorySheet(),
    );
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
                foregroundColor: AppColors.surfaceLight,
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
              return Padding(
                padding: const EdgeInsets.only(right: AppSpacing.xs),
                child: TextButton.icon(
                  onPressed: _showInventory,
                  style: TextButton.styleFrom(
                    padding: const EdgeInsets.symmetric(
                      horizontal: AppSpacing.sm,
                      vertical: AppSpacing.xs,
                    ),
                    shape: RoundedRectangleBorder(
                      borderRadius: AppRadius.pillAll,
                    ),
                  ),
                  icon: Badge(
                    isLabelVisible: count > 0,
                    label: Text('$count'),
                    child: const Icon(Icons.inventory_2_outlined, size: 20),
                  ),
                  label: Text(
                    'shop.inventoryTitle'.tr(),
                    style: Theme.of(context).textTheme.labelMedium?.copyWith(
                      fontWeight: FontWeight.w700,
                      color: primaryColor,
                    ),
                  ),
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
                      gridDelegate:
                          const SliverGridDelegateWithMaxCrossAxisExtent(
                            maxCrossAxisExtent: 200,
                            childAspectRatio: 0.62,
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
                        final canDirectUse =
                            isOwnedAvatar ||
                            gamesUsingPowerUp(item.effectType).isNotEmpty ||
                            const {
                              ShopItemEntity.effectDoubleXP,
                              ShopItemEntity.effectStreakFreeze,
                              ShopItemEntity.effectHintRefill,
                              ShopItemEntity.effectHeartRefill,
                            }.contains(item.effectType);

                        return ShopItemCard(
                          item: item,
                          description: shopItemDescription(item),
                          userGems: provider.gems,
                          isOwned: isOwnedAvatar,
                          isEquipped: isEquippedAvatar,
                          ownedQuantity: ownedQty,
                          isLoading: _purchasingItemId == item.id,
                          isUsing: _usingItemId == item.id,
                          onPurchase: () => _handlePurchase(item),
                          onUseOwned: canDirectUse
                              ? () => _handleUseOwned(item)
                              : null,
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
