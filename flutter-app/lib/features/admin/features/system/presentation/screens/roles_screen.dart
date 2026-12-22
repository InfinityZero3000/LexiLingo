import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/widgets/skeleton_loading.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/widgets/stat_card.dart';

import '../../../../shared/widgets/admin_async_body.dart';
import '../../data/system_models.dart';
import '../../data/system_repository.dart';
import '../widgets/system_widgets.dart';

import '../widgets/system_actions.dart';

class RolesScreen extends StatefulWidget {
  RolesScreen({super.key, SystemRepository? repository})
    : repository = repository ?? SystemRepository();

  final SystemRepository repository;

  @override
  State<RolesScreen> createState() => _RolesScreenState();
}

class _RolesScreenState extends State<RolesScreen> {
  final _body = GlobalKey<AdminAsyncBodyState<List<RoleSummary>>>();
  @override
  Widget build(BuildContext context) {
    final repository = widget.repository;
    Widget action(String mode, [RoleSummary? role]) => SystemAction(
      mode: mode,
      repository: repository,
      role: role,
      onSaved: () => _body.currentState?.reload(),
    );
    return SystemPage(
      title: 'admin.nav.roles'.tr(),
      body: AdminAsyncBody<List<RoleSummary>>(
        key: _body,
        load: repository.roles,
        isEmpty: (r) => r.isEmpty,
        empty: Center(child: Text('common.noData'.tr())),
        builder: (context, roles) => ListView(
          padding: systemPagePadding,
          physics: const AlwaysScrollableScrollPhysics(),
          children: [
            action('newRole'),
            const SizedBox(height: AppSpacing.md),
            for (final role in roles)
              Padding(
                padding: const EdgeInsets.only(bottom: AppSpacing.md),
                child: Column(
                  children: [
                    _RoleCard(
                      key: ValueKey(role.slug),
                      role: role,
                      repository: repository,
                    ),
                    Wrap(
                      children: [
                        if (role.level == 1) action('permissions', role),
                        if (!role.isSystem && role.level == 1)
                          action('deleteRole', role),
                      ],
                    ),
                  ],
                ),
              ),
          ],
        ),
      ),
    );
  }
}

class _RoleCard extends StatefulWidget {
  const _RoleCard({super.key, required this.role, required this.repository});

  final RoleSummary role;
  final SystemRepository repository;

  @override
  State<_RoleCard> createState() => _RoleCardState();
}

class _RoleCardState extends State<_RoleCard> {
  bool _open = false;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final role = widget.role;
    return Container(
      decoration: BoxDecoration(
        color: theme.colorScheme.surface,
        borderRadius: AppRadius.lgAll,
      ),
      child: Column(
        children: [
          InkWell(
            borderRadius: AppRadius.lgAll,
            onTap: () => setState(() => _open = !_open),
            child: ConstrainedBox(
              constraints: const BoxConstraints(minHeight: kMinTapTarget),
              child: Padding(
                padding: const EdgeInsets.all(AppSpacing.lg),
                child: Row(
                  children: [
                    Expanded(
                      flex: 3,
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(role.name, style: theme.textTheme.titleSmall),
                          if (role.description != null)
                            Text(
                              role.description!,
                              style: theme.textTheme.bodySmall,
                            ),
                        ],
                      ),
                    ),
                    if (role.isSystem) ...[
                      const SizedBox(width: AppSpacing.sm),
                      Flexible(
                        child: StatusPill(label: 'admin.sys.roles.system'.tr()),
                      ),
                    ],
                    Icon(_open ? Icons.expand_less : Icons.expand_more),
                  ],
                ),
              ),
            ),
          ),
          if (_open)
            Padding(
              padding: const EdgeInsets.fromLTRB(
                AppSpacing.lg,
                0,
                AppSpacing.lg,
                AppSpacing.lg,
              ),
              child: FutureBuilder<RolePermissions>(
                future: widget.repository.rolePermissions(role.slug),
                builder: (context, snap) {
                  if (snap.connectionState != ConnectionState.done) {
                    return Column(
                      children: [
                        for (var i = 0; i < 4; i++)
                          const Padding(
                            padding: EdgeInsets.symmetric(
                              vertical: AppSpacing.xs,
                            ),
                            child: Row(
                              mainAxisAlignment: MainAxisAlignment.spaceBetween,
                              children: [
                                SkeletonLine(width: 96),
                                SkeletonLine(width: 128),
                              ],
                            ),
                          ),
                      ],
                    );
                  }
                  if (snap.hasError) {
                    return Text('common.error'.tr());
                  }
                  final byResource = snap.data!.byResource;
                  if (byResource.isEmpty) {
                    return Text('common.noData'.tr());
                  }
                  return Column(
                    children: [
                      for (final e in byResource.entries)
                        KeyValueRow(
                          label: humanizeKey(e.key),
                          value: e.value.join(', '),
                        ),
                    ],
                  );
                },
              ),
            ),
        ],
      ),
    );
  }
}
