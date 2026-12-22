import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import '../../core/network/api_client.dart';
import '../../shared/widgets/admin_async_body.dart';
import '../../shared/widgets/admin_page.dart';
import '../auth/presentation/auth_provider.dart';
import 'console_widgets.dart';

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
  String? get _actor => context.read<AuthProvider>().user?.id;
  bool get _allowed =>
      context.read<AuthProvider>().isAuthenticated &&
      context.read<AuthProvider>().isSuperAdmin;
  Future<void> _create() async {
    final actor = _actor;
    String? secret;
    final ok = await deskAction(
      context,
      title: 'adminDesk.issue'.tr(),
      subject: 'adminDesk.once'.tr(),
      fields: const [
        DeskField('owner', minLength: 2, maxLength: 255),
        DeskField(
          'expires_in_days',
          optional: true,
          number: true,
          min: 1,
          max: 730,
        ),
      ],
      submit: (values) async {
        if (!mounted || actor == null || actor != _actor || !_allowed) {
          throw DeskProblem('adminDesk.denied'.tr());
        }
        final body = await _api.post(_base, data: values);
        secret = body['data']?['key'] as String?;
      },
    );
    if (!ok || !mounted || actor != _actor || !_allowed) return;
    setState(() => _revision++);
    // Only the creation dialog receives the raw value. Never store it in
    // list state, navigation arguments, logs or persistent storage.
    await showDialog<void>(
      context: context,
      barrierDismissible: false,
      builder: (dialog) => AlertDialog(
        title: Text('adminDesk.once'.tr()),
        content: SingleChildScrollView(
          child: SelectableText(secret ?? 'adminDesk.missingKey'.tr()),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialog),
            child: Text(MaterialLocalizations.of(dialog).closeButtonLabel),
          ),
        ],
      ),
    );
    secret = null;
  }

  Future<void> _revoke(RecordMap row) async {
    final actor = _actor;
    final id = row['id'];
    if (id is! String || id.isEmpty || row['status'] != 'active') return;
    final ok = await deskAction(
      context,
      title: 'adminDesk.revoke'.tr(),
      subject: '${row['owner']} · ${row['key_id']}',
      danger: true,
      confirm: row['key_id'] as String,
      submit: (_) async {
        if (!mounted || actor == null || actor != _actor || !_allowed) {
          throw DeskProblem('adminDesk.denied'.tr());
        }
        await _api.post('$_base/${Uri.encodeComponent(id)}/revoke');
      },
    );
    if (mounted && ok) setState(() => _revision++);
  }

  @override
  Widget build(BuildContext context) {
    if (!context.watch<AuthProvider>().isSuperAdmin || !_allowed) {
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
      floatingActionButton: FloatingActionButton(
        onPressed: _create,
        tooltip: 'adminDesk.issue'.tr(),
        child: const Icon(Icons.add),
      ),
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
          itemCount: rows.isEmpty ? 1 : rows.length,
          itemBuilder: (context, index) {
            if (rows.isEmpty) return Text('common.noData'.tr());
            final row = rows[index];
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
                    if (active)
                      TextButton.icon(
                        icon: const Icon(Icons.block),
                        label: Text('adminDesk.revoke'.tr()),
                        onPressed: () => _revoke(row),
                      ),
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
