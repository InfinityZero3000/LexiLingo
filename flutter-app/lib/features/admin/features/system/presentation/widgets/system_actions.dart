import 'package:lexilingo_app/core/ui/app_notifier.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import '../../../../core/network/admin_api_error.dart';
import '../../../auth/presentation/auth_provider.dart';
import '../../../console/console_widgets.dart';
import '../../data/system_models.dart';
import '../../data/system_repository.dart';

class SystemAction extends StatefulWidget {
  const SystemAction({
    super.key,
    required this.mode,
    required this.repository,
    this.role,
    this.onSaved,
  });
  final String mode;
  final RoleSummary? role;
  final SystemRepository repository;
  final VoidCallback? onSaved;
  @override
  State<SystemAction> createState() => _SystemActionState();
}

class _SystemActionState extends State<SystemAction> {
  bool _busy = false;
  Future<void> _open() async {
    if (_busy) return;
    final actor = context.read<AuthProvider>().user?.id;
    final role = widget.role;
    final repo = widget.repository;
    final mode = widget.mode;
    void check() {
      if (!mounted ||
          actor == null ||
          context.read<AuthProvider>().user?.id != actor ||
          !context.read<AuthProvider>().isSuperAdmin ||
          widget.role?.slug != role?.slug ||
          (role != null &&
              (role.level != 1 ||
                  role.slug.isEmpty ||
                  (mode == 'deleteRole' && role.isSystem)))) {
        throw DeskProblem('adminDesk.denied'.tr());
      }
    }

    setState(() => _busy = true);
    final label = 'adminDesk.$mode'.tr();
    final limits = mode == 'limits';
    final fields = <DeskField>[];
    final selected = <String>{};
    var original = <String>{};
    var config = <String, dynamic>{};
    Widget? extra;
    var enabled = false;
    try {
      check();
      if (mode == 'newRole') {
        fields.addAll(const [
          DeskField('name', minLength: 2, maxLength: 50),
          DeskField('slug', minLength: 2, maxLength: 50),
          DeskField('description', optional: true, lines: 2, maxLength: 500),
        ]);
      } else if (mode == 'permissions') {
        final data = await Future.wait([
          repo.permissionSlugs(),
          repo.permissionSlugs(role!.slug),
        ]);
        original = data.last;
        selected.addAll(original);
        final choices = data.first.toList()..sort();
        if (choices.isEmpty) throw DeskProblem('common.noData'.tr());
        var query = '';
        extra = StatefulBuilder(
          builder: (context, update) {
            final visible = choices
                .where((s) => s.toLowerCase().contains(query))
                .toList();
            return Column(
              children: [
                TextField(
                  decoration: InputDecoration(
                    prefixIcon: const Icon(Icons.search),
                    hintText: 'adminDesk.search'.tr(),
                  ),
                  onChanged: (v) =>
                      update(() => query = v.trim().toLowerCase()),
                ),
                SizedBox(
                  height: 260,
                  child: ListView.builder(
                    primary: false,
                    itemCount: visible.length,
                    itemBuilder: (_, index) {
                      final slug = visible[index];
                      return CheckboxListTile(
                        contentPadding: EdgeInsets.zero,
                        title: Text(slug),
                        value: selected.contains(slug),
                        onChanged: (v) => update(() {
                          if (v == true) {
                            selected.add(slug);
                          } else {
                            selected.remove(slug);
                          }
                        }),
                      );
                    },
                  ),
                ),
              ],
            );
          },
        );
      } else if (limits || mode == 'reports') {
        config = await repo.settings(limits);
        if (!limits) {
          enabled = config['enabled'] as bool;
          extra = StatefulBuilder(
            builder: (_, update) => SwitchListTile(
              contentPadding: EdgeInsets.zero,
              title: Text('adminDesk.enabled'.tr()),
              value: enabled,
              onChanged: (v) => update(() => enabled = v),
            ),
          );
          fields.add(
            DeskField(
              'recipients',
              initial: (config['recipients'] as List).join(', '),
              lines: 2,
              maxLength: 2000,
            ),
          );
          fields.add(
            DeskField(
              'digest_interval_minutes',
              initial: config['digest_interval_minutes'].toString(),
              number: true,
              options: const ['15', '30', '60', '180', '360', '720', '1440'],
            ),
          );
        }
        for (final key
            in limits
                ? [
                    'gift_max_admin',
                    'gift_max_super_admin',
                    'item_max_qty',
                    'budget_admin',
                    'budget_super_admin',
                  ]
                : [
                    'spike_threshold',
                    'client_spike_threshold',
                    'cooldown_minutes',
                  ]) {
          fields.add(
            DeskField(
              key,
              initial: (config[key] as num).toString(),
              number: true,
              min: key.startsWith('budget') || key.endsWith('threshold')
                  ? 0
                  : 1,
              max: limits
                  ? null
                  : key == 'cooldown_minutes'
                  ? 10080
                  : 1000000,
            ),
          );
        }
      }
      if (!mounted) return;
      check();
      final ok = await deskAction(
        context,
        title: label,
        subject:
            role?.name ??
            (mode == 'sendTest'
                ? 'adminDesk.sendHelp'.tr()
                : 'admin.nav.config'.tr()),
        danger: mode == 'deleteRole',
        confirm: role?.slug,
        fields: fields,
        extra: extra,
        submit: (values) async {
          check();
          switch (mode) {
            case 'newRole':
              if (!RegExp(r'^[a-z][a-z0-9_]{1,49}$').hasMatch(values['slug'])) {
                throw DeskProblem('adminDesk.roleFormat'.tr());
              }
              await repo.createRole(values);
            case 'deleteRole':
              await repo.deleteRole(role!.slug);
            case 'permissions':
              if (original.length == selected.length &&
                  original.containsAll(selected)) {
                throw DeskProblem('adminDesk.unchanged'.tr());
              }
              await repo.setPermissions(role!.slug, selected);
            case 'sendTest':
              await repo.testReport();
            case 'limits':
            case 'reports':
              if (!limits) {
                values['enabled'] = enabled;
                values['recipients'] = (values['recipients'] as String)
                    .split(',')
                    .map((v) => v.trim())
                    .where((v) => v.isNotEmpty)
                    .toList();
                if ((values['recipients'] as List).join(',') ==
                    (config['recipients'] as List).join(',')) {
                  values.remove('recipients');
                }
              }
              values.removeWhere((key, value) => config[key] == value);
              if (values.isEmpty) throw DeskProblem('adminDesk.unchanged'.tr());
              await repo.saveSettings(limits, values);
          }
        },
      );
      if (mounted && ok) {
        AppNotifier.local(
          context,
          AppNoticeKind.success,
          'adminDesk.saved'.tr(),
        );
        widget.onSaved?.call();
      }
    } catch (e) {
      if (mounted) {
        AppNotifier.local(
          context,
          AppNoticeKind.error,
          e is DeskProblem
              ? e.message
              : AdminApiError.from(e).message.resolve(),
        );
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final auth = context.watch<AuthProvider?>();
    if (auth == null || !auth.isAuthenticated || !auth.isSuperAdmin) {
      return const SizedBox.shrink();
    }
    final icon = switch (widget.mode) {
      'permissions' => Icons.tune_rounded,
      'newRole' => Icons.add_moderator_outlined,
      'deleteRole' => Icons.delete_outline,
      'limits' => Icons.diamond_outlined,
      'sendTest' => Icons.send_outlined,
      _ => Icons.mail_outline,
    };
    return TextButton.icon(
      onPressed: _busy ? null : _open,
      style: TextButton.styleFrom(
        minimumSize: const Size(48, 48),
        foregroundColor: widget.mode == 'deleteRole'
            ? Theme.of(context).colorScheme.error
            : null,
      ),
      icon: Icon(icon),
      label: Text('adminDesk.${widget.mode}'.tr()),
    );
  }
}
