import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/widgets/empty_state_widget.dart';
import 'package:lexilingo_app/core/widgets/filter_chip_bar.dart';
import 'package:provider/provider.dart';
import '../../../core/network/admin_api_error.dart';
import '../../../core/permissions/admin_permissions.dart';
import '../../../shared/admin_labels.dart';
import '../../../shared/widgets/admin_shell.dart';
import '../../../shared/widgets/growth_form.dart';
import '../../../shared/widgets/growth_state_body.dart';
import '../data/gamification_repository.dart';
import 'achievement_form.dart';
import 'shop_form.dart';
import 'package:lexilingo_app/core/ui/app_notifier.dart';

class AchievementsShopScreen extends StatefulWidget {
  const AchievementsShopScreen({
    super.key,
    this.repository,
    this.startShop = false,
  });
  final bool startShop;

  final GamificationRepository? repository;

  @override
  State<AchievementsShopScreen> createState() => _AchievementsShopScreenState();
}

class _AchievementsShopScreenState extends State<AchievementsShopScreen> {
  late final GamificationRepository _repo =
      widget.repository ?? GamificationRepository();
  List<AchievementItem> _achievements = const [];
  List<ShopItem> _shop = const [];
  String? _category;
  final _requests = <bool, int>{};
  final _loading = <bool>{};
  final _errors = <bool, Object>{};
  List<bool> _tabs = const [];

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final permissions = context.watch<AdminPermissions>();
    final next = [
      if (permissions.can('achievements:read')) false,
      if (permissions.can('shop:read')) true,
    ];
    final added = next.where((tab) => !_tabs.contains(tab)).toList();
    for (final removed in _tabs.where((tab) => !next.contains(tab))) {
      _requests[removed] = (_requests[removed] ?? 0) + 1;
      _loading.remove(removed);
      _errors.remove(removed);
    }
    _tabs = next;
    if (!next.contains(false)) _achievements = const [];
    if (!next.contains(true)) _shop = const [];
    for (final tab in added) {
      _fetch(tab);
    }
  }

  Future<void> _load() async {
    await Future.wait(_tabs.map(_fetch));
  }

  Future<void> _fetch(bool shop) async {
    if (!_loading.add(shop)) return;
    final request = _requests[shop] = (_requests[shop] ?? 0) + 1;
    bool current() => mounted && _requests[shop] == request;
    setState(() => _errors.remove(shop));
    try {
      if (shop) {
        final list = await _repo.listShop();
        if (current()) _shop = list;
      } else {
        final list = await _repo.listAchievements();
        if (current()) _achievements = list;
      }
    } catch (e) {
      if (current()) _errors[shop] = e;
    } finally {
      if (current()) setState(() => _loading.remove(shop));
    }
  }

  Future<void> _write(Future<void> Function() action) async {
    try {
      await action();
      if (mounted) await _load();
    } catch (e) {
      final api = AdminApiError.from(e);
      if (!mounted) return;
      AppNotifier.local(
        context,
        AppNoticeKind.error,
        api.isForbidden
            ? api.message.resolve()
            : 'adminGrowth.common.actionFailed'.tr(),
      );
    }
  }

  Future<void> _openAchievementForm([AchievementItem? item]) async {
    final saved = await showModalBottomSheet<bool>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      builder: (_) => AchievementForm(
        item: item,
        repository: _repo,
        canSave: () {
          if (!mounted) return false;
          final p = context.read<AdminPermissions>();
          return p.can('achievements:read') &&
              p.can(
                item == null ? 'achievements:create' : 'achievements:update',
              );
        },
      ),
    );
    if (mounted && saved == true) await _load();
  }

  Future<void> _openShopForm([ShopItem? item]) async {
    final saved = await showModalBottomSheet<bool>(
      context: context,
      isScrollControlled: true,
      useSafeArea: true,
      builder: (_) => ShopForm(
        item: item,
        repository: _repo,
        canSave: () {
          if (!mounted) return false;
          final p = context.read<AdminPermissions>();
          return p.can('shop:read') &&
              p.can(item == null ? 'shop:create' : 'shop:update');
        },
      ),
    );
    if (mounted && saved == true) await _load();
  }

  @override
  Widget build(BuildContext context) {
    final perms = context.watch<AdminPermissions>();
    if (_tabs.isEmpty) return const SizedBox.shrink();
    return DefaultTabController(
      key: ValueKey((_tabs.length, _tabs.first, widget.startShop)),
      initialIndex: widget.startShop ? _tabs.length - 1 : 0,
      length: _tabs.length,
      child: Scaffold(
        appBar: AppBar(
          leading: AdminShell.menuButton(context),
          title: Text('adminGrowth.gamify.title'.tr()),
          actions: [
            IconButton(
              onPressed: _load,
              tooltip: 'adminGrowth.common.refresh'.tr(),
              icon: const Icon(Icons.refresh_outlined),
            ),
          ],
          bottom: TabBar(
            tabs: [
              if (_tabs.contains(false))
                Tab(text: 'adminGrowth.gamify.tabAchievements'.tr()),
              if (_tabs.contains(true))
                Tab(text: 'adminGrowth.gamify.tabShop'.tr()),
            ],
          ),
        ),
        body: TabBarView(
          children: [
            if (_tabs.contains(false))
              _tab(
                false,
                hasData: _achievements.isNotEmpty,
                child: _achievementsList(perms),
              ),
            if (_tabs.contains(true))
              _tab(true, hasData: _shop.isNotEmpty, child: _shopList(perms)),
          ],
        ),
      ),
    );
  }

  Widget _tab(bool shop, {required bool hasData, required Widget child}) =>
      RefreshIndicator(
        onRefresh: () => _fetch(shop),
        child: GrowthStateBody(
          isLoading: _loading.contains(shop),
          hasData:
              hasData ||
              (!_loading.contains(shop) && !_errors.containsKey(shop)),
          error: _errors[shop],
          onRetry: () => _fetch(shop),
          builder: (_) => child,
        ),
      );

  Widget _achievementsList(AdminPermissions perms) {
    final items = _category == null
        ? _achievements
        : _achievements.where((a) => a.category == _category).toList();
    final canCreate = perms.can('achievements:create');
    final canUpdate = perms.can('achievements:update');
    return CustomScrollView(
      physics: const AlwaysScrollableScrollPhysics(),
      slivers: [
        SliverToBoxAdapter(
          child: Padding(
            padding: const EdgeInsets.only(top: AppSpacing.md),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                FilterChipBar<String>(
                  allowClear: true,
                  selected: _category,
                  onSelected: (v) => setState(() => _category = v),
                  options: [
                    for (final c in achievementCategories)
                      FilterOption(value: c, label: adminLabel(c)),
                  ],
                ),
                if (canCreate)
                  Padding(
                    padding: const EdgeInsets.fromLTRB(
                      AppSpacing.lg,
                      AppSpacing.sm,
                      AppSpacing.lg,
                      0,
                    ),
                    child: Align(
                      alignment: Alignment.centerRight,
                      child: FilledButton.icon(
                        style: FilledButton.styleFrom(
                          minimumSize: const Size(kMinTapTarget, kMinTapTarget),
                        ),
                        onPressed: () => _openAchievementForm(),
                        icon: const Icon(Icons.add),
                        label: Text('adminGrowth.gamify.new'.tr()),
                      ),
                    ),
                  ),
              ],
            ),
          ),
        ),
        if (items.isEmpty)
          SliverFillRemaining(
            hasScrollBody: false,
            child: EmptyStateWidget(
              icon: Icons.military_tech_outlined,
              title: 'adminGrowth.gamify.emptyAchievements'.tr(),
            ),
          )
        else
          SliverPadding(
            padding: const EdgeInsets.all(AppSpacing.lg),
            sliver: SliverList.separated(
              itemCount: items.length,
              separatorBuilder: (_, __) =>
                  const SizedBox(height: AppSpacing.md),
              itemBuilder: (_, i) => AchievementCard(
                item: items[i],
                onTap: canUpdate ? () => _openAchievementForm(items[i]) : null,
                onToggle: canUpdate
                    ? () => _write(
                        () => _repo.setHidden(items[i].id, !items[i].isHidden),
                      )
                    : null,
              ),
            ),
          ),
        const SliverToBoxAdapter(
          child: GrowthWebOnlyNote(route: '/achievements'),
        ),
      ],
    );
  }

  Widget _shopList(AdminPermissions perms) {
    final canCreate = perms.can('shop:create');
    final canUpdate = perms.can('shop:update');
    return CustomScrollView(
      physics: const AlwaysScrollableScrollPhysics(),
      slivers: [
        SliverToBoxAdapter(
          child: Padding(
            padding: const EdgeInsets.fromLTRB(
              AppSpacing.lg,
              AppSpacing.lg,
              AppSpacing.lg,
              AppSpacing.sm,
            ),
            child: Row(
              children: [
                Expanded(
                  child: Text(
                    'adminGrowth.gamify.inventoryCount'.tr(
                      args: ['${_shop.length}'],
                    ),
                    style: Theme.of(context).textTheme.bodyLarge?.copyWith(
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                ),
                if (canCreate)
                  FilledButton.icon(
                    style: FilledButton.styleFrom(
                      minimumSize: const Size(kMinTapTarget, kMinTapTarget),
                    ),
                    onPressed: () => _openShopForm(),
                    icon: const Icon(Icons.add),
                    label: Text('adminGrowth.gamify.newItem'.tr()),
                  ),
              ],
            ),
          ),
        ),
        if (_shop.isEmpty)
          SliverFillRemaining(
            hasScrollBody: false,
            child: EmptyStateWidget(
              icon: Icons.storefront_outlined,
              title: 'adminGrowth.gamify.emptyShop'.tr(),
            ),
          )
        else
          SliverPadding(
            padding: const EdgeInsets.all(AppSpacing.lg),
            sliver: SliverList.separated(
              itemCount: _shop.length,
              separatorBuilder: (_, __) =>
                  const SizedBox(height: AppSpacing.md),
              itemBuilder: (_, i) => ShopCard(
                item: _shop[i],
                onTap: canUpdate ? () => _openShopForm(_shop[i]) : null,
                onToggle: canUpdate
                    ? () => _write(
                        () => _repo.setAvailable(
                          _shop[i].id,
                          !_shop[i].isAvailable,
                        ),
                      )
                    : null,
              ),
            ),
          ),
        const SliverToBoxAdapter(child: GrowthWebOnlyNote(route: '/shop')),
      ],
    );
  }
}

class _CardShell extends StatelessWidget {
  const _CardShell({required this.child, this.onTap});
  final Widget child;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Material(
      color: scheme.surface,
      borderRadius: AppRadius.lgAll,
      child: InkWell(
        onTap: onTap,
        borderRadius: AppRadius.lgAll,
        child: Padding(
          padding: const EdgeInsets.all(AppSpacing.lg),
          child: child,
        ),
      ),
    );
  }
}

class _RemoteIcon extends StatelessWidget {
  const _RemoteIcon({required this.url, required this.fallback});
  final String url;
  final IconData fallback;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final icon = Icon(fallback, color: scheme.primary);
    return Container(
      width: 52,
      height: 52,
      decoration: BoxDecoration(
        color: scheme.primaryContainer,
        borderRadius: AppRadius.mdAll,
      ),
      child: url.startsWith('http')
          ? Image.network(
              url,
              fit: BoxFit.contain,
              errorBuilder: (_, __, ___) => icon,
            )
          : icon,
    );
  }
}

class AchievementCard extends StatelessWidget {
  const AchievementCard({
    super.key,
    required this.item,
    this.onTap,
    this.onToggle,
  });

  final AchievementItem item;
  final VoidCallback? onTap;
  final VoidCallback? onToggle;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return _CardShell(
      onTap: onTap,
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          _RemoteIcon(url: item.badgeIcon, fallback: Icons.military_tech),
          const SizedBox(width: AppSpacing.md),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  item.name,
                  style: theme.textTheme.bodyLarge?.copyWith(
                    fontWeight: FontWeight.w700,
                  ),
                ),
                Text(
                  item.description,
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  style: theme.textTheme.bodyMedium?.copyWith(
                    color: theme.colorScheme.onSurfaceVariant,
                  ),
                ),
                const SizedBox(height: AppSpacing.sm),
                Wrap(
                  spacing: AppSpacing.xs + 2,
                  runSpacing: AppSpacing.xs + 2,
                  children: [
                    GrowthChip(
                      item.category.isEmpty ? '—' : adminLabel(item.category),
                    ),
                    GrowthChip(adminLabel(item.rarity)),
                    GrowthChip(
                      '${adminLabel(item.conditionType)} ≥ ${item.conditionValue}',
                    ),
                    GrowthChip(
                      'adminGrowth.gamify.rewardChip'.tr(
                        args: ['${item.xpReward}', '${item.gemsReward}'],
                      ),
                    ),
                  ],
                ),
              ],
            ),
          ),
          Semantics(
            label: item.isHidden
                ? 'adminGrowth.gamify.hidden'.tr()
                : 'adminGrowth.common.active'.tr(),
            child: Switch(
              value: !item.isHidden,
              onChanged: onToggle == null ? null : (_) => onToggle!(),
            ),
          ),
        ],
      ),
    );
  }
}

class ShopCard extends StatelessWidget {
  const ShopCard({super.key, required this.item, this.onTap, this.onToggle});

  final ShopItem item;
  final VoidCallback? onTap;
  final VoidCallback? onToggle;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return _CardShell(
      onTap: onTap,
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          _RemoteIcon(url: item.iconUrl, fallback: Icons.shopping_bag_outlined),
          const SizedBox(width: AppSpacing.md),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  item.name,
                  style: theme.textTheme.bodyLarge?.copyWith(
                    fontWeight: FontWeight.w700,
                  ),
                ),
                Text(
                  item.description,
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  style: theme.textTheme.bodyMedium?.copyWith(
                    color: theme.colorScheme.onSurfaceVariant,
                  ),
                ),
                const SizedBox(height: AppSpacing.sm),
                Wrap(
                  spacing: AppSpacing.xs + 2,
                  runSpacing: AppSpacing.xs + 2,
                  children: [
                    GrowthChip(
                      item.itemType.isEmpty ? '—' : adminLabel(item.itemType),
                    ),
                    GrowthChip(
                      'adminGrowth.gamify.gemsChip'.tr(
                        args: ['${item.priceGems}'],
                      ),
                    ),
                    GrowthChip(
                      item.stock == null
                          ? 'adminGrowth.gamify.unlimitedStock'.tr()
                          : 'adminGrowth.gamify.inStock'.tr(
                              args: ['${item.stock}'],
                            ),
                    ),
                  ],
                ),
              ],
            ),
          ),
          Semantics(
            label: 'adminGrowth.gamify.available'.tr(),
            child: Switch(
              value: item.isAvailable,
              onChanged: onToggle == null ? null : (_) => onToggle!(),
            ),
          ),
        ],
      ),
    );
  }
}
