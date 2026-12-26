import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/widgets/skeleton_loading.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:lexilingo_app/core/widgets/stat_card.dart';

import '../../../../shared/admin_labels.dart';
import '../../../../shared/widgets/admin_async_body.dart';
import '../../data/system_models.dart';
import '../../data/system_repository.dart';
import '../widgets/system_widgets.dart';

/// Roles and what each may do. Editing permissions stays on the web admin.
class RolesScreen extends StatelessWidget {
  RolesScreen({super.key, SystemRepository? repository})
    : repository = repository ?? SystemRepository();

  final SystemRepository repository;

  @override
  Widget build(BuildContext context) {
    return SystemPage(
      title: 'admin.nav.roles'.tr(),
      body: AdminAsyncBody<List<RoleSummary>>(
        load: repository.roles,
        isEmpty: (r) => r.isEmpty,
        builder: (context, roles) => ListView(
          padding: systemPagePadding,
          physics: const AlwaysScrollableScrollPhysics(),
          children: [
            Text(
              'admin.sys.webOnly'.tr(),
              style: Theme.of(context).textTheme.bodySmall,
            ),
            const SizedBox(height: AppSpacing.md),
            for (final role in roles)
              Padding(
                padding: const EdgeInsets.only(bottom: AppSpacing.md),
                child: _RoleCard(role: role, repository: repository),
              ),
          ],
        ),
      ),
    );
  }
}

class _RoleCard extends StatefulWidget {
  const _RoleCard({required this.role, required this.repository});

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
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Wrap(
                            spacing: AppSpacing.sm,
                            runSpacing: AppSpacing.xs,
                            crossAxisAlignment: WrapCrossAlignment.center,
                            children: [
                              Text(
                                role.name,
                                style: theme.textTheme.titleSmall,
                              ),
                              if (role.isSystem)
                                StatusPill(
                                  label: 'admin.sys.roles.system'.tr(),
                                ),
                            ],
                          ),
                          if (role.description != null)
                            Text(
                              role.description!,
                              style: theme.textTheme.bodySmall,
                            ),
                        ],
                      ),
                    ),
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
                          label: adminLabel(e.key),
                          value: e.value.map(adminLabel).join(', '),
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
