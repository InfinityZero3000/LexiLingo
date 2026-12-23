import '../permissions/admin_permissions.dart';
import 'admin_nav.dart';

/// Permissions are still on their way, so whether [location] may open is not
/// known yet: keep the address and wait instead of sending the admin away.
bool adminAccessPending(String location, AdminPermissions permissions) =>
    adminNavItemFor(location)?.permission != null &&
    (permissions.isLoading ||
        permissions.status == AdminPermissionsStatus.idle);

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
