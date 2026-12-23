import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/widgets/app_loader.dart';
import 'package:provider/provider.dart';
import '../../core/navigation/admin_nav.dart';
import '../../core/permissions/admin_permissions.dart';
import '../../features/auth/data/auth_repository.dart';
import '../../features/auth/presentation/auth_provider.dart';
import '../admin_exit_scope.dart';
import 'admin_theme_toggle.dart';
import '../../core/navigation/admin_access.dart';
import 'admin_web_action.dart';

/// Width from which the navigation is a fixed sidebar instead of a drawer.
const adminWideBreakpoint = 768.0;

/// Frame around every admin screen: a drawer on phones, a sidebar from
/// [adminWideBreakpoint]. Navigation comes from [adminNavItems], filtered by
/// the role and the permissions the backend reported.
class AdminShell extends StatelessWidget {
  const AdminShell({super.key, required this.child});

  final Widget child;

  static final _scaffoldKey = GlobalKey<ScaffoldState>();

  static void openDrawer() => _scaffoldKey.currentState?.openDrawer();

  /// An app bar's menu button, or null on wide layouts, where the sidebar is
  /// always there.
  static Widget? menuButton(BuildContext context) =>
      MediaQuery.sizeOf(context).width >= adminWideBreakpoint
      ? null
      : IconButton(
          tooltip: MaterialLocalizations.of(context).openAppDrawerTooltip,
          icon: const Icon(Icons.menu_rounded),
          onPressed: openDrawer,
        );

  @override
  Widget build(BuildContext context) {
    final auth = context.watch<AuthProvider>();
    final permissions = context.watch<AdminPermissions>();
    final location = GoRouterState.of(context).matchedLocation;
    final wide = MediaQuery.sizeOf(context).width >= adminWideBreakpoint;

    // The screen is built only once its permission is known, so it never asks
    // the server for data the role may not read.
    final body = adminAccessPending(location, permissions)
        ? const Center(child: AppLoader())
        : child;

    final nav = _AdminNav(
      auth: auth,
      permissions: permissions,
      location: location,
      onNavigate: (route) {
        if (!wide) Navigator.of(context).pop();
        context.go(route);
      },
    );

    return Scaffold(
      key: _scaffoldKey,
      drawer: wide ? null : Drawer(child: SafeArea(child: nav)),
      resizeToAvoidBottomInset: false,
      bottomNavigationBar:
          wide ||
              MediaQuery.viewInsetsOf(context).bottom > 0 ||
              MediaQuery.sizeOf(context).height < 480
          ? null
          : _MobileDock(location: location),
      body: wide
          ? Row(
              children: [
                SizedBox(
                  width: 264,
                  child: Material(
                    color: Theme.of(context).colorScheme.surface,
                    child: SafeArea(child: nav),
                  ),
                ),
                VerticalDivider(
                  width: 1,
                  color: Theme.of(context).colorScheme.outlineVariant,
                ),
                Expanded(child: body),
              ],
            )
          : body,
    );
  }
}

/// A stable set of frequent destinations, filtered with the same guard as
/// the drawer. The final target opens the complete directory one-handed.
class _MobileDock extends StatelessWidget {
  const _MobileDock({required this.location});
  final String location;

  @override
  Widget build(BuildContext context) {
    final permissions = context.watch<AdminPermissions>();
    final auth = context.watch<AuthProvider>();
    final choices = [
      for (final route in ['/dashboard', '/users', '/curriculum', '/analytics'])
        if (adminMayOpen(
          route,
          isSuperAdmin: auth.isSuperAdmin,
          permissions: permissions,
        ))
          adminNavItemFor(route)!,
    ];
    final theme = Theme.of(context);
    final colors = theme.colorScheme;
    final active = choices.indexWhere((e) => e.route == location);
    final large = MediaQuery.textScalerOf(context).scale(12) > 15;
    return Material(
      color: colors.surface,
      child: SafeArea(
        top: false,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Divider(height: 1, color: colors.outlineVariant),
            Row(
              children: [
                for (var i = 0; i <= choices.length; i++)
                  Expanded(
                    child: Builder(
                      builder: (context) {
                        final more = i == choices.length;
                        final item = more ? null : choices[i];
                        final selected = i == active || (more && active < 0);
                        final label =
                            ('adminDesk.${item?.route.substring(1) ?? 'menu'}')
                                .tr();
                        final color = selected
                            ? colors.onPrimaryContainer
                            : colors.onSurfaceVariant;
                        return Semantics(
                          selected: selected,
                          button: true,
                          child: Tooltip(
                            message: label,
                            child: InkWell(
                              onTap: more
                                  ? AdminShell.openDrawer
                                  : () => context.go(item!.route),
                              child: Padding(
                                padding: const EdgeInsets.symmetric(
                                  vertical: 8,
                                  horizontal: 2,
                                ),
                                child: Column(
                                  mainAxisSize: MainAxisSize.min,
                                  children: [
                                    Container(
                                      padding: const EdgeInsets.symmetric(
                                        horizontal: 13,
                                        vertical: 5,
                                      ),
                                      decoration: BoxDecoration(
                                        color: selected
                                            ? colors.primaryContainer
                                            : null,
                                        borderRadius: BorderRadius.circular(18),
                                      ),
                                      child: Icon(
                                        more
                                            ? Icons.grid_view_rounded
                                            : (selected
                                                  ? item!.activeIcon
                                                  : item!.icon),
                                        size: 22,
                                        color: color,
                                      ),
                                    ),
                                    if (!large)
                                      FittedBox(
                                        fit: BoxFit.scaleDown,
                                        child: Text(
                                          label,
                                          maxLines: 1,
                                          style: theme.textTheme.labelSmall
                                              ?.copyWith(
                                                color: color,
                                                fontWeight: selected
                                                    ? FontWeight.w700
                                                    : FontWeight.w500,
                                              ),
                                        ),
                                      ),
                                  ],
                                ),
                              ),
                            ),
                          ),
                        );
                      },
                    ),
                  ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

class _AdminNav extends StatefulWidget {
  const _AdminNav({
    required this.auth,
    required this.permissions,
    required this.location,
    required this.onNavigate,
  });

  final AuthProvider auth;
  final AdminPermissions permissions;
  final String location;
  final ValueChanged<String> onNavigate;

  @override
  State<_AdminNav> createState() => _AdminNavState();
}

class _AdminNavState extends State<_AdminNav> {
  final _search = TextEditingController();
  final _scroll = ScrollController();
  String _query = '';

  @override
  void dispose() {
    _search.dispose();
    _scroll.dispose();
    super.dispose();
  }

  void _filter(String value) {
    if (_scroll.hasClients) _scroll.jumpTo(0);
    setState(() => _query = value.trim().toLowerCase());
  }

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    final items = adminNavItems
        .where(
          (item) =>
              adminMayOpen(
                item.route,
                isSuperAdmin: widget.auth.isSuperAdmin,
                permissions: widget.permissions,
              ) &&
              [
                item.labelKey.tr(),
                item.group.labelKey.tr(),
                item.route,
              ].any((label) => label.toLowerCase().contains(_query)),
        )
        .toList();
    final compact =
        MediaQuery.viewInsetsOf(context).bottom > 0 ||
        MediaQuery.sizeOf(context).height < 520;
    const footer = [AdminThemeModeSelector(), _ExitTile(), SizedBox(height: 4)];
    return Column(
      children: [
        if (!compact) _Header(auth: widget.auth),
        Padding(
          padding: const EdgeInsets.fromLTRB(12, 8, 12, 10),
          child: TextField(
            controller: _search,
            onChanged: _filter,
            textInputAction: TextInputAction.search,
            onSubmitted: (_) {
              if (items.length == 1) widget.onNavigate(items.single.route);
            },
            decoration: InputDecoration(
              hintText: 'adminDesk.search'.tr(),
              hintMaxLines: 1,
              isDense: true,
              filled: true,
              fillColor: colors.surfaceContainer,
              border: OutlineInputBorder(
                borderRadius: BorderRadius.circular(16),
                borderSide: BorderSide.none,
              ),
              prefixIcon: const Icon(Icons.search_rounded),
              suffixIcon: _query.isEmpty
                  ? null
                  : IconButton(
                      tooltip: MaterialLocalizations.of(
                        context,
                      ).clearButtonTooltip,
                      icon: const Icon(Icons.close),
                      onPressed: () {
                        _search.clear();
                        _filter('');
                      },
                    ),
            ),
          ),
        ),
        if (widget.permissions.status == AdminPermissionsStatus.failed)
          _PermissionsBanner(onRetry: widget.permissions.load),
        Expanded(
          child: ListView(
            controller: _scroll,
            keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
            padding: const EdgeInsets.only(bottom: 8),
            children: [
              if (items.isEmpty)
                Padding(
                  padding: const EdgeInsets.all(20),
                  child: Text('common.noData'.tr()),
                ),
              for (final group in AdminNavGroup.values)
                if (items.any((i) => i.group == group)) ...[
                  _GroupLabel(group.labelKey.tr()),
                  for (final item in items.where((i) => i.group == group))
                    _NavTile(
                      item: item,
                      active: adminNavItemFor(widget.location) == item,
                      onTap: () => widget.onNavigate(item.route),
                    ),
                ],
              if (compact) ...footer,
            ],
          ),
        ),
        if (!compact) ...[
          Divider(height: 1, color: colors.outlineVariant),
          ...footer,
        ],
      ],
    );
  }
}

class _Header extends StatelessWidget {
  const _Header({required this.auth});

  final AuthProvider auth;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final AdminUser? user = auth.user;
    final name = user?.displayName ?? '';

    return Padding(
      padding: const EdgeInsets.all(AppSpacing.lg),
      child: Row(
        children: [
          AdminUserAvatar(
            avatarUrl: user?.avatarUrl,
            displayName: name,
            radius: 20,
          ),
          const SizedBox(width: AppSpacing.md),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  name.isEmpty ? 'Admin' : name,
                  style: theme.textTheme.titleSmall,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
                Text(
                  user?.email ?? '',
                  style: theme.textTheme.bodySmall?.copyWith(
                    color: scheme.onSurfaceVariant,
                  ),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
                const SizedBox(height: AppSpacing.xs),
                Container(
                  padding: const EdgeInsets.symmetric(
                    horizontal: AppSpacing.sm,
                    vertical: 2,
                  ),
                  decoration: BoxDecoration(
                    color: auth.isSuperAdmin
                        ? scheme.primary
                        : scheme.primaryContainer,
                    borderRadius: AppRadius.smAll,
                  ),
                  child: Text(
                    (auth.isSuperAdmin
                            ? 'admin.shell.roleSuper'
                            : 'admin.shell.roleAdmin')
                        .tr(),
                    style: theme.textTheme.labelSmall?.copyWith(
                      color: auth.isSuperAdmin
                          ? scheme.onPrimary
                          : scheme.onPrimaryContainer,
                    ),
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _GroupLabel extends StatelessWidget {
  const _GroupLabel(this.label);

  final String label;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Padding(
      padding: const EdgeInsets.fromLTRB(
        AppSpacing.xl,
        AppSpacing.md,
        AppSpacing.xl,
        AppSpacing.xs,
      ),
      child: Text(
        label,
        style: theme.textTheme.labelSmall?.copyWith(
          color: theme.colorScheme.onSurfaceVariant,
          letterSpacing: 0.8,
        ),
      ),
    );
  }
}

class _NavTile extends StatelessWidget {
  const _NavTile({
    required this.item,
    required this.active,
    required this.onTap,
  });

  final AdminNavItem item;
  final bool active;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final color = active ? scheme.onPrimaryContainer : scheme.onSurface;
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: AppSpacing.sm),
      child: Material(
        color: active
            ? scheme.primary.withValues(alpha: 0.12)
            : Colors.transparent,
        borderRadius: AppRadius.mdAll,
        child: InkWell(
          onTap: onTap,
          borderRadius: AppRadius.mdAll,
          child: ConstrainedBox(
            constraints: const BoxConstraints(minHeight: 48),
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: AppSpacing.md),
              child: Row(
                children: [
                  Container(
                    width: 28,
                    height: 28,
                    decoration: BoxDecoration(
                      color: active
                          ? scheme.primary.withValues(alpha: 0.14)
                          : scheme.surfaceContainer,
                      borderRadius: AppRadius.smAll,
                    ),
                    alignment: Alignment.center,
                    child: Icon(
                      active ? item.activeIcon : item.icon,
                      size: 17,
                      color: active ? scheme.primary : scheme.onSurfaceVariant,
                    ),
                  ),
                  const SizedBox(width: AppSpacing.md),
                  Expanded(
                    child: Text(
                      item.labelKey.tr(),
                      style: theme.textTheme.bodyMedium?.copyWith(
                        color: color,
                        fontWeight: active ? FontWeight.w700 : FontWeight.w500,
                      ),
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
                  if (adminWebPaths.containsKey(item.route))
                    AdminWebAction(route: item.route),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class _PermissionsBanner extends StatelessWidget {
  const _PermissionsBanner({required this.onRetry});

  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    final status = context.status;
    final theme = Theme.of(context);
    return Container(
      margin: const EdgeInsets.all(AppSpacing.sm),
      padding: const EdgeInsets.all(AppSpacing.md),
      decoration: BoxDecoration(
        color: status.warningContainer,
        borderRadius: AppRadius.mdAll,
      ),
      child: Row(
        children: [
          Expanded(
            child: Text(
              'admin.shell.permissionsFailed'.tr(),
              style: theme.textTheme.bodySmall?.copyWith(
                color: status.onWarningContainer,
              ),
            ),
          ),
          TextButton(onPressed: onRetry, child: Text('common.retry'.tr())),
        ],
      ),
    );
  }
}

class _ExitTile extends StatelessWidget {
  const _ExitTile();

  @override
  Widget build(BuildContext context) {
    final color = Theme.of(context).colorScheme.onSurfaceVariant;
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: AppSpacing.sm),
      child: InkWell(
        borderRadius: AppRadius.mdAll,
        onTap: () {
          final exit = AdminExitScope.maybeOf(context)?.onExit;
          final scaffold = Scaffold.maybeOf(context);
          if (scaffold != null && scaffold.isDrawerOpen) {
            Navigator.of(context).pop();
          }
          exit?.call();
        },
        child: ConstrainedBox(
          constraints: const BoxConstraints(minHeight: 48),
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: AppSpacing.md),
            child: Row(
              children: [
                Icon(Icons.exit_to_app_rounded, size: 20, color: color),
                const SizedBox(width: AppSpacing.md),
                Expanded(
                  child: Text(
                    'admin.shell.exit'.tr(),
                    style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                      color: color,
                      fontWeight: FontWeight.w600,
                    ),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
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
