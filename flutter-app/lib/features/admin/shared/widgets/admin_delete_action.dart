import 'package:dio/dio.dart';
import 'package:easy_localization/easy_localization.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import '../../core/network/api_client.dart';
import '../../core/permissions/admin_permissions.dart';
import '../../features/auth/presentation/auth_provider.dart';
import '../../features/console/console_widgets.dart';

enum AdminContent {
  course('courses', '/admin/courses'),
  unit('courses', '/admin/units'),
  lesson('courses', '/admin/lessons'),
  word('content', '/admin/vocabulary'),
  grammar('content', '/admin/grammar'),
  question('content', '/admin/questions'),
  exam('content', '/admin/test-exams'),
  category('categories', '/categories'),
  ielts('ielts', '/admin/ielts/tests');

  const AdminContent(this.permission, this.path);
  final String permission, path;
}

/// No optimistic removal. Published or referenced items may be protected by
/// the server. Keep the list unchanged when it rejects the operation.
class AdminDeleteAction extends StatelessWidget {
  const AdminDeleteAction({
    super.key,
    required this.kind,
    required this.id,
    required this.title,
    required this.refresh,
    this.api,
  });
  final AdminContent kind;
  final String id, title;
  final VoidCallback refresh;
  final ApiClient? api;
  bool _allowed(AdminPermissions p, AuthProvider? auth) =>
      auth?.isAuthenticated == true &&
      auth?.user?.id.isNotEmpty == true &&
      p.can('${kind.permission}:read') &&
      p.can('${kind.permission}:delete') &&
      RegExp(r'^[a-zA-Z0-9_-]+$').hasMatch(id);

  @override
  Widget build(BuildContext context) {
    final auth = context.watch<AuthProvider?>();
    if (!_allowed(context.watch<AdminPermissions>(), auth)) {
      return const SizedBox.shrink();
    }
    final actor = auth!.user!.id;
    final category = kind == AdminContent.category;
    final label = (category ? 'adminDesk.hideCategory' : 'adminDesk.delete')
        .tr();
    return IconButton(
      tooltip: label,
      icon: const Icon(Icons.delete_outline_rounded, size: 20),
      onPressed: () async {
        final ok = await deskAction(
          context,
          title: label,
          subject: category
              ? title
              : "$title\n\n${'adminDesk.deleteWarning'.tr()}",
          danger: true,
          confirm: id.length > 8 ? id.substring(id.length - 8) : id,
          submit: (_) async {
            if (!context.mounted ||
                context.read<AuthProvider>().user?.id != actor ||
                !_allowed(
                  context.read<AdminPermissions>(),
                  context.read<AuthProvider>(),
                )) {
              throw DeskProblem('adminDesk.denied'.tr());
            }
            try {
              await (api ?? ApiClient.instance).delete('${kind.path}/$id');
            } on DioException catch (e) {
              if (e.response?.statusCode == 409) {
                throw DeskProblem('adminDesk.inUse'.tr());
              }
              rethrow;
            }
          },
        );
        if (ok &&
            context.mounted &&
            context.read<AuthProvider>().user?.id == actor) {
          refresh();
        }
      },
    );
  }
}
