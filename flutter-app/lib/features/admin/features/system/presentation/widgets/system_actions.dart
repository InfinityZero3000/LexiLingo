import 'package:lexilingo_app/core/ui/app_notifier.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:lexilingo_app/core/theme/app_tokens.dart';
import 'package:provider/provider.dart';
import '../../../../core/network/admin_api_error.dart';
import '../../../auth/presentation/auth_provider.dart';
import '../../../console/console_widgets.dart';
import '../../data/system_repository.dart';

/// Error-report settings and a test mail. Roles, permissions and gem limits are
/// edited on the web admin.
class ReportActions extends StatefulWidget {
  const ReportActions({super.key, required this.repository});
  final SystemRepository repository;
  @override
  State<ReportActions> createState() => _ReportActionsState();
}

class _ReportActionsState extends State<ReportActions> {
  bool _busy = false;

  Future<void> _open(Future<bool> Function(VoidCallback check) form) async {
    if (_busy) return;
    final actor = context.read<AuthProvider>().user?.id;
    void check() {
      if (!mounted ||
          actor == null ||
          context.read<AuthProvider>().user?.id != actor ||
          !context.read<AuthProvider>().isSuperAdmin) {
        throw DeskProblem('adminDesk.denied'.tr());
      }
    }

    setState(() => _busy = true);
    try {
      check();
      if (await form(check) && mounted) {
        AppNotifier.local(
          context,
          AppNoticeKind.success,
          'adminDesk.saved'.tr(),
        );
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

  Future<bool> _settings(VoidCallback check) async {
    final config = await widget.repository.reportSettings();
    check();
    if (!mounted) return false;
    final recipients = (config['recipients'] as List).join(', ');
    var enabled = config['enabled'] as bool;
    return deskAction(
      context,
      title: 'adminDesk.reports'.tr(),
      subject: 'admin.nav.config'.tr(),
      extra: StatefulBuilder(
        builder: (_, update) => SwitchListTile(
          contentPadding: EdgeInsets.zero,
          title: Text('adminDesk.enabled'.tr()),
          value: enabled,
          onChanged: (v) => update(() => enabled = v),
        ),
      ),
      fields: [
        DeskField('recipients', initial: recipients, lines: 2, maxLength: 2000),
        DeskField(
          'digest_interval_minutes',
          initial: '${config['digest_interval_minutes']}',
          number: true,
          options: const ['15', '30', '60', '180', '360', '720', '1440'],
        ),
        for (final (key, min, max) in const [
          ('spike_threshold', 0, 1000000),
          ('client_spike_threshold', 0, 1000000),
          ('cooldown_minutes', 1, 10080),
        ])
          DeskField(
            key,
            initial: '${config[key]}',
            number: true,
            min: min,
            max: max,
          ),
      ],
      submit: (values) async {
        check();
        final patch = {...values, 'enabled': enabled};
        final list = [
          for (final v in (values['recipients'] as String).split(','))
            if (v.trim().isNotEmpty) v.trim(),
        ];
        if (list.join(', ') == recipients) {
          patch.remove('recipients');
        } else {
          patch['recipients'] = list;
        }
        patch.removeWhere((key, value) => config[key] == value);
        if (patch.isEmpty) throw DeskProblem('adminDesk.unchanged'.tr());
        await widget.repository.saveReportSettings(patch);
      },
    );
  }

  Future<bool> _sendTest(VoidCallback check) => deskAction(
    context,
    title: 'adminDesk.sendTest'.tr(),
    subject: 'adminDesk.sendHelp'.tr(),
    submit: (_) async {
      check();
      await widget.repository.testReport();
    },
  );

  @override
  Widget build(BuildContext context) {
    final auth = context.watch<AuthProvider?>();
    if (auth == null || !auth.isAuthenticated || !auth.isSuperAdmin) {
      return const SizedBox.shrink();
    }
    return Wrap(
      spacing: AppSpacing.sm,
      children: [
        for (final (label, icon, form) in [
          ('adminDesk.reports', Icons.mail_outline, _settings),
          ('adminDesk.sendTest', Icons.send_outlined, _sendTest),
        ])
          TextButton.icon(
            onPressed: _busy ? null : () => _open(form),
            style: TextButton.styleFrom(minimumSize: const Size(48, 48)),
            icon: Icon(icon),
            label: Text(label.tr()),
          ),
      ],
    );
  }
}
