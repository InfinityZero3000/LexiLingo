import '../permissions/admin_permissions.dart';
import 'admin_nav.dart';

/// Protected destinations stay closed until the current session has loaded.
bool adminMayOpen(
  String location, {
  required bool isSuperAdmin,
  required AdminPermissions permissions,
}) {
  final item = adminNavItemFor(location);
  if (item == null) return true;
  if (item.superOnly) return isSuperAdmin;
  final required = item.permission;
  if (required == null) return true;
  return permissions.isReady && permissions.can(required);
}
