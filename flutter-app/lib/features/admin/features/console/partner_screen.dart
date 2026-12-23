import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:provider/provider.dart';
import '../../core/network/api_client.dart';
import '../../shared/widgets/admin_async_body.dart';
import '../../shared/widgets/admin_page.dart';
import '../../shared/widgets/admin_web_only_tile.dart';
import '../auth/presentation/auth_provider.dart';
import 'console_widgets.dart';

/// Which partner keys exist. Issuing and revoking them is web only.
class PartnerScreen extends StatefulWidget {
  const PartnerScreen({super.key, this.api});
  final ApiClient? api;
  @override
  State<PartnerScreen> createState() => _PartnerState();
}

class _PartnerState extends State<PartnerScreen> {
  static const _base = '/admin/partner-keys';
  ApiClient get _api => widget.api ?? ApiClient.instance;
  int _revision = 0;
  @override
  Widget build(BuildContext context) {
    final auth = context.watch<AuthProvider>();
    if (!auth.isAuthenticated || !auth.isSuperAdmin) {
      return const SizedBox.shrink();
    }
    return AdminPage(
      title: 'adminDesk.partners'.tr(),
      actions: [
        IconButton(
          onPressed: () => setState(() => _revision++),
          icon: const Icon(Icons.refresh),
          tooltip: 'adminGrowth.common.refresh'.tr(),
        ),
      ],
      body: AdminAsyncBody<List<RecordMap>>(
        key: ValueKey(_revision),
        load: () async {
          final rows = await _api.getData(_base) as List;
          return [
            for (final r in rows.whereType<Map>())
              {
                for (final k in [
                  'id',
                  'owner',
                  'key_id',
                  'scope',
                  'status',
                  'expires_at',
                  'created_at',
                  'revoked_at',
                ])
                  k: r[k],
              },
          ];
        },
        builder: (_, rows) => ListView.builder(
          physics: const AlwaysScrollableScrollPhysics(),
          padding: const EdgeInsets.fromLTRB(16, 14, 16, 100),
          itemCount: rows.isEmpty ? 2 : rows.length + 1,
          itemBuilder: (context, index) {
            if (index == 0) {
              return const Padding(
                padding: EdgeInsets.only(bottom: AppSpacing.md),
                child: AdminWebOnlyTile(messageKey: 'admin.sys.webOnly'),
              );
            }
            if (rows.isEmpty) return Text('common.noData'.tr());
            final row = rows[index - 1];
            final active = row['status'] == 'active';
            return Card(
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        Icon(
                          active ? Icons.key_rounded : Icons.key_off_rounded,
                        ),
                        const SizedBox(width: 10),
                        Expanded(
                          child: Text(
                            row['owner'] ?? '—',
                            style: Theme.of(context).textTheme.titleMedium,
                          ),
                        ),
                      ],
                    ),
                    const SizedBox(height: 8),
                    SelectableText('${row['key_id']} · ${row['scope']}'),
                    Text("adminDesk.${row['status']}".tr()),
                    for (final k in ['created_at', 'expires_at', 'revoked_at'])
                      if (row[k] != null)
                        Text("${('adminDesk.$k').tr()} · ${row[k]}"),
                  ],
                ),
              ),
            );
          },
        ),
      ),
    );
  }
}
