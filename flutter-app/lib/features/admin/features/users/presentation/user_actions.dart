import 'package:lexilingo_app/core/ui/app_notifier.dart';
import 'package:dio/dio.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import '../../auth/presentation/auth_provider.dart';
import '../../console/console_widgets.dart';
import '../../console/monitor_screen.dart';
import '../../../core/network/admin_api_error.dart';
import '../../../core/permissions/admin_permissions.dart';
import '../../../shared/widgets/admin_async_body.dart';
import '../data/users_repository.dart';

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
  bool _busy = false;
  bool _grading = false;
  static const _gifts = {'course', 'avatar', 'shop_item'};
  bool _allowed(String action) {
    final auth = context.read<AuthProvider?>();
    final p = context.read<AdminPermissions>();
    if (auth?.isAuthenticated != true ||
        auth?.user == null ||
        !p.isReady ||
        widget.user.id.isEmpty) {
      return false;
    }
    final self = auth!.user!.id == widget.user.id;
    if (action == 'rename') {
      return p.can('users:update') &&
          (self || widget.user.roleLevel == 0 || auth.isSuperAdmin);
    }
    if (_gifts.contains(action)) {
      return p.can('gifts:grant') &&
          (!self || auth.isSuperAdmin) &&
          p.can(action == 'course' ? 'courses:read' : 'shop:read');
    }
    if (!auth.isSuperAdmin) return false;
    if (action == 'deleteUser') return !self && widget.user.roleLevel < 2;
    return !self;
  }

  Future<void> _run(String action) async {
    if (_busy || !_allowed(action)) return;
    setState(() => _busy = true);
    final user = widget.user;
    final actor = context.read<AuthProvider>().user!.id;
    final permissions = context.read<AdminPermissions>();
    final repo = widget.repository;
    final id = user.id;
    final subject = '${user.shownName} · ${user.email}';
    final identity = user.email.isNotEmpty ? user.email : id;
    void check() {
      if (!mounted ||
          context.read<AuthProvider?>()?.user?.id != actor ||
          widget.user.id != id ||
          !_allowed(action)) {
        throw DeskProblem('adminDesk.denied'.tr());
      }
    }

    try {
      final fields = <DeskField>[];
      if (_gifts.contains(action)) {
        final choices = await repo.giftChoices(action);
        check();
        if (choices.isEmpty) throw DeskProblem('common.noData'.tr());
        fields.add(
          DeskField(
            'giftChoice',
            options: choices.keys.toList(),
            labels: choices,
          ),
        );
        if (action == 'shop_item') {
          if (!mounted) return;
          final max = permissions.can('gifts:read')
              ? await repo.itemGiftLimit()
              : 1000000;
          check();
          if (max < 1) throw DeskProblem('adminDesk.denied'.tr());
          fields.add(
            DeskField('quantity', number: true, initial: '1', min: 1, max: max),
          );
        }
        fields.add(const DeskField('reason', minLength: 5, lines: 3));
      }
      if (action == 'rename') {
        fields.add(
          DeskField('display_name', initial: user.displayName, maxLength: 100),
        );
      }
      if (action == 'role') {
        final roles = await repo.activeRoles();
        check();
        fields.add(
          DeskField(
            'slug',
            options: roles.where((r) => r != user.roleSlug).toList(),
          ),
        );
        if (fields.single.options.isEmpty) {
          throw DeskProblem('common.noData'.tr());
        }
      }
      if (action == 'adjust') {
        fields.add(const DeskField('delta', number: true));
      }
      if (action == 'premium') {
        final status = await repo.getPremium(id);
        check();
        if (status.isActive && status.source != 'admin') {
          throw DeskProblem('adminDesk.store'.tr());
        }
        action = status.isActive ? 'revokePremium' : 'grantPremium';
        if (!status.isActive) {
          fields.add(const DeskField('days', number: true, min: 1, max: 365));
        }
      }
      if (['adjust', 'grantPremium', 'revokePremium'].contains(action)) {
        fields.add(const DeskField('reason', minLength: 5, lines: 3));
      }
      if (!mounted) return;
      final ok = await deskAction(
        context,
        title: ('adminDesk.$action').tr(),
        subject: subject,
        danger: const [
          'adjust',
          'deleteUser',
          'revokePremium',
        ].contains(action),
        confirm: action == 'rename' ? null : identity,
        fields: fields,
        submit: (v) async {
          check();
          switch (action) {
            case 'course':
            case 'avatar':
            case 'shop_item':
              await repo.giftItem(
                id,
                action,
                v['giftChoice'],
                v['reason'],
                quantity: v['quantity'],
              );
            case 'rename':
              await repo.rename(id, v['display_name']);
            case 'adjust':
              await repo.adjustWallet(id, v['delta'], v['reason']);
            case 'deleteUser':
              await repo.deleteAccount(id);
            case 'grantPremium':
            case 'revokePremium':
              await repo.premium(id, v['reason'], days: v['days']);
            case 'role':
              try {
                await repo.changeRole(id, v['slug']);
              } on DioException catch (e) {
                final body = e.response?.data;
                final error = body is Map ? body['error'] : null;
                final details = error is Map ? error['details'] : null;
                final reason = details is Map ? details['reason'] : null;
                if (reason == 'google_sign_in_required') {
                  throw DeskProblem('adminDesk.google'.tr());
                }
                if (reason != 'password_will_be_removed') rethrow;
                if (!mounted) return;
                final accepted = await showDialog<bool>(
                  context: context,
                  builder: (ctx) => AlertDialog(
                    title: Text('adminDesk.removePassword'.tr()),
                    content: Text(
                      'adminDesk.passwordWarning'.tr(args: [identity]),
                    ),
                    actions: [
                      TextButton(
                        onPressed: () => Navigator.pop(ctx, false),
                        child: Text(
                          MaterialLocalizations.of(ctx).cancelButtonLabel,
                        ),
                      ),
                      FilledButton(
                        onPressed: () => Navigator.pop(ctx, true),
                        child: Text('adminDesk.removePassword'.tr()),
                      ),
                    ],
                  ),
                );
                if (accepted != true) {
                  throw DeskProblem('adminDesk.unchanged'.tr());
                }
                check();
                await repo.changeRole(id, v['slug'], removePassword: true);
              }
            default:
              throw StateError('Unsupported action');
          }
        },
      );
      if (ok && mounted) {
        if (action == 'deleteUser') {
          Navigator.of(context).pop();
        } else {
          widget.onChanged();
        }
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
    context.watch<AuthProvider?>();
    final permissions = context.watch<AdminPermissions>();
    final colors = Theme.of(context).colorScheme;
    return Column(
      children: [
        if (permissions.can('users:read'))
          ListTile(
            contentPadding: EdgeInsets.zero,
            leading: const Icon(Icons.fact_check_outlined),
            title: Text('adminDesk.grading'.tr()),
            trailing: Icon(_grading ? Icons.expand_less : Icons.expand_more),
            onTap: () => setState(() => _grading = !_grading),
          ),
        if (_grading && permissions.can('users:read'))
          SizedBox(
            height: 320,
            child: AdminAsyncBody<RecordMap>(
              load: () => widget.repository.grading(widget.user.id),
              builder: (_, data) => ReportBody(data),
            ),
          ),
        for (final entry in const {
          'rename': Icons.edit_outlined,
          'course': Icons.school_outlined,
          'avatar': Icons.face_outlined,
          'shop_item': Icons.card_giftcard_outlined,
          'role': Icons.shield_outlined,
          'adjust': Icons.account_balance_wallet_outlined,
          'premium': Icons.workspace_premium_outlined,
          'deleteUser': Icons.delete_forever_outlined,
        }.entries)
          if (_allowed(entry.key))
            ListTile(
              enabled: !_busy,
              onTap: () => _run(entry.key),
              contentPadding: EdgeInsets.zero,
              leading: Icon(entry.value),
              trailing: const Icon(Icons.chevron_right),
              textColor: entry.key == 'deleteUser' ? colors.error : null,
              title: Text(('adminDesk.${entry.key}').tr()),
            ),
      ],
    );
  }
}
