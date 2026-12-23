import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import '../../auth/presentation/auth_provider.dart';
import '../../console/console_widgets.dart';
import '../../console/monitor_screen.dart';
import '../../../core/permissions/admin_permissions.dart';
import '../../../shared/widgets/admin_async_body.dart';
import '../data/users_repository.dart';

/// What the phone may do beyond suspending and gem gifts: read the grading
/// report and fix a display name. Roles, wallet, Premium and deletion are web only.
class UserActions extends StatefulWidget {
  const UserActions({
    super.key,
    required this.user,
    required this.repository,
    required this.onChanged,
  });
  final AdminUserDetail user;
  final UsersRepository repository;
  final VoidCallback onChanged;
  @override
  State<UserActions> createState() => _UserActionsState();
}

class _UserActionsState extends State<UserActions> {
  bool _grading = false;

  bool get _mayRename {
    final auth = context.read<AuthProvider?>();
    final actor = auth?.user;
    return auth?.isAuthenticated == true &&
        actor != null &&
        widget.user.id.isNotEmpty &&
        context.read<AdminPermissions>().can('users:update') &&
        (actor.id == widget.user.id ||
            widget.user.roleLevel == 0 ||
            auth!.isSuperAdmin);
  }

  Future<void> _rename() async {
    if (!_mayRename) return;
    final user = widget.user;
    final actor = context.read<AuthProvider>().user!.id;
    final ok = await deskAction(
      context,
      title: 'adminDesk.rename'.tr(),
      subject: '${user.shownName} · ${user.email}',
      fields: [
        DeskField('display_name', initial: user.displayName, maxLength: 100),
      ],
      submit: (values) async {
        if (!mounted ||
            context.read<AuthProvider?>()?.user?.id != actor ||
            widget.user.id != user.id ||
            !_mayRename) {
          throw DeskProblem('adminDesk.denied'.tr());
        }
        await widget.repository.rename(user.id, values['display_name']);
      },
    );
    if (ok && mounted) widget.onChanged();
  }

  @override
  Widget build(BuildContext context) {
    context.watch<AuthProvider?>();
    final canRead = context.watch<AdminPermissions>().can('users:read');
    return Column(
      children: [
        if (canRead)
          ListTile(
            contentPadding: EdgeInsets.zero,
            leading: const Icon(Icons.fact_check_outlined),
            title: Text('adminDesk.grading'.tr()),
            trailing: Icon(_grading ? Icons.expand_less : Icons.expand_more),
            onTap: () => setState(() => _grading = !_grading),
          ),
        if (_grading && canRead)
          SizedBox(
            height: 320,
            child: AdminAsyncBody<RecordMap>(
              load: () => widget.repository.grading(widget.user.id),
              builder: (_, data) => ReportBody(data),
            ),
          ),
        if (_mayRename)
          ListTile(
            onTap: _rename,
            contentPadding: EdgeInsets.zero,
            leading: const Icon(Icons.edit_outlined),
            trailing: const Icon(Icons.chevron_right),
            title: Text('adminDesk.rename'.tr()),
          ),
      ],
    );
  }
}
